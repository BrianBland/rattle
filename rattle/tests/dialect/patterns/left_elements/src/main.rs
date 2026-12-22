// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! What a pattern leaves in an array is dropped from last to first, except that elements next to each other
//! which it leaves whole are dropped from first to last.

struct D(&'static str);

impl Drop for D {
    fn drop(&mut self) {
        print!("{} ", self.0);
    }
}

fn end(name: &str) {
    println!("| {name}");
}

fn six() -> [D; 6] {
    [D("a"), D("b"), D("c"), D("d"), D("e"), D("f")]
}

fn pairs() -> [(D, D); 3] {
    [(D("a"), D("b")), (D("c"), D("d")), (D("e"), D("f"))]
}

fn nested() -> [[D; 3]; 3] {
    [[D("a1"), D("a2"), D("a3")], [D("b1"), D("b2"), D("b3")], [D("c1"), D("c2"), D("c3")]]
}

fn parameter([_, _b, _, _, _e, _]: [D; 6]) {
    print!("body ");
}

fn main() {
    {
        let [.., _e, _] = six();
        print!("body ");
    }
    end("before the last");
    {
        let [_a, ..] = six();
        print!("body ");
    }
    end("after a prefix");
    {
        let [_, _b, _, _, _e, _] = six();
        print!("body ");
    }
    end("three slices");
    {
        let [_, _, _c, ..] = six();
        print!("body ");
    }
    end("wildcards and a rest");
    {
        let all = six();
        let [_, _b, .., _e, _] = all;
        print!("body ");
    }
    end("of a variable");
    {
        let [(_, _b), _, (_e, _)] = pairs();
        print!("body ");
    }
    end("parts of tuples");
    {
        let [[_, _a2, _], _, [_c1, ..]] = nested();
        print!("body ");
    }
    end("nested");
    {
        let [_, _rest @ .., _] = six();
        print!("body ");
    }
    end("around a named rest");
    {
        let [_, _, _none @ .., _, _, _, _] = six();
        print!("body ");
    }
    end("around a named rest of nothing");
    {
        let [_, _b, _none @ .., _, _, _, _] = six();
        print!("body ");
    }
    end("a named rest of nothing after one moved");
    parameter(six());
    end("parameter");
    match six() {
        [_, _, _c, _, _e, _] => print!("body "),
    }
    end("match");
    {
        let all = six();
        let [_, _b, _, _, _e, _] = all;
        drop(_e);
        print!("body ");
    }
    end("one moved on");
    for turn in 0..2 {
        let [_, _b, _, _d, ..] = six();
        if turn == 0 {
            continue;
        }
        print!("body ");
    }
    end("loop");
}
