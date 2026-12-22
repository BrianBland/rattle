// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! The closures own what only the text of a panic names, so that drops when they do.

use std::fmt::Display;

pub fn panics<T: Display>(shown: T, fails: bool) {
    {
        let run = move || if fails { panic!("{shown}") };
        run();
        println!("panic's closure ends");
    }
    println!("panics ends");
}

pub fn panics_twice<T: Display>(shown: T, fails: bool) {
    {
        let run = move || if fails { core::panic!("{shown} {shown} {}", 1 + 1) };
        run();
        println!("second panic's closure ends");
    }
    println!("panics_twice ends");
}

pub fn asserts<T: Display>(shown: T, fails: bool) {
    let width = 7;
    {
        let run = move || assert!(!fails, "{shown:>width$}");
        run();
        println!("assertion's closure ends");
    }
    println!("asserts ends");
}

pub fn plans<T: Display>(shown: T, fails: bool) {
    {
        let run = move || if fails { todo!("{shown}") };
        run();
        println!("todo's closure ends");
    }
    println!("plans ends");
}
