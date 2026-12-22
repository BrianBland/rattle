//! Desktop windows for a `ui-state` app (issue 261): the app runs in the program itself, as native code, and
//! the system's web view shows it. macOS only for now; elsewhere `run` says `Unsupported`.
//!
//! Owns `Config`, `run` and `quit`, in `windows` the list of windows and in `host` what each is answered. The page is
//! drawn by `ui-web`'s own `ui.js`, so events, forms, focus and scripts behave as in a browser. Never absorbs a call to the
//! system, which `foreign::webview` makes; this crate has no `unsafe`.

pub mod host;
pub mod windows;

use ui_state::runtime::App;
pub use windows::{Window, WindowEvent, open, this};

/// The window and what its page loads.
#[derive(Debug, Clone, PartialEq)]
pub struct Config {
    title: String,
    size: (f64, f64),
    min_size: (f64, f64),
    resizable: bool,
    visible: bool,
    title_bar: bool,
    child: bool,
    position: Option<(f64, f64)>,
    head: String,
    assets: Vec<(String, String, Vec<u8>)>,
}

impl Config {
    /// A window of 800 by 600 that can be resized. The title is also the program's name in its menu.
    pub fn new(title: &str) -> Self {
        Self {
            title: title.to_owned(),
            size: (800.0, 600.0),
            min_size: (0.0, 0.0),
            resizable: true,
            visible: true,
            title_bar: true,
            child: false,
            position: None,
            head: String::new(),
            assets: Vec::new(),
        }
    }

    /// The size of the page, without the title bar, in points. What is not a number, or less than 1, becomes 1.
    pub fn size(mut self, width: f64, height: f64) -> Self {
        self.size = points(width, height);
        self
    }

    /// The smallest size the user can drag the window to.
    pub fn min_size(mut self, width: f64, height: f64) -> Self {
        self.min_size = (width.max(0.0), height.max(0.0));
        self
    }

    pub fn resizable(mut self, resizable: bool) -> Self {
        self.resizable = resizable;
        self
    }

    /// `false` runs the page with no window on the screen, for a test.
    pub fn visible(mut self, visible: bool) -> Self {
        self.visible = visible;
        self
    }

    /// `false` leaves out the title bar and its buttons, for a popup or a page that draws its own.
    pub fn title_bar(mut self, title_bar: bool) -> Self {
        self.title_bar = title_bar;
        self
    }

    /// `true` keeps the window in front of the one that opens it, as a dialog is: it moves and closes with that
    /// one. Without an opener it changes nothing.
    pub fn child(mut self, child: bool) -> Self {
        self.child = child;
        self
    }

    /// Where the window opens, as in `Window::set_position`. Without it, near the middle of the screen.
    pub fn position(mut self, x: f64, y: f64) -> Self {
        self.position = Some((x, y)).filter(|_| x.is_finite() && y.is_finite());
        self
    }

    /// HTML for the end of the page's `<head>`: a style, a link to an asset. It is not escaped, so it must
    /// come from the program and never from a user.
    pub fn head(mut self, html: &str) -> Self {
        self.head.push_str(html);
        self
    }

    /// A file the page can load at `path` (`/logo.png`), kept in the program with `include_bytes!`. Write
    /// spaces and accents as they are (`/my café.txt`), not percent-encoded. A later asset at the same path
    /// replaces the earlier one.
    pub fn asset(mut self, path: &str, content_type: &str, bytes: &[u8]) -> Self {
        self.assets.retain(|(at, ..)| at != path);
        self.assets.push((path.to_owned(), content_type.to_owned(), bytes.to_vec()));
        self
    }
}

/// A size a window can have.
fn points(width: f64, height: f64) -> (f64, f64) {
    (width.max(1.0), height.max(1.0))
}

/// Why no window opened.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Error {
    /// This system has no desktop renderer yet.
    Unsupported,
    /// A window can only be opened from the program's main thread.
    NotMainThread,
    /// `run` runs already. A second window is for `open`.
    AlreadyRunning,
    /// `open` was called outside of a window's app. The first window is for `run`.
    NotRunning,
    /// The system's web view could not be loaded.
    NoWebView,
}

impl std::fmt::Display for Error {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(match self {
            Self::Unsupported => "this system has no desktop renderer yet",
            Self::NotMainThread => "a window can only be opened from the main thread",
            Self::AlreadyRunning => "the program's first window is already open",
            Self::NotRunning => "a second window can only be opened by an app in the first",
            Self::NoWebView => "the system's web view could not be loaded",
        })
    }
}

impl std::error::Error for Error {}

/// Opens the first window, runs `A` in it and returns when it and every window opened since are closed. `state`
/// makes the first state, again whenever the page is reloaded. Call it from `main`. If the user quits the
/// program from its menu, macOS ends the process and `run` does not return; the apps' states are dropped first.
#[cfg(target_os = "macos")]
pub fn run<A: App + 'static>(config: &Config, state: impl Fn() -> A::State + 'static) -> Result<(), Error> {
    use foreign::webview;
    let app = webview::App {
        title: &config.title,
        visible: config.visible,
        scheme: host::SCHEME,
        url: host::PAGE,
        follow: |url, clicked| match host::follow(url, clicked) {
            host::Follow::Here => webview::Follow::Here,
            host::Follow::Outside => webview::Follow::Outside,
            host::Follow::Refuse => webview::Follow::Refuse,
        },
    };
    let windows = windows::Windows::new(config, host::Host::new::<A>(config, state));
    webview::run(&app, Box::new(Program(windows))).map_err(|error| match error {
        webview::Error::NotMainThread => Error::NotMainThread,
        webview::Error::AlreadyRunning => Error::AlreadyRunning,
        webview::Error::NoFramework => Error::NoWebView,
    })
}

/// `windows` in the words of `foreign::webview`.
#[cfg(target_os = "macos")]
struct Program(windows::Windows);

#[cfg(target_os = "macos")]
impl foreign::webview::Program for Program {
    fn serve(&mut self, window: u64, request: &foreign::webview::Request<'_>) -> foreign::webview::Response {
        let answer = self.0.answer(window, request.method, request.url, request.body);
        foreign::webview::Response { status: answer.status, content_type: answer.content_type, body: answer.body }
    }

    fn happened(&mut self, window: u64, what: foreign::webview::Happened) {
        use foreign::webview::Happened as From;
        use windows::Happened as To;
        self.0.happened(window, match what {
            From::Resized(width, height) => To::Resized(width, height),
            From::Moved(x, y) => To::Moved(x, y),
            From::Focused => To::Focused,
            From::Blurred => To::Blurred,
            From::CloseAsked => To::CloseAsked,
            From::Closed => To::Closed,
        });
    }

    fn next(&mut self) -> Option<(u64, foreign::webview::Act)> {
        use foreign::webview::Act as To;
        use windows::Act as From;
        let (window, act) = self.0.next()?;
        Some((window, match act {
            From::Open { config, above } => To::Open(foreign::webview::Window {
                title: config.title,
                size: config.size,
                min_size: config.min_size,
                resizable: config.resizable,
                title_bar: config.title_bar,
                visible: config.visible,
                parent: above,
            }),
            From::Title(title) => To::Title(title),
            From::Size(width, height) => To::Size(width, height),
            From::Position(x, y) => To::Position(x, y),
            From::Zoom(zoom) => To::Zoom(zoom),
            From::OnTop(on) => To::OnTop(on),
            From::FullScreen(on) => To::FullScreen(on),
            From::Minimized(on) => To::Minimized(on),
            From::Focus => To::Focus,
            From::Script(code) => To::Script(code),
            From::AskToClose => To::AskToClose,
            From::Close => To::Close,
        }))
    }
}

/// No renderer here yet: always `Err(Error::Unsupported)`.
#[cfg(not(target_os = "macos"))]
pub fn run<A: App + 'static>(_: &Config, _: impl Fn() -> A::State + 'static) -> Result<(), Error> {
    Err(Error::Unsupported)
}

/// Closes every window without asking and makes `run` return, once the event being handled is answered. For an
/// app's own "Quit" button; does nothing when no window is open.
pub fn quit() {
    #[cfg(target_os = "macos")]
    foreign::webview::quit();
}

#[cfg(test)]
mod tests;
