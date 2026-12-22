// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
//! `google_live CHECK NAME`: see the library.

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let args: Vec<&str> = args.iter().map(String::as_str).collect();
    if let Err(error) = google_live::run(&args) {
        eprintln!("failed  {error}");
        std::process::exit(1);
    }
}
