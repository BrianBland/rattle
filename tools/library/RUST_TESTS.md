# The tests of Rust's library, run with ours

Written by `rust_tests.py` from the tests of Rust 1.98.0. Don't edit it.

| File | Passes | Fails | Doesn't build | Left out |
|---|---|---|---|---|
| `coretests/tests/option` | 31 | 0 | 1 | 3 |
| `coretests/tests/result` | 25 | 0 | 1 | 4 |
| `coretests/tests/time` | 35 | 0 | 0 | 20 |
| `coretests/tests/tuple` | 5 | 0 | 0 | 0 |
| `coretests/tests/bool` | 2 | 0 | 0 | 2 |
| `coretests/tests/ascii` | 19 | 0 | 1 | 4 |
| `coretests/tests/cmp` | 16 | 0 | 0 | 1 |
| `coretests/tests/num/int_log` | 8 | 5 | 0 | 0 |
| `alloctests/tests/string` | 51 | 1 | 1 | 7 |
| All | 192 | 6 | 4 | 41 |

Left out is what rustc refuses or doesn't pass as a program of its own, mostly for a nightly feature, and a test in a
module or a macro. `rust_tests.txt` names each test that isn't counted as passing, but for those in a module or a macro.

| Why it fails or doesn't build | Tests |
|---|---|
| it panics with `the logarithm isn't defined`, and not with `argument of integer logarithm must be positive` | 3 |
| it panics with `the logarithm isn't defined`, and not with `base of integer logarithm must be at least 2` | 2 |
| `&mut String` doesn't implement `ToTarget<Target = _>` | 1 |
| `&str` has no method `make_ascii_uppercase` in scope | 1 |
| it panics: explicit panic | 1 |
| not supported yet: `str`, a slice or a `dyn` as an argument of this trait | 1 |
| this has no size, so it has to be behind a reference, or in a type such as `Box` | 1 |
