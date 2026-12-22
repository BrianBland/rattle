# ui-desktop

A desktop window for a [`ui-state`](../ui-state/README.md) app ([#261](https://github.com/openrattleorg/rattle/issues/261)).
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
| `head(html)` | Styles, scripts and links for the page's `<head>`. Not escaped: never text from a user |
| `asset(path, type, bytes)` | A file the page loads at `path`, kept in the program with `include_bytes!`. Write spaces and accents as they are |
| `visible(false)` | Runs the page with no window on the screen, for a test |
| `quit()` | Closes the window from a handler; `run` returns |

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
| Closing the window drops the app's state, and then `run` returns | Files and sockets it owns are closed |
| Reloading the page, or going back to it, starts the app again from its first state | As in a browser |
| The app runs for the page itself, never for a copy of it in a frame | The program holds one app, and the page around the frame is using it |
| A second `run` while the window is open answers `Err(AlreadyRunning)` and leaves the app alone | One window for now |

If the user quits the program instead (Command-Q, the Dock, logging out), macOS ends the process: the app's state is
dropped first, and `run` does not return. The Edit menu is there because macOS sends Command-C and the others
through it.

The calls to AppKit and WebKit are in [`foreign::webview`](../foreign/README.md); this crate has no `unsafe`. Both
frameworks, the Objective-C runtime and the declarations in that module are trusted. These are tests, not proofs.

## What it doesn't do yet

Windows and Linux; more than one window ([#347](https://github.com/openrattleorg/rattle/issues/347)); a tray icon or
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
runs a script of the app, loads assets, asks for a second window, puts itself in a frame, tries to leave for another
site, goes to another page and back, and then has the app quit. CI does not run
it yet.
