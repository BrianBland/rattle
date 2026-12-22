// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! A derived `clone` copies, and a derived `partial_cmp` calls `cmp`, only if the type has no type
//! parameter and derives `Copy` or `Ord` in the same attribute or an earlier one.

use std::cmp::{Ord as Total, Ordering};
use std::marker::Copy as Plain;

/// Its `clone` isn't a copy.
struct Odd(u8);

impl Copy for Odd {}

impl Clone for Odd {
    fn clone(&self) -> Odd {
        Odd(9)
    }
}

#[derive(Clone, Copy)]
struct CloneThenCopy(Odd);

#[derive(Copy, Clone)]
struct CopyThenClone(Odd);

#[derive(Clone)]
#[derive(Copy)]
struct CopyInLater(Odd);

#[derive(Copy)]
#[derive(Clone)]
struct CopyInEarlier(Odd);

#[derive(Clone)]
struct CopyByHand(Odd);

impl Copy for CopyByHand {}

#[derive(Copy, Debug)]
#[allow(dead_code)]
#[derive(Clone)]
struct Between(#[allow(dead_code)] u8);

#[derive(Clone)]
#[derive(Copy)]
struct SizedLater<const N: usize>(Odd);

#[derive(Copy, Clone)]
struct SizedTogether<const N: usize>(Odd);

#[derive(Clone, Copy)]
struct Generic<T>(Odd, #[allow(dead_code)] T);

#[derive(Clone)]
#[derive(Copy)]
enum Choice {
    One(Odd),
}

#[derive(Clone, std::marker::Copy)]
struct CopyByPath(Odd);

#[derive(Plain)]
#[derive(std::clone::Clone)]
struct CopyRenamed(Odd);

#[derive(Clone)]
#[derive(Plain)]
struct CopyRenamedLater(Odd);

/// Its two orders differ.
#[derive(PartialEq, Eq)]
struct Reversed(u8);

impl PartialOrd for Reversed {
    fn partial_cmp(&self, other: &Reversed) -> Option<Ordering> {
        other.0.partial_cmp(&self.0)
    }
}

impl Ord for Reversed {
    fn cmp(&self, other: &Reversed) -> Ordering {
        self.0.cmp(&other.0)
    }
}

#[derive(PartialEq, Eq, PartialOrd, Ord)]
struct PartialThenTotal(Reversed);

#[derive(PartialEq, Eq)]
#[derive(Ord)]
#[derive(PartialOrd)]
struct TotalInEarlier(Reversed);

#[derive(PartialEq, Eq, std::cmp::PartialOrd, Total)]
struct TotalRenamed(Reversed);

#[derive(PartialEq, Eq)]
#[derive(PartialOrd)]
#[derive(Ord)]
struct GenericLater<T>(Reversed, T);

#[derive(PartialEq, Eq, PartialOrd)]
struct TotalByHand(Reversed);

impl Ord for TotalByHand {
    fn cmp(&self, _: &TotalByHand) -> Ordering {
        Ordering::Equal
    }
}

fn main() {
    println!("same attribute: {} {}", CloneThenCopy(Odd(1)).clone().0.0, CopyThenClone(Odd(1)).clone().0.0);
    println!("later attribute: {}", CopyInLater(Odd(1)).clone().0.0);
    println!("earlier attribute: {}", CopyInEarlier(Odd(1)).clone().0.0);
    println!("by hand: {}", CopyByHand(Odd(1)).clone().0.0);
    println!("with one between: {:?}", Between(1).clone());
    println!("const parameter: {} {}", SizedLater::<3>(Odd(1)).clone().0.0, SizedTogether::<3>(Odd(1)).clone().0.0);
    println!("type parameter: {}", Generic(Odd(1), 2).clone().0.0);
    println!("by path: {}", CopyByPath(Odd(1)).clone().0.0);
    println!("renamed: {} {}", CopyRenamed(Odd(1)).clone().0.0, CopyRenamedLater(Odd(1)).clone().0.0);
    let Choice::One(odd) = Choice::One(Odd(1)).clone();
    println!("enum: {}", odd.0);
    let many = [CopyInLater(Odd(1)), CopyInLater(Odd(2))].to_vec();
    println!("in bulk: {} {}", many[0].0.0, many[1].0.0);
    let many = vec![SizedTogether::<2>(Odd(4)); 3];
    println!("repeated: {} {} {}", many[0].0.0, many[1].0.0, many[2].0.0);

    println!("same attribute: {}", PartialThenTotal(Reversed(1)) < PartialThenTotal(Reversed(2)));
    println!("earlier attribute: {}", TotalInEarlier(Reversed(1)) < TotalInEarlier(Reversed(2)));
    println!("renamed: {}", TotalRenamed(Reversed(1)) < TotalRenamed(Reversed(2)));
    println!("type parameter: {}", GenericLater(Reversed(1), 0) < GenericLater(Reversed(2), 0));
    println!("by hand: {}", TotalByHand(Reversed(1)) < TotalByHand(Reversed(2)));
}
