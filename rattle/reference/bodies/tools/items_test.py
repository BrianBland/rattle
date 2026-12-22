#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""usage: items_test.py

Small crates with names that are easy to get wrong, and what items.py has to say of each: the item that a path stands
for, the text that a macro leaves, or that it can't tell. items.py is trusted, so these are its controls."""
import os, re, sys, tempfile
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from items import Crate, Item, Unread, text_of

def crate(files):
    with tempfile.TemporaryDirectory() as root:
        for path, text in files.items():
            os.makedirs(os.path.dirname(os.path.join(root, path)), exist_ok=True)
            with open(os.path.join(root, path), 'w', encoding='utf-8') as f: f.write(text)
        return Crate(root)

def names(files, module, path):
    found = crate(files).resolve(module, path)
    return found.name if isinstance(found, Item) else found

def body(files, name):
    it = crate(files)
    toks = it.expanded(it.items[name])
    return toks and ' '.join(t for _, t in toks[[t for _, t in toks].index('{') + 1:-1])

def text(files, name):
    it = crate(files)
    return it.items[name].render(it.expanded(it.items[name])).strip()

def hides(files, module=()):
    it = crate(files)
    return it.hides_types(it.modules[module])

def is_there(files, name): return name in crate(files).items

F = 'pub fn f() -> u8 { 1 }\n'
A = {'lib.rt': 'mod a;\nmod b;\n', 'a.rt': F, 'b.rt': F}
def with_b(text): return {**A, 'b.rt': text}

CONTROLS = {
    # What a path stands for.
    'an-import': (names, with_b('use crate::a::f;'), ('b',), ['f'], 'a-f'),
    'an-import-under-another-name': (names, with_b('use crate::a::f as g; ' + F), ('b',), ['g'], 'a-f'),
    'the-old-name-of-such-an-import': (names, with_b('use crate::a::f as g; ' + F), ('b',), ['f'], 'b-f'),
    'an-item-before-a-star': (names, with_b('use crate::a::*; ' + F), ('b',), ['f'], 'b-f'),
    'a-star': (names, with_b('use crate::a::*;'), ('b',), ['f'], 'a-f'),
    'a-list-with-self': (names, with_b('use crate::{a::{self, f as g}};'), ('b',), ['a', 'f'], 'a-f'),
    'super': (names, {**A, 'b/c.rt': '', 'b.rt': 'mod c; ' + F}, ('b', 'c'), ['super', 'f'], 'b-f'),
    'super-twice': (names, {**A, 'b/c.rt': '', 'b.rt': 'mod c; ' + F}, ('b', 'c'), ['super', 'super', 'a', 'f'], 'a-f'),
    'a-parent-s-item-without-super': (names, {**A, 'b/c.rt': '', 'b.rt': 'mod c; ' + F}, ('b', 'c'), ['f'], None),
    'an-import-under-a-cfg': (names, with_b('#[cfg(x)] use crate::a::f;'), ('b',), ['f'], None),
    'two-imports-of-one-name': (names, {**with_b('#[cfg(x)] use crate::a::f; #[cfg(not(x))] use crate::c::f;'), 'c.rt': F}, ('b',), ['f'], None),
    'two-imports-without-a-cfg': (names, {**with_b('use crate::a::f; use crate::c::f;'), 'c.rt': F}, ('b',), ['f'], None),
    'an-import-of-itself': (names, with_b('use f;'), ('b',), ['f'], None),
    'a-circle-of-imports': (names, {**A, 'a.rt': 'use crate::b::f;', 'b.rt': 'use crate::a::f;'}, ('b',), ['f'], None),
    # An item that isn't read, or isn't a function or a constant, may be what the name means, and not what a `*` brings.
    'a-star-alone': (names, {'a.rt': F, 'b.rt': 'use crate::a::*;'}, ('b',), ['f'], 'a-f'),
    'a-star-and-an-own-item': (names, {'a.rt': F, 'b.rt': 'use crate::a::*;\n' + F}, ('b',), ['f'], 'b-f'),
    'a-star-and-a-macro-with-no-rule-that-is-read': (names, {'a.rt': F, 'b.rt': 'use crate::a::*;\nmacro_rules! mk { ($v:vis) => { $v ' + F + ' }; }\nmk!(pub);'}, ('b',), ['f'], None),
    'a-star-and-a-macro-that-is-read': (names, {'a.rt': F, 'b.rt': 'use crate::a::*;\nmacro_rules! mk { () => { ' + F + ' }; }\nmk!();'}, ('b',), ['f'], 'b-f'),
    'a-star-and-an-unknown-macro': (names, {'a.rt': F, 'b.rt': 'use crate::a::*;\nmk!();'}, ('b',), ['f'], None),
    'a-star-of-a-module-with-an-unknown-macro': (names, {'a.rt': F, 'c.rt': 'pub use crate::a::*;\nmk!();', 'b.rt': 'use crate::c::*;'}, ('b',), ['f'], None),
    'a-path-into-a-module-with-an-unknown-macro': (names, {'a.rt': F, 'c.rt': 'pub use crate::a::*;\nmk!();', 'b.rt': ''}, ('b',), ['crate', 'c', 'f'], None),
    'a-star-and-an-extern-block': (names, {'a.rt': F, 'b.rt': 'use crate::a::*;\nextern "C" { fn f() -> u8; }'}, ('b',), ['f'], None),
    'a-star-and-a-static': (names, {'a.rt': F, 'b.rt': 'use crate::a::*;\nstatic f: u8 = 1;'}, ('b',), ['f'], None),
    'a-star-and-a-struct': (names, {'a.rt': F, 'b.rt': 'use crate::a::*;\nstruct f(u8);'}, ('b',), ['f'], None),
    'a-star-and-a-module-under-a-cfg': (names, {'a.rt': 'pub mod m { ' + F + ' }', 'b.rt': 'use crate::a::*;\n#[cfg(x)] mod m { ' + F + ' }'}, ('b',), ['m', 'f'], None),
    # A primitive type's name that is something else's.
    'no-type-hidden': (hides, {'lib.rt': 'type word = u8;'}, False),
    'a-type': (hides, {'lib.rt': 'type u32 = u64;'}, True),
    'a-type-by-an-import': (hides, {'lib.rt': 'mod a { pub type word = u64; }\nuse a::word as u32;'}, True),
    'a-type-by-a-star': (hides, {'lib.rt': 'mod a { pub type u32 = u64; }\nuse a::*;'}, True),
    'a-type-by-two-stars': (hides, {'lib.rt': 'mod a { pub use b::*; pub mod b { pub type u32 = u64; } }\nuse a::*;'}, True),
    'a-star-of-another-crate': (hides, {'lib.rt': 'use other::*;'}, True),
    'an-unknown-macro-s-type': (hides, {'lib.rt': 'mk!();'}, True),
    'a-type-of-a-macro-with-no-rule-that-is-read': (hides, {'lib.rt': 'macro_rules! mk { ($v:vis) => { $v type u32 = u64; }; }\nmk!(pub);'}, True),
    'a-module': (hides, {'lib.rt': 'mod u8 { pub const MAX: u8 = 1; }'}, True),
    # What a macro leaves.
    'an-expression-stays-one': (body, {'lib.rt': 'macro_rules! m { ($x:expr) => { $x * 2 }; }\nfn g() -> u8 { m!(1 + 2) }'}, 'g', '( ( 1 + 2 ) * 2 )'),
    'the-first-rule-that-fits': (body, {'lib.rt': 'macro_rules! m { (a) => { 1 }; ($x:ident) => { 2 }; }\nfn g() -> u8 { m!(a) + m!(b) }'}, 'g', '( 1 ) + ( 2 )'),
    'a-repetition': (body, {'lib.rt': 'macro_rules! m { ($($x:expr),*) => { 0 $(+ $x)* }; }\nfn g() -> u8 { m!(1, 2) }'}, 'g', '( 0 + 1 + 2 )'),
    'a-macro-s-own-variable': (body, {'lib.rt': 'macro_rules! m { ($x:expr) => {{ let t = 1; $x + t }}; }\nfn g(t: u8) -> u8 { m!(t) }'}, 'g', None),
    'a-variable-that-a-macro-can-t-see': (body, {'lib.rt': 'const t: u8 = 1;\nmacro_rules! m { ($x:expr) => { $x + t }; }\nfn g(t: u8) -> u8 { m!(1) }'}, 'g', None),
    'a-method-of-a-negative-literal': (body, {'lib.rt': 'macro_rules! m { ($x:literal) => { $x.abs() }; }\nfn g() -> i8 { m!(-1) }'}, 'g', None),
    'two-macros-of-one-name': (body, {'lib.rt': 'mod a { macro_rules! m { () => { 1 }; } }\nmod b { macro_rules! m { () => { 2 }; } }\nfn g() -> u8 { m!() }'}, 'g', None),
    'a-macro-with-an-uppercase-name': (body, {'lib.rt': 'macro_rules! M { () => { 1 }; }\nfn g() -> u8 { M!() }'}, 'g', '( 1 )'),
    'a-macro-by-a-path': (body, {'lib.rt': 'macro_rules! m { () => { 1 }; }\nfn g() -> u8 { a::m!() }'}, 'g', None),
    'a-not-before-a-bracket': (body, {'lib.rt': 'fn g(a: bool) -> bool { return !(a); }'}, 'g', 'return ! ( a ) ;'),
    'a-macro-under-a-cfg': (body, {'lib.rt': '#[cfg(x)] macro_rules! m { () => { 1 }; }\nfn g() -> u8 { m!() }'}, 'g', None),
    'a-macro-under-a-cfg-behind-a-comment': (body, {'lib.rt': '#[/* c */ cfg(x)] macro_rules! m { () => { 1 }; }\nfn g() -> u8 { m!() }'}, 'g', None),
    'a-macro-of-a-module-under-a-cfg': (body, {'lib.rt': '#[cfg(x)] mod a { macro_rules! m { () => { 1 }; } }\nfn g() -> u8 { m!() }'}, 'g', None),
    'another-crate-s-macro': (body, {'lib.rt': 'use other::m;\nmod a { macro_rules! m { () => { 1 }; } }\nfn g() -> u8 { m!() }'}, 'g', None),
    'a-macro-that-a-macro-names': (body, {'lib.rt': 'macro_rules! m { () => { 1 }; }\nmacro_rules! n { ($x:ident) => { macro_rules! $x { () => { 2 }; } }; }\nn!(m);\nfn g() -> u8 { m!() }'}, 'g', None),
    'a-macro-under-another-file-s-cfg': (is_there, {'lib.rt': 'mod a;\nm!();', 'a.rt': '#![cfg(x)]\nmacro_rules! m { () => { fn f() -> u8 { 1 } }; }'}, 'f', False),
    'an-unknown-macro': (body, {'lib.rt': 'fn g() -> u8 { m!() }'}, 'g', None),
}

def other_dialect(text):
    try: crate({'lib.rt': text})
    except Unread: return True
    return False
def two_items(files, name): return crate(files).items[name].is_unplain
CONTROLS.update({
    'another-dialect': (other_dialect, '#![dialect(Rust)]\nfn f() -> u8 { 1 }', True),
    'the-usual-dialect': (other_dialect, '#![targets("x")]\nfn f() -> u8 { 1 }', False),
    'two-macros-of-items-of-one-name': (is_there, {'lib.rt': 'macro_rules! m { () => { fn f() -> u8 { 1 } }; }\nm!();\nmacro_rules! m { () => { fn g() -> u8 { 2 } }; }'}, 'f', True),
    'after-the-second-macro-of-a-name': (is_there, {'lib.rt': 'macro_rules! m { () => { fn f() -> u8 { 1 } }; }\nmacro_rules! m { () => { fn g() -> u8 { 2 } }; }\nm!();'}, 'g', False),
    'a-macro-of-items-under-a-cfg': (is_there, {'lib.rt': '#[cfg(x)] macro_rules! m { () => { fn f() -> u8 { 1 } }; }\nm!();'}, 'f', False),
    'two-items-of-one-name': (two_items, {'lib.rt': '#[cfg(x)] fn f() -> u8 { 1 }\n#[cfg(not(x))] fn f() -> u8 { 2 }'}, 'f', True),
    'an-item-in-a-comment': (is_there, {'lib.rt': '/* fn f() -> u8 { 1 } */ // fn f() -> u8 { 2 }\n'}, 'f', False),
    'an-item-in-a-string': (is_there, {'lib.rt': 'const S: &str = "; fn f() -> u8 { 1 }";'}, 'f', False),
    'the-first-item-after-the-attributes-of-its-file': (text, {'lib.rt': '#![targets("x")]\n#![total]\n#[inline] ' + F}, 'f', '#[inline] ' + F.strip()),
    'an-item-of-a-module-under-a-cfg': (is_there, {'lib.rt': '#[cfg(x)] mod a { ' + F + '}'}, 'a-f', False),
})

def main():
    wrong = []
    with open(__file__, encoding='utf-8') as f: keys = re.findall(r"^    '([\w-]+)': \(", f.read(), re.M)
    if len(keys) != len(CONTROLS): wrong.append('two controls of one name')
    for name, (what, *given, wanted) in CONTROLS.items():
        found = what(*given)
        if found != wanted: wrong.append(f'{name}: {found!r}, and not {wanted!r}')
    print('\n'.join(wrong) or f'{len(CONTROLS)} of {len(CONTROLS)} names and macros are read as they should be')
    sys.exit(bool(wrong))

if __name__ == '__main__':
    main()
