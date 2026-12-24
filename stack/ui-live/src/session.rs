//! The sessions and the socket loop.
//!
//! Owns: `Live`, the map from session id to a running app, and what one
//! connection does with it, from the hello to the close.
//! Never absorbs: the frame format (`ui_web`) and the WebSocket protocol
//! (`ws`).

use crate::id;
use http::request::Request;
use http::response::Response;
use json::{quote, Value};
use server::{Call, Handler};
use std::collections::HashMap;
use std::io::{Read, Write};
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex, MutexGuard};
use std::time::{Duration, Instant};
use ui_state::runtime::{App, Runtime};
use ws::blocking::Socket;
use ws::close::CloseCode;
use ws::connection::Connection;
use ws::decode::{Limits, Message};
use ws::handshake::{accept, Refusal};

/// The most sessions kept at once, connected or waiting to come back.
pub const MAX_SESSIONS: usize = 10_000;
/// How long a session whose connection dropped waits for it to come back.
pub const KEEP: Duration = Duration::from_secs(5 * 60);
/// The largest message a browser may send: an event, with an input's value.
pub const MAX_MESSAGE: usize = 64 * 1024;

/// A server-driven app: its sessions and how to start a new one.
pub struct Live<A: App> {
    start: Box<dyn Fn() -> A::State + Send + Sync>,
    keep: Duration,
    max: usize,
    sessions: Mutex<HashMap<String, Session<A>>>,
    /// Numbers the connections, so a session knows which one holds it.
    connections: AtomicU64,
}

struct Session<A: App> {
    /// Behind a lock of its own: the app's code runs with this one held and
    /// never with the table's, so a slow event holds up no other session.
    page: Arc<Mutex<Page<A>>>,
    /// The connection that holds the session.
    owner: u64,
    /// When that connection dropped, if it did.
    left: Option<Instant>,
}

/// The app of one session.
struct Page<A: App> {
    runtime: Runtime<A>,
    /// How many frames the session has sent: an event names the one it saw.
    seq: u32,
}

/// What one message from the browser comes to.
enum Step {
    Send(String),
    Ignore,
    /// The session is gone, or another connection holds it now.
    Gone,
}

impl<A> Live<A>
where
    A: App + 'static,
    A::State: Send,
{
    /// An app whose sessions each start with `start()`.
    pub fn new(start: impl Fn() -> A::State + Send + Sync + 'static) -> Live<A> {
        Live { start: Box::new(start), keep: KEEP, max: MAX_SESSIONS, sessions: Mutex::new(HashMap::new()), connections: AtomicU64::new(0) }
    }

    /// Keep a dropped session for `keep`, and hold at most `max` at once.
    pub fn limits(mut self, keep: Duration, max: usize) -> Live<A> {
        self.keep = keep;
        self.max = max;
        self
    }

    /// How many sessions are kept now.
    pub fn sessions(&self) -> usize {
        lock(&self.sessions).len()
    }

    /// The handler for the socket's route: `.route("GET", "/live", live.handler())`.
    pub fn handler(self: &Arc<Self>) -> Handler {
        let live = Arc::clone(self);
        Box::new(move |call: &Call| live.answer(call))
    }

    fn answer(self: &Arc<Self>, call: &Call) -> Response {
        // A page of another site could open the socket in a visitor's
        // browser, with the visitor's cookies.
        if from_elsewhere(call.request) {
            return Response::text(403, "a socket from a page of another site");
        }
        let handshake = match accept(call.request, &[]) {
            Ok(handshake) => handshake,
            Err(Refusal::Version) => return Response::text(426, "this server speaks WebSocket version 13"),
            Err(_) => return Response::text(400, "not a WebSocket handshake"),
        };
        let live = Arc::clone(self);
        handshake.response().switching(move |stream, early| {
            let mut socket = Socket::new(stream, Connection::server(Limits::new(MAX_MESSAGE)), early);
            live.drive(&mut socket);
        })
    }

    /// Runs one connection: the hello, then events until it closes.
    pub fn drive<S: Read + Write>(&self, socket: &mut Socket<S>) {
        let owner = self.connections.fetch_add(1, Ordering::Relaxed);
        let Ok(Some(Message::Text(hello))) = socket.recv() else { return };
        let asked = json::decode(&hello).ok().and_then(|v| v.get("session").and_then(Value::as_str).map(str::to_owned));
        let Some((id, first)) = self.open(asked.as_deref(), owner) else {
            let _ = socket.close(CloseCode::new(1013).unwrap_or(CloseCode::INTERNAL_ERROR), "too many sessions");
            return;
        };
        if socket.send_text(&first).is_ok() {
            loop {
                let data = match socket.recv() {
                    Ok(Some(Message::Binary(data))) => data,
                    Ok(Some(Message::Text(_))) => continue,
                    Ok(None) | Err(_) => break,
                };
                match self.event(&id, owner, &data) {
                    Step::Send(frame) => {
                        if socket.send_text(&frame).is_err() {
                            break;
                        }
                    }
                    Step::Ignore => {}
                    Step::Gone => {
                        let _ = socket.close(CloseCode::NORMAL, "the session moved");
                        return;
                    }
                }
            }
        }
        self.leave(&id, owner);
    }

    /// The session `asked` for if it is still kept, now held by `owner`, or
    /// a new one; and the first frame. `None` when there is no room.
    fn open(&self, asked: Option<&str>, owner: u64) -> Option<(String, String)> {
        let kept = {
            let mut sessions = lock(&self.sessions);
            let now = Instant::now();
            sessions.retain(|_, s| s.left.is_none_or(|left| now.duration_since(left) < self.keep));
            let kept = asked.filter(|id| id::is_id(id)).and_then(|id| {
                let session = sessions.get_mut(id)?;
                session.owner = owner;
                session.left = None;
                Some((id.to_owned(), Arc::clone(&session.page)))
            });
            if kept.is_none() && self.is_full(&sessions) {
                return None;
            }
            kept
        };
        // The table is free again: what follows runs the app's code, or waits
        // for the last event of the connection that had the session.
        if let Some((id, page)) = kept {
            let frame = tree_frame(Some(&id), &lock(&page));
            // That event may have panicked and ended the session.
            if self.page(&id, owner).is_some() {
                return Some((id, frame));
            }
        }
        let page = Page { runtime: Runtime::new((self.start)()), seq: 0 };
        let id = id::new();
        let frame = tree_frame(Some(&id), &page);
        let mut sessions = lock(&self.sessions);
        // Others may have come while the app started.
        if self.is_full(&sessions) {
            return None;
        }
        sessions.insert(id.clone(), Session { page: Arc::new(Mutex::new(page)), owner, left: None });
        Some((id, frame))
    }

    fn is_full(&self, sessions: &HashMap<String, Session<A>>) -> bool {
        sessions.len() >= self.max
    }

    /// The page of session `id`, if `owner` holds the session.
    fn page(&self, id: &str, owner: u64) -> Option<Arc<Mutex<Page<A>>>> {
        lock(&self.sessions).get(id).filter(|s| s.owner == owner).map(|s| Arc::clone(&s.page))
    }

    fn event(&self, id: &str, owner: u64, data: &[u8]) -> Step {
        let Some(page) = self.page(id, owner) else { return Step::Gone };
        let mut page = lock(&page);
        // Another connection may have taken the session while this one waited.
        if self.page(id, owner).is_none() {
            return Step::Gone;
        }
        let Some((seen, frame)) = data.split_first_chunk::<4>() else { return Step::Ignore };
        let Some((path, event)) = ui_web::event(frame) else { return Step::Ignore };
        // The path was found in a tree older than the server's: send the
        // whole tree rather than run the event on the wrong element.
        if u32::from_le_bytes(*seen) != page.seq {
            return Step::Send(tree_frame(None, &page));
        }
        let Ok(result) = catch_unwind(AssertUnwindSafe(|| page.runtime.event_at(&path, event))) else {
            // A handler panicked: the state may be half changed, so the
            // session ends rather than go on from it.
            lock(&self.sessions).remove(id);
            return Step::Gone;
        };
        page.seq = page.seq.wrapping_add(1);
        match result.patches {
            Ok(patches) => {
                let (stop, prevent) = (result.control.propagation_stopped(), result.control.default_prevented());
                let mut frame =
                    format!(r#"{{"seq":{},"stop":{stop},"prevent":{prevent},"patches":"#, page.seq);
                ui_web::list(&patches, &mut frame, ui_web::patch);
                frame.push('}');
                Step::Send(frame)
            }
            // The tree shown did not change, but the browser's view of it
            // is the one that counts: send it whole.
            Err(_) => Step::Send(tree_frame(None, &page)),
        }
    }

    /// The connection `owner` dropped: keep its session for `keep`.
    fn leave(&self, id: &str, owner: u64) {
        if let Some(session) = lock(&self.sessions).get_mut(id).filter(|s| s.owner == owner) {
            session.left = Some(Instant::now());
        }
    }
}

fn tree_frame<A: App>(id: Option<&str>, page: &Page<A>) -> String {
    let mut frame = String::from("{");
    if let Some(id) = id {
        frame.push_str("\"session\":");
        quote(id, &mut frame);
        frame.push(',');
    }
    frame.push_str(&format!(r#""seq":{},"tree":"#, page.seq));
    ui_web::tree(page.runtime.shown(), &mut frame);
    frame.push('}');
    frame
}

/// Whether the browser says the page that opened the socket is of
/// another site: an `Origin` whose host and port are not this `Host`.
fn from_elsewhere(request: &Request) -> bool {
    let Some(origin) = request.header("origin") else { return false };
    let site = origin.strip_prefix("https://").or_else(|| origin.strip_prefix("http://"));
    match (site, request.header("host")) {
        (Some(site), Some(host)) => !site.eq_ignore_ascii_case(host),
        _ => true,
    }
}

/// The sessions, even after a panic elsewhere: a session a panic could
/// have left half changed is removed under `catch_unwind`, not here.
fn lock<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex.lock().unwrap_or_else(|poisoned| poisoned.into_inner())
}
