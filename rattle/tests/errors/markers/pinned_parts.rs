// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! A method that takes `Pin<&mut Self>` pins the variable that it is called on. After that, no part of the
//! variable can be assigned, since unsafe code may count on what it holds.

use std::marker::PhantomPinned;
use std::pin::Pin;

struct Inner {
    number: u8,
}

struct Node {
    value: Box<u64>,
    inner: Inner,
    many: [u8; 2],
    _pinned: PhantomPinned,
}

impl Node {
    fn new() -> Node {
        Node { value: Box::new(1), inner: Inner { number: 2 }, many: [3, 4], _pinned: PhantomPinned }
    }

    fn tie(self: Pin<&mut Self>) {}
}

fn assigns_a_field() {
    let mut node = Node::new();
    node.tie();
    node.value = Box::new(5);
}

fn assigns_deeper() {
    let mut node = Node::new();
    node.tie();
    node.inner.number = 5;
}

fn assigns_an_element(index: usize) {
    let mut node = Node::new();
    node.tie();
    node.many[index] = 5;
}

fn assigns_in_a_loop() {
    let mut node = Node::new();
    for _ in 0..2 {
        node.value = Box::new(5);
        node.tie();
    }
}

fn assigns_before() {
    let mut node = Node::new();
    node.value = Box::new(5);
    node.tie();
}

fn assigns_a_new_one() {
    let mut node = Node::new();
    node.tie();
    node = Node::new();
    node.value = Box::new(5);
    node.tie();
}

/// It can move while it is pinned, as in Rust.
struct Free {
    value: u8,
}

impl Free {
    fn tie(self: Pin<&mut Self>) {}
}

fn assigns_what_can_move() {
    let mut free = Free { value: 1 };
    Pin::new(&mut free).tie();
    free.value = 5;
}
