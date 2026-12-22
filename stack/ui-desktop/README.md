# ui-desktop

Desktop windows for [`ui-state`](../ui-state/README.md) apps ([#261](https://github.com/openrattleorg/rattle/issues/261)).
The app runs in the program itself as native code, with files, threads and sockets at hand, and the system's own web
view shows it. No browser is bundled, nothing is compiled to WebAssembly and no port is opened.

**macOS only for now.** On Windows and Linux the crate builds and `run` answers `Err(Error::Unsupported)`.

```rust
fn main() -> Result<(), ui_desktop::Error> {
    let window = Config::new("Counter").size(420.0, 240.0);
    ui_desktop::run::<Counter>(&window, || 0)
}
```

`Counter` is an ordinary app: the one in [examples/counter.rs](examples/counter.rs) would run in a browser through
[`ui-web`](../ui-web/README.md) with only its `main` changed. To run it:

```sh
STACK_OUT=/tmp/desktop stack/test.sh ui-desktop
cd /tmp/desktop && rustc --edition 2024 -L . --extern ui=libui.rlib --extern ui_state=libui_state.rlib \
  --extern ui_desktop=libui_desktop.rlib PATH/TO/stack/ui-desktop/examples/counter.rs && ./counter
```

| Setting | What |
|---|---|
| `Config::new(title)` | 800 by 600 points, resizable. The title is also the program's name in its menu |
| `size`, `min_size`, `resizable` | Of the page, without the title bar |
| `title_bar(false)` | No title bar and no buttons: a popup, or a page that draws its own |
| `position(x, y)` | From the top left of the main screen; near its middle otherwise |
| `child(true)` | For `open`: stays in front of the window that opens it, moves with it and closes with it, as a dialog does |
| `head(html)` | Styles, scripts and links for the page's `<head>`. Not escaped: never text from a user |
| `asset(path, type, bytes)` | A file the page loads at `path`, kept in the program with `include_bytes!`. Write spaces and accents as they are |
| `visible(false)` | Runs the page with no window on the screen, for a test |
| `quit()` | Closes every window from a handler; `run` returns |

## More windows

`open` starts another app in a window of its own, from a handler of an app that runs in one. Each has its own state;
`run` returns when the last one is closed.

```rust
("settings", _) => {
    let main = ui_desktop::this().unwrap();
    let config = Config::new("Settings").size(320.0, 200.0).child(true);
    state.settings = Some(ui_desktop::open::<Settings>(&config, move || SettingsState::new(main)).unwrap());
}
// On the root element: "data-on-window-closed" and "data-on-window-message", both naming "window".
("window", event) => match WindowEvent::read(&event) {
    Some(WindowEvent::Message { text, .. }) => state.theme = text,
    Some(WindowEvent::Closed { .. }) => state.settings = None,
    _ => {}
},
```

| On a `Window` | What |
|---|---|
| `set_title`, `set_size`, `set_position` | Points, of the page and from the top left of the main screen |
| `set_zoom(factor)` | 1 is the page's own size; between 0.1 and 10 |
| `set_on_top`, `set_full_screen`, `set_minimized`, `focus` | A window that is not `visible` ignores the last three |
| `send(text)` | Hands text to the app in that window |
| `ask_to_close()` | What its close button does, for a page that draws its own |
| `close()` | Closes it without asking |

They are done after the handler's answer, in order. A window that is gone by then is left alone.

| Listener on the app's root element | `WindowEvent` |
|---|---|
| `data-on-window-resize`, `data-on-window-move` | `Resized { width, height }`, `Moved { x, y }` |
| `data-on-window-focus`, `data-on-window-blur` | `Focused`, `Blurred` |
| `data-on-window-close` | `CloseAsked`: the user wants to close it, and `Control::prevent_default` keeps it open |
| `data-on-window-closed` | `Closed { window }`: one that this app opened is gone, and its state is dropped |
| `data-on-window-message` | `Message { from, text }` |

An event that comes before the window's app has started waits for it; one that comes while the page is being replaced by
another is lost. A window whose app has not started, or did not answer the last time it was asked, closes at once.

## How it works

The page is drawn by `ui-web`'s own [`ui.js`](../ui-web/src/ui.js), so events, forms, focus, custom events, logs
(in the web view's console) and `ui_web::script` work as they do in a browser. In a browser `ui.js` calls the app's
WebAssembly exports; here [`desktop.js`](src/desktop.js) turns each call into a request for
`app://localhost/__app/...`, which the web view hands to this process. The requests are synchronous, so a handler can
still cancel a submit or a link, and a slow handler holds up the page, as it does in a browser.

| What it keeps | Why |
|---|---|
| Nothing listens on a port | No other program or site can talk to the app |
| The window opens only the program's own pages, in frames too | No site runs beside the app, where it could call it |
| A clicked `http`, `https` or `mailto` link opens in the user's own browser; every other scheme is refused | A page can't start other programs |
| A handler's cancel reaches the browser in time | A handled submit never leaves the page |
| Closing a window drops its app's state, and `run` returns after the last one | Files and sockets it owns are closed |
| Reloading the page, or going back to it, starts the app again from its first state | As in a browser |
| The app runs for the page itself, never for a copy of it in a frame | A window holds one app, and the page around the frame is using it |
| A second `run` while a window is open answers `Err(AlreadyRunning)` and leaves its app alone | Another window is for `open` |

If the user quits the program instead (Command-Q, the Dock, logging out), macOS ends the process: the app's state is
dropped first, no window is asked, and `run` does not return. The Edit menu is there because macOS sends Command-C and the others
through it.

The calls to AppKit and WebKit are in [`foreign::webview`](../foreign/README.md); this crate has no `unsafe`. Both
frameworks, the Objective-C runtime and the declarations in that module are trusted. These are tests, not proofs.

## What it doesn't do yet

Windows and Linux; a tray icon or
your own menus ([#348](https://github.com/openrattleorg/rattle/issues/348)); shortcuts that work while another program
is in front ([#349](https://github.com/openrattleorg/rattle/issues/349)). A file input, `alert` and a link with
`target="_blank"` to one of the app's own pages do nothing. The app only changes in answer to an event: a thread can't
yet update the page by itself.

## Tests

```sh
stack/test.sh ui-desktop
stack/controls.py ui-desktop
python3 -B stack/ui-desktop/test.py          # macOS
```

The first tests every answer to the window without one, on any system. The last opens a real window (off the screen;
`--show` puts it on) with [examples/check.rs](examples/check.rs), where a script in the page clicks, types and submits,
runs a script of the app, loads assets, opens a second window that is resized, moved, zoomed and refuses to close once, puts itself in a frame, tries to leave for another
site, goes to another page and back, and then has the app quit. CI does not run
it yet.
