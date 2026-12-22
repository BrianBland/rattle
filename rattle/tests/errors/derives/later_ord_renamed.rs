// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! The same where the later `Ord` has another name here.

use std::cmp::Ord as Total;

#[derive(PartialEq, Eq, PartialOrd)]
#[derive(Total)]
struct Renamed(u8);
