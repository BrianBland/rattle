// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! In Rust, a `PartialOrd` that is derived before `Ord`, in another attribute, doesn't call `cmp`.

#[derive(PartialEq, Eq, PartialOrd)]
#[derive(Ord)]
struct Later(u8);

#[derive(PartialEq, Eq)]
#[derive(Ord)]
#[derive(PartialOrd)]
struct Earlier(u8);

#[derive(PartialEq, Eq, PartialOrd, Ord)]
struct Together(u8);

#[derive(PartialEq, Eq, PartialOrd)]
#[derive(Ord)]
struct Generic<T>(T);
