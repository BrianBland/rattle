// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! A derive asks its trait of a projection that a bound fixes, even if the type it is fixed to has no
//! parameter. Where that type lacks the trait, the derived impl doesn't apply, so `(&s).clone()` clones
//! the reference and not `s`.

use std::rc::Rc;

/// Not `Clone`.
struct No;

#[derive(Clone)]
struct Held<T: Iterator<Item = No>>(Rc<T::Item>, T);

#[derive(Clone)]
struct Fine<T: Iterator<Item = u8>>(Rc<T::Item>, T);

#[derive(Clone)]
enum Either<T: Iterator<Item = No>> {
    Item(Rc<T::Item>),
    Rest(T),
}

#[derive(Clone)]
struct Deep<T: Iterator<Item = Vec<No>>>(Rc<T::Item>, T);

#[derive(Clone)]
struct Nested<T: Iterator<Item = (u8, No)>>(Rc<T::Item>, T);

#[derive(Clone)]
struct Wrapped<T: Iterator<Item = Option<u8>>>(Rc<T::Item>, T);

fn main() {
    let held = Held(Rc::new(No), std::iter::empty::<No>());
    let _copy = (&held).clone();
    println!("held: {}", Rc::strong_count(&held.0));

    let fine = Fine(Rc::new(7), std::iter::empty::<u8>());
    let _copy = fine.clone();
    println!("fine: {}", Rc::strong_count(&fine.0));

    let either = Either::<std::iter::Empty<No>>::Item(Rc::new(No));
    let _copy = (&either).clone();
    if let Either::Item(shared) = &either {
        println!("either: {}", Rc::strong_count(shared));
    }
    let rest = Either::Rest(std::iter::empty::<No>());
    let _copy = (&rest).clone();

    let deep = Deep(Rc::new(Vec::new()), std::iter::empty::<Vec<No>>());
    let _copy = (&deep).clone();
    println!("deep: {}", Rc::strong_count(&deep.0));

    let nested = Nested(Rc::new((1, No)), std::iter::empty::<(u8, No)>());
    let _copy = (&nested).clone();
    println!("nested: {}", Rc::strong_count(&nested.0));

    let wrapped = Wrapped(Rc::new(None), std::iter::empty::<Option<u8>>());
    let _copy = wrapped.clone();
    println!("wrapped: {}", Rc::strong_count(&wrapped.0));
}
