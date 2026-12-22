//! The program's windows: which are open, which opened which, and what an app asks of them.
//!
//! Owns `Window`, `WindowEvent` and the list of open windows, each with its own app (`host`). Pure apart from the
//! apps: what is to be done to a real window is an `Act`, which `crate::run` hands to the system. Never absorbs
//! what a window loads, which is `host`.
//!
//! What happens to a window reaches its app as an event on the app's root element, like the answer of a script:
//! `data-on-window-resize` names the handler, and `WindowEvent::read` reads what it gets.

use crate::host::{Answer, Host, PAGE};
use crate::{Config, Error, points};
use json::Value;
use std::cell::{Cell, RefCell};
use std::collections::VecDeque;
use ui_state::events::Event;
use ui_state::runtime::App;

/// What an app asked for, in order. It is done once the event being handled is answered.
enum Want {
    Open { window: u64, opener: u64, config: Box<Config>, host: Host },
    Do(u64, Act),
    Tell { window: u64, from: u64, text: String },
}

thread_local! {
    static WANTED: RefCell<Vec<Want>> = const { RefCell::new(Vec::new()) };
    /// The window whose app runs now.
    static CURRENT: Cell<Option<u64>> = const { Cell::new(None) };
    static LAST: Cell<u64> = const { Cell::new(0) };
}

fn want(what: Want) {
    WANTED.with_borrow_mut(|wanted| wanted.push(what));
}

/// A number no window of this thread had before.
fn number() -> u64 {
    LAST.set(LAST.get() + 1);
    LAST.get()
}

/// A window of this program. What it is told to do happens once the event being handled is answered, in the
/// order it was asked. A window that is closed by then is left alone.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub struct Window(u64);

/// Opens a second window with an app of its own, from a handler of an app that runs in one. Each window has its
/// own state; `Window::send` takes text from one to another. The other settings of `config` are as for `run`,
/// except that the program's menu keeps the title it has.
pub fn open<A: App + 'static>(config: &Config, state: impl Fn() -> A::State + 'static) -> Result<Window, Error> {
    let opener = CURRENT.get().ok_or(Error::NotRunning)?;
    let window = number();
    want(Want::Open { window, opener, config: Box::new(config.clone()), host: Host::new::<A>(config, state) });
    Ok(Window(window))
}

/// The window whose app is running, `None` outside of one.
pub fn this() -> Option<Window> {
    CURRENT.get().map(Window)
}

impl Window {
    fn act(self, act: Act) {
        want(Want::Do(self.0, act));
    }

    pub fn set_title(self, title: &str) {
        self.act(Act::Title(title.to_owned()));
    }

    /// The size of the page in points, with the same limits as `Config::size`.
    pub fn set_size(self, width: f64, height: f64) {
        let (width, height) = points(width, height);
        self.act(Act::Size(width, height));
    }

    /// Puts the top left corner this far from the top left of the main screen, in points. A place that is not
    /// a number changes nothing.
    pub fn set_position(self, x: f64, y: f64) {
        if x.is_finite() && y.is_finite() {
            self.act(Act::Position(x, y));
        }
    }

    /// Shows the page larger or smaller: 1 is its own size. Kept between a tenth and ten; what is not a number
    /// changes nothing. On macOS 10.15 it does nothing.
    pub fn set_zoom(self, zoom: f64) {
        if !zoom.is_nan() {
            self.act(Act::Zoom(zoom.clamp(0.1, 10.0)));
        }
    }

    /// Keeps the window in front of every other program's.
    pub fn set_on_top(self, on_top: bool) {
        self.act(Act::OnTop(on_top));
    }

    pub fn set_full_screen(self, full_screen: bool) {
        self.act(Act::FullScreen(full_screen));
    }

    pub fn set_minimized(self, minimized: bool) {
        self.act(Act::Minimized(minimized));
    }

    /// Brings the window to the front and gives it the keyboard.
    pub fn focus(self) {
        self.act(Act::Focus);
    }

    /// Closes the window. Its app is not asked: `WindowEvent::CloseAsked` is for the user's own request.
    pub fn close(self) {
        self.act(Act::Close);
    }

    /// Does what the window's close button does: `WindowEvent::CloseAsked` first, and its app may refuse. For the
    /// button of a page that draws its own.
    pub fn ask_to_close(self) {
        self.act(Act::AskToClose);
    }

    /// Hands `text` to the app in this window, as `WindowEvent::Message` on `data-on-window-message`.
    pub fn send(self, text: &str) {
        want(Want::Tell { window: self.0, from: CURRENT.get().unwrap_or_default(), text: text.to_owned() });
    }
}

/// What happened to the window an app runs in, or to one that it opened.
#[derive(Debug, Clone, PartialEq)]
pub enum WindowEvent {
    /// `data-on-window-resize`: the new size of the page.
    Resized { width: f64, height: f64 },
    /// `data-on-window-move`: the new place, as in `Window::set_position`.
    Moved { x: f64, y: f64 },
    /// `data-on-window-focus`: it has the keyboard now.
    Focused,
    /// `data-on-window-blur`
    Blurred,
    /// `data-on-window-close`: the user wants to close it, and it closes unless the handler calls
    /// `Control::prevent_default`.
    CloseAsked,
    /// `data-on-window-closed`: this window, which the app opened, is gone, and its state is dropped.
    Closed { window: Window },
    /// `data-on-window-message`: another window's app called `Window::send`.
    Message { from: Window, text: String },
}

impl WindowEvent {
    /// The window event in what a handler got, `None` for any other event.
    pub fn read(event: &Event<'_>) -> Option<Self> {
        let Event::Custom { name, detail } = event else { return None };
        let detail = json::decode(detail).ok()?;
        let number = |key| detail.get(key).and_then(Value::as_f64);
        let window = |key| number(key).map(|n| Window(n as u64));
        Some(match *name {
            "window-resize" => Self::Resized { width: number("width")?, height: number("height")? },
            "window-move" => Self::Moved { x: number("x")?, y: number("y")? },
            "window-focus" => Self::Focused,
            "window-blur" => Self::Blurred,
            "window-close" => Self::CloseAsked,
            "window-closed" => Self::Closed { window: window("window")? },
            "window-message" => {
                Self::Message { from: window("from")?, text: detail.get("text").and_then(Value::as_str)?.to_owned() }
            }
            _ => return None,
        })
    }
}

/// What the system is to do to a real window.
#[derive(Debug, Clone, PartialEq)]
pub enum Act {
    /// Open it, in front of the window `above` and moving with that one if there is one.
    Open { config: Box<Config>, above: Option<u64> },
    Title(String),
    Size(f64, f64),
    Position(f64, f64),
    Zoom(f64),
    OnTop(bool),
    FullScreen(bool),
    Minimized(bool),
    Focus,
    /// Run this in the page.
    Script(String),
    /// What a click on its close button does.
    AskToClose,
    Close,
}

/// What the system says about a real window.
#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Happened {
    Resized(f64, f64),
    Moved(f64, f64),
    Focused,
    Blurred,
    /// The user wants to close it. It stays open until `Act::Close`.
    CloseAsked,
    Closed,
}

struct Opened {
    window: u64,
    opener: Option<u64>,
    /// Closes with its opener.
    child: bool,
    host: Host,
    /// What to run in the page once its app has started, `None` from then on.
    waiting: Option<Vec<String>>,
    /// The page was asked whether the window may close and has not answered.
    asked: bool,
}

/// The windows that are open, and what is still to be done to them.
pub struct Windows {
    open: Vec<Opened>,
    acts: VecDeque<(u64, Act)>,
}

impl Windows {
    /// The first window.
    pub fn new(config: &Config, host: Host) -> Self {
        let mut windows = Self { open: Vec::new(), acts: VecDeque::new() };
        windows.add(number(), None, Box::new(config.clone()), host);
        windows
    }

    fn add(&mut self, window: u64, opener: Option<u64>, config: Box<Config>, host: Host) {
        let (child, position) = (config.child && opener.is_some(), config.position);
        let above = opener.filter(|_| child);
        self.open.push(Opened { window, opener, child, host, waiting: Some(Vec::new()), asked: false });
        self.acts.push_back((window, Act::Open { config, above }));
        if let Some((x, y)) = position {
            self.acts.push_back((window, Act::Position(x, y)));
        }
    }

    fn find(&mut self, window: u64) -> Option<&mut Opened> {
        self.open.iter_mut().find(|open| open.window == window)
    }

    /// The answer to one request of the page in `window`.
    pub fn answer(&mut self, window: u64, method: &str, url: &str, body: &[u8]) -> Answer {
        let call = url.strip_prefix(PAGE).and_then(|path| path.strip_prefix("__app/")).filter(|_| method == "POST");
        let Some(open) = self.find(window) else { return Answer::empty(404) };
        match call {
            // The page's answer to `CloseAsked`.
            Some("close") => {
                self.acts.push_back((window, Act::Close));
                return Answer::empty(200);
            }
            Some("keep") => {
                open.asked = false;
                return Answer::empty(200);
            }
            _ => {}
        }
        let before = CURRENT.replace(Some(window));
        let answer = open.host.answer(method, url, body);
        CURRENT.set(before);
        if call == Some("start") && answer.status == 200 {
            open.asked = false;
            let waiting = open.waiting.take().unwrap_or_default();
            self.acts.extend(waiting.into_iter().map(|script| (window, Act::Script(script))));
        }
        self.collect();
        answer
    }

    /// Takes what the apps asked for.
    fn collect(&mut self) {
        for wanted in WANTED.take() {
            match wanted {
                Want::Open { window, opener, config, host } => self.add(window, Some(opener), config, host),
                Want::Do(window, act) => self.acts.push_back((window, act)),
                Want::Tell { window, from, text } => {
                    let from = Value::Number(from as f64);
                    self.tell(window, "window-message", vec![("from", from), ("text", Value::String(text))], false);
                }
            }
        }
    }

    /// Fires `name` in the page of `window`. When `ask` is set, the page then says whether the window may close.
    fn tell(&mut self, window: u64, name: &str, detail: Vec<(&str, Value)>, ask: bool) {
        let detail = detail.into_iter().map(|(key, value)| (key.to_owned(), value)).collect();
        // Not there while the window is between two pages.
        let script = format!("globalThis.__app?.(\"{name}\", {}, {ask})", json::encode(&Value::Object(detail)));
        let Some(open) = self.find(window) else { return };
        match &mut open.waiting {
            Some(waiting) => waiting.push(script),
            None => self.acts.push_back((window, Act::Script(script))),
        }
    }

    pub fn happened(&mut self, window: u64, what: Happened) {
        let number = Value::Number;
        match what {
            Happened::Resized(width, height) => {
                self.tell(window, "window-resize", vec![("width", number(width)), ("height", number(height))], false);
            }
            Happened::Moved(x, y) => self.tell(window, "window-move", vec![("x", number(x)), ("y", number(y))], false),
            Happened::Focused => self.tell(window, "window-focus", vec![], false),
            Happened::Blurred => self.tell(window, "window-blur", vec![], false),
            Happened::CloseAsked => {
                let Some(open) = self.find(window) else { return };
                // A page with no app yet, or one that never answered the last time, cannot keep its window open.
                if open.waiting.is_some() || open.asked {
                    self.acts.push_back((window, Act::Close));
                } else {
                    open.asked = true;
                    self.tell(window, "window-close", vec![], true);
                }
            }
            Happened::Closed => {
                let Some(at) = self.open.iter().position(|open| open.window == window) else { return };
                // The app stops here, so what its state owns is dropped before its opener hears of it.
                let opener = self.open.remove(at).opener;
                self.collect();
                for child in self.open.iter().filter(|open| open.child && open.opener == Some(window)) {
                    self.acts.push_back((child.window, Act::Close));
                }
                if let Some(opener) = opener {
                    self.tell(opener, "window-closed", vec![("window", number(window as f64))], false);
                }
            }
        }
    }

    /// The next thing to do to a real window.
    pub fn next(&mut self) -> Option<(u64, Act)> {
        self.acts.pop_front()
    }
}

/// Every app stops with the program's last window. A `run` that was refused, because another one is open, never
/// started an app and leaves the other's alone.
impl Drop for Windows {
    fn drop(&mut self) {
        let ran = self.open.is_empty() || self.open.iter().any(|open| open.waiting.is_none());
        self.open.clear();
        if ran {
            ui_web::ui_stop();
            drop(WANTED.take());
        }
    }
}
