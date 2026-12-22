// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! In Rust, `derive(Debug)` runs `Default`'s derive here.

use std::default::Default as Debug;

#[derive(Debug)]
struct Renamed(u8);

mod harmless {
    use std::default::Default as Usual;
    use std::fmt::Debug;

    #[derive(Usual, Debug, Clone, PartialEq, PartialOrd)]
    struct Named(u8);
}
