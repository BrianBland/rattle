// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! A library's macro neither takes the caller's item for its own variable, nor hides a use of the caller's.

use shelf::captures;

struct D(&'static str);

impl Drop for D {
    fn drop(&mut self) {
        println!("drop {}", self.0);
    }
}

impl std::fmt::Display for D {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(self.0)
    }
}

#[allow(non_camel_case_types)]
#[derive(Debug)]
struct value;

impl Drop for value {
    fn drop(&mut self) {
        println!("drop value");
    }
}

#[allow(non_upper_case_globals)]
const __value: u8 = 7;

fn main() {
    let kept = dbg!(value);
    println!("one value");
    drop(kept);
    println!("{} {}", dbg!(__value), dbg!(8));

    let fails = std::env::args().count() > 100;
    captures::panics(D("shown by a panic"), fails);
    captures::panics_twice(D("shown twice"), fails);
    captures::asserts(D("shown by an assertion"), fails);
    captures::plans(D("shown by a todo"), fails);
}
