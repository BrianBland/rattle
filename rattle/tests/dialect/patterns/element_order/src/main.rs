// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! The order in which an array pattern's variables are dropped, above all after a `..`. This is ordinary
//! Rust, and `expected.txt` is what rustc's program prints, so never write it with the compiler under test.

struct D(&'static str);
impl Drop for D {
    fn drop(&mut self) {
        print!("{} ", self.0);
    }
}
fn arr() -> [D; 4] {
    [D("w"), D("x"), D("y"), D("z")]
}
fn end(name: &str) {
    println!("| {name}");
}
fn param([.., p, q]: [D; 4]) {
    let _ = (&p, &q);
}
enum E {
    A([D; 4]),
}
fn main() {
    {
        let [.., _p, _q] = arr();
    }
    end("suffix");
    {
        let [_p, _q, ..] = arr();
    }
    end("prefix");
    {
        let [_a, _b, _c, _d] = arr();
    }
    end("full");
    {
        let [_a, .., _c, _d] = arr();
    }
    end("one, suffix two");
    {
        let [_a, _r @ .., _d] = arr();
    }
    end("rest named");
    {
        let [_a, _r @ .., _c, _d] = arr();
    }
    end("rest named, suffix two");
    {
        let [_r @ .., _c, _d] = arr();
    }
    end("rest first");
    {
        match arr() {
            [.., _p, _q] => {}
        }
    }
    end("match");
    {
        let E::A([.., _p, _q]) = E::A(arr());
    }
    end("nested in enum");
    {
        let ([.., _p, _q], _t) = (arr(), D("t"));
    }
    end("nested in tuple");
    param(arr());
    end("parameter");
    {
        let f = |[.., _p, _q]: [D; 4]| {};
        f(arr());
    }
    end("closure parameter");
    {
        if let Some([.., _p, _q]) = Some(arr()) {}
    }
    end("if let");
    {
        let [.., (_p, _q), _r] = [(D("a"), D("b")), (D("c"), D("d")), (D("e"), D("f"))];
    }
    end("tuples in suffix");
    {
        let [_a, .., _b, _c, _d] = arr();
    }
    end("rest is empty");
    {
        let [.., _a, _b, _c, _d] = arr();
    }
    end("rest is empty and first");
    {
        let [_a, _r @ .., _b, _c, _d] = arr();
    }
    end("named rest is empty");
    {
        let [_a, _b, _c, _d, ..] = arr();
    }
    end("rest is empty and last");
    {
        let [.., [_a, _b], [.., _c, _d]] = [[D("a"), D("b")], [D("c"), D("d")], [D("e"), D("f")]];
    }
    end("nested arrays");
    {
        let v = [Some(D("a")), Some(D("b")), Some(D("c"))];
        match v {
            [.., Some(_p), Some(_q)] => {}
            _ => {}
        }
    }
    end("refutable");
    {
        let v = [Some(D("a")), None, Some(D("c"))];
        match v {
            [.., Some(_p), Some(_q)] | [Some(_q), None, Some(_p)] => {}
            _ => {}
        }
    }
    end("or");
    {
        let (.., _p, _q) = (D("a"), D("b"), D("c"));
    }
    end("tuple");
    {
        for [.., _p, _q] in [arr()] {}
    }
    end("for");
    {
        let (_p, _q);
        [.., _p, _q] = arr();
    }
    end("assignment");
}
