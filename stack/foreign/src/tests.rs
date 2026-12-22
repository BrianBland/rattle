//! Tests of `foreign`. Each module is for one system, so its tests run only there: `prng` on Windows
//! (`stack\test.ps1 foreign`), `webview` on macOS. On any other system the crate is empty.

#[cfg(target_os = "macos")]
mod webview {
    use crate::webview::{Act, App, Error, Follow, Happened, Program, Request, Response, hotkey, quit, run};

    struct Owner(#[allow(dead_code)] std::sync::Arc<()>);

    impl Program for Owner {
        fn serve(&mut self, _: u64, _: &Request<'_>) -> Response {
            Response { status: 200, content_type: String::new(), body: Vec::new() }
        }
        fn happened(&mut self, _: u64, _: Happened) {}
        fn chosen(&mut self, _: u64) {}
        fn pressed(&mut self, _: u64) {}
        fn refused(&mut self, _: u64, _: hotkey::Refusal) {}
        fn next(&mut self) -> Option<(u64, Act)> {
            None
        }
    }

    /// The window itself needs the main thread, which the test runner keeps: `stack/ui-desktop/test.py`
    /// opens a real one.
    #[test]
    fn a_window_off_the_main_thread_is_refused_and_its_answers_are_dropped() {
        let owned = std::sync::Arc::new(());
        let kept = owned.clone();
        let result = std::thread::spawn(move || {
            quit(); // with no window, nothing
            let app = App { title: "t", visible: false, scheme: "app", url: "app://localhost/", follow: |_, _| Follow::Refuse };
            run(&app, Box::new(Owner(kept)))
        });
        assert_eq!(result.join().unwrap(), Err(Error::NotMainThread));
        assert_eq!(std::sync::Arc::strong_count(&owned), 1);
    }
}

#[cfg(target_os = "macos")]
mod platform {
    use crate::platform::{Media, ask_media, badge, declared, media_status};

    /// This test program is not in an app, so it has no `Info.plist`; `stack/ui-desktop/native.py` has one.
    #[test]
    fn without_a_reason_in_info_plist_nothing_is_asked() {
        for media in [Media::Camera, Media::Microphone] {
            assert!(!declared(media.key()));
            assert!(!ask_media(media));
            assert!(media_status(media).is_some_and(|status| (0..4).contains(&status)), "{media:?}");
        }
    }

    #[test]
    fn the_dock_icon_is_left_alone_without_a_window() {
        assert_eq!(badge("3"), None);
    }
}

#[cfg(windows)]
mod prng {
    use crate::prng::process_prng;

    #[test]
    fn an_empty_buffer_is_success_at_once() {
        assert!(process_prng(&mut []));
    }

    #[test]
    fn the_system_fills_every_byte_of_every_size_and_two_fills_differ() {
        for len in [1usize, 2, 31, 32, 33, 255, 256, 4097, 70_000] {
            let mut buf = vec![0u8; len];
            assert!(process_prng(&mut buf), "ProcessPrng said no for {len} bytes");
            for piece in buf.chunks(4096).filter(|p| p.len() >= 16) {
                assert!(piece.iter().any(|&b| b != 0), "a piece of a {len}-byte fill was left empty");
            }
            // The very end, so that a call that fills too little is seen at once.
            let tail = &buf[len.saturating_sub(16)..];
            assert!(len < 16 || tail.iter().any(|&b| b != 0), "the end of {len} bytes was not written");
        }
        let mut a = [0u8; 32];
        let mut b = [0u8; 32];
        assert!(process_prng(&mut a) && process_prng(&mut b));
        assert_ne!(a, b, "two 32-byte fills were equal (chance 2^-256)");
        assert_ne!(a, [0u8; 32]);
    }

    #[test]
    fn a_large_buffer_is_filled_by_one_call_and_about_half_of_its_bits_are_ones() {
        let len = 33 << 20;
        let mut buf = vec![0u8; len];
        assert!(process_prng(&mut buf));
        let tail = &buf[len - (1 << 20)..];
        assert!(tail.chunks(4096).all(|p| p.iter().any(|&b| b != 0)), "the end was not written");
        // 4,194,304 of 8,388,608 bits, a standard deviation of 1,448, six deviations allowed (as in
        // `crypto::random`): finds a source that is broken in an obvious way, nothing finer.
        let ones: u64 = tail.iter().map(|b| u64::from(b.count_ones())).sum();
        assert!(ones.abs_diff(4_194_304) < 8_700, "{ones} one bits in a MiB");
    }
}
