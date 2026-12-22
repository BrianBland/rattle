use super::*;
use crate::host::{Answer, Follow, Host, follow};
use ui::element::{Element, Node};
use ui_state::devtools::{Level, log};
use ui_state::events::{Control, Event};
use ui_state::runtime::Outbox;

/// A counter whose clicks are its owner's to read after it is gone.
struct Counter;

impl App for Counter {
    type State = u32;
    type Msg = ();

    fn update(count: &mut u32, _: (), _: &mut Outbox<()>) {
        *count += 1;
        log(Level::Info, "counter", || format!("now {count}"));
    }

    fn on_event(count: &mut u32, name: &str, _: Event<'_>, control: &mut Control, send: &mut Outbox<()>) {
        match name {
            "save" => control.prevent_default(),
            _ => Self::update(count, (), send),
        }
    }

    fn view(count: &u32) -> Element {
        let form = Node::new("form").unwrap().attr("data-on-click", "add").unwrap().attr("data-on-submit", "save").unwrap();
        Element::node(form.child(Element::text(&count.to_string())).unwrap())
    }

    fn message(_: &str) -> Option<()> {
        Some(())
    }
}

const CLICK: [u8; 16] = [0; 16];
const SUBMIT: [u8; 8] = [2, 0, 0, 0, 0, 0, 0, 0];

fn post(host: &Host, call: &str, body: &[u8]) -> (u16, String) {
    let answer = host.answer("POST", &format!("app://localhost/__app/{call}"), body);
    (answer.status, String::from_utf8(answer.body).unwrap())
}

fn get(host: &Host, path: &str) -> Answer {
    host.answer("GET", &format!("app://localhost{path}"), b"")
}

#[test]
fn a_click_in_the_window_runs_the_app_and_answers_its_patches() {
    let host = Host::new::<Counter>(&Config::new("Counter"), || 6);
    let (status, tree) = post(&host, "start", b"");
    assert_eq!((status, tree.as_str()), (200, r#"["form",{"data-on-click":"add","data-on-submit":"save"},["6"]]"#));
    assert_eq!(post(&host, "event", &CLICK), (200, r#"[false,false,[["text",[0],"7"]]]"#.to_owned()));
    assert_eq!(post(&host, "log", b""), (200, r#"[["info","counter","now 7"]]"#.to_owned()));
    assert_eq!(post(&host, "log", b""), (200, String::new()), "each record leaves once");
}

#[test]
fn a_handlers_cancel_is_in_the_answer() {
    let host = Host::new::<Counter>(&Config::new("Counter"), || 0);
    post(&host, "start", b"");
    assert_eq!(post(&host, "event", &SUBMIT), (200, "[false,true,[]]".to_owned()));
}

#[test]
fn a_reload_starts_the_app_again_from_its_first_state() {
    let host = Host::new::<Counter>(&Config::new("Counter"), || 0);
    post(&host, "start", b"");
    post(&host, "event", &CLICK);
    assert!(post(&host, "start", b"").1.ends_with(r#"["0"]]"#));
}

#[test]
fn an_event_that_no_app_can_take_is_refused() {
    let host = Host::new::<Counter>(&Config::new("Counter"), || 0);
    assert_eq!(post(&host, "event", &CLICK).0, 400, "not started");
    post(&host, "start", b"");
    assert_eq!(post(&host, "event", b"?").0, 400, "malformed");
    assert_eq!(post(&host, "event", &CLICK).0, 200);
    assert_eq!(post(&host, "stop", b""), (200, String::new()));
    assert_eq!(post(&host, "event", &CLICK).0, 400, "stopped");
}

/// An app whose state tells when it is dropped.
struct Held;

impl App for Held {
    type State = std::rc::Rc<()>;
    type Msg = ();
    fn update(_: &mut Self::State, _: (), _: &mut Outbox<()>) {}
    fn view(_: &Self::State) -> Element {
        Element::text("held")
    }
    fn message(_: &str) -> Option<()> {
        None
    }
}

#[test]
fn closing_the_window_drops_what_the_app_owns() {
    let owned = std::rc::Rc::new(());
    let state = owned.clone();
    let host = Host::new::<Held>(&Config::new("Held"), move || state.clone());
    post(&host, "start", b"");
    assert_eq!(std::rc::Rc::strong_count(&owned), 3);
    drop(host);
    assert_eq!(std::rc::Rc::strong_count(&owned), 1);
}

/// Opening a second window from a handler is refused, and the refused window is dropped while the first
/// one's app is running.
#[test]
fn a_window_that_never_opened_leaves_the_running_app_alone() {
    let host = Host::new::<Counter>(&Config::new("Counter"), || 6);
    post(&host, "start", b"");
    drop(Host::new::<Counter>(&Config::new("Second"), || 0));
    assert_eq!(post(&host, "event", &CLICK).0, 200);
}

#[test]
fn an_asset_with_a_space_or_an_accent_is_found_by_its_escaped_path() {
    let config = Config::new("Assets").asset("/my file.txt", "text/plain", b"space").asset("/café.txt", "text/plain", b"accent");
    let host = Host::new::<Counter>(&config, || 0);
    assert_eq!(get(&host, "/my%20file.txt").body, b"space");
    assert_eq!(get(&host, "/caf%C3%A9.txt").body, b"accent");
    for missing in ["/my+file.txt", "/my%2520file.txt", "/my%2", "/my%zzfile.txt", "/caf%E9.txt"] {
        assert_eq!(get(&host, missing).status, 404, "{missing}");
    }
}

#[test]
fn the_page_escapes_its_title_and_loads_the_renderer() {
    let config = Config::new("<b> & co").head("<link rel=\"stylesheet\" href=\"/style.css\">");
    let host = Host::new::<Counter>(&config, || 0);
    let page = get(&host, "/?q#top");
    let html = String::from_utf8(page.body).unwrap();
    assert_eq!((page.status, page.content_type.as_str()), (200, "text/html; charset=utf-8"));
    assert!(html.contains("<title>&lt;b&gt; &amp; co</title><link rel=\"stylesheet\" href=\"/style.css\"></head>"), "{html}");
    assert!(html.contains("src=\"/__app/desktop.js\""), "{html}");
    for script in ["/__app/desktop.js", "/__app/ui.js"] {
        let script = get(&host, script);
        assert_eq!((script.status, script.content_type.as_str()), (200, "text/javascript; charset=utf-8"));
        assert!(String::from_utf8(script.body).unwrap().contains("mount("));
    }
}

#[test]
fn an_asset_is_served_at_its_exact_path_and_the_last_one_wins() {
    let config = Config::new("Assets").asset("/a.png", "image/png", b"old").asset("/a.png", "image/png", b"new");
    let host = Host::new::<Counter>(&config, || 0);
    let found = Answer { status: 200, content_type: "image/png".to_owned(), body: b"new".to_vec() };
    assert_eq!(get(&host, "/a.png?v=2"), found);
    for missing in ["/a.pn", "/a.png/", "/b/../a.png", "/A.png", "/__app/a.png", "/__app/event"] {
        assert_eq!(get(&host, missing).status, 404, "{missing}");
    }
    assert_eq!(host.answer("GET", "app://elsewhere/a.png", b"").status, 404);
    assert_eq!(host.answer("POST", "app://localhost/a.png", b"").status, 404);
}

#[test]
fn only_the_programs_own_pages_open_in_the_window() {
    assert_eq!(follow("app://localhost/", false), Follow::Here);
    assert_eq!(follow("app://localhost/about#x", true), Follow::Here);
    for site in ["https://example.com/", "HTTP://example.com/", "mailto:a@example.com"] {
        assert_eq!(follow(site, true), Follow::Outside, "{site}");
        assert_eq!(follow(site, false), Follow::Refuse, "nobody clicked {site}");
    }
    for other in ["file:///etc/passwd", "javascript:alert(1)", "data:text/html,x", "about:srcdoc", "tel:1", "",
                  "app://localhost.example.com/", "app://other/", "https"] {
        assert_eq!(follow(other, true), Follow::Refuse, "{other}");
    }
}

#[test]
fn a_window_is_never_smaller_than_a_point() {
    let config = Config::new("Small").size(f64::NAN, -5.0).min_size(f64::NAN, 300.0);
    assert_eq!((config.size, config.min_size), ((1.0, 1.0), (0.0, 300.0)));
}

/// Tests run off the main thread, so this opens nothing on any system.
#[test]
fn a_window_that_cannot_open_is_an_error() {
    let opened = std::thread::spawn(|| run::<Counter>(&Config::new("Counter"), || 0)).join().unwrap();
    let expected = if cfg!(target_os = "macos") { Error::NotMainThread } else { Error::Unsupported };
    assert_eq!(opened, Err(expected));
    quit();
}
