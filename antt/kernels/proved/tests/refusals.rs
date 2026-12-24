// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

//! A frame whose header is no frame is refused as one, and not as a break of the kernel.
use antt_proved::Kernel;

#[test]
fn a_limit_that_does_not_fit_64_bits_is_no_frame() {
    // the first limit is a number of eleven groups
    let frame = [[0xff; 10].as_slice(), &[0x7f], &[0, 0]].concat();
    let (kernel, mut answer) = (Kernel::open(), Vec::new());
    assert!(!kernel.connect().exchange(&frame, 0, &mut answer));
    assert_eq!(String::from_utf8_lossy(&answer), "");
}
