# Functions that call each other, from source to MIR

`reference/validate` checks that the MIR of a function means what its source means, for functions of `u32` and `bool` that call nothing. This folder does the same for a crate whose functions call each other, and for every integer type. The compiler isn't changed, and its driver doesn't run this.

A function is **validated** if AnTT admits a claim about the text of its file and the compiler's own MIR. For `max3`, whose body is `max2(max2(a, b), c)`, the claim is:

    pub max3-agrees : (depth : ℕ) → 20 ≤ depth → (x0 : ℤ) (x1 : ℤ) (x2 : ℤ) →
        Agree (run_text bits64 text depth "max3" [ int u32 x0, int u32 x1, int u32 x2 ])
          (run_mir bits64 functions depth 278929934712358621 [ int u32 x0, int u32 x1, int u32 x2 ])

The name stands there as its bytes. `Agree` says that both sides give the same value or both fault, and that neither leaves what the two evaluators cover. `depth` is how many calls deep a run may go, and 20 is the number of functions in the list. The claim is for all integers, so also for those that the type can't hold.

## What is covered

- `bool`, `u8` to `u128`, `i8` to `i128`, `usize` and `isize`
- `+ - * / %`, comparisons, `let`, blocks, `if` with `else` at the end of a block or as the value of a `let`
- `f(x, …)` for a function of the same file

Not covered, and so **unvalidated**: an `if` anywhere else, such as in an argument, `&&`, `||`, `!`, a negative literal, casts, shifts, loops, `return`, references, methods, generic functions, `async` functions, functions with an attribute, functions with no result, recursion, and calls of another crate.

A function that calls an unvalidated one is unvalidated too.

In a file with any item other than functions and the crate's `targets`, no function is validated. Such an item could change what the functions mean: after `type u32 = u64;` the name `u32` is another type. The same goes for a file with two functions of one name. If the file has a function that the compiler's list lacks, `tools/crate.py` names it and fails.

## Run it

Run `bootstrap/mounts/generate.sh` first. With `ANTT` set to the `antt` binary, `tools/check.sh` takes about a minute and has to show:

| Part | What has to come out |
|---|---|
| the library | Every declaration is admitted |
| `tools/crate.py`, for `crates/chain` and `crates/widths` | `20 validated + 0 mismatch + 0 unvalidated = 20` and `44 validated + 0 mismatch + 0 unvalidated = 44` |
| `tools/controls.py` | `57 of 57 planted bugs refused, 42 of them with arguments at which the two sides differ` |
| `tools/mutants.py` | `833 of 837 mutants` for `chain`, `and the other 4 mean the same`, and `352 of 352 mutants` for `widths` |
| `tools/slice2.py` | `300 of 300 verdicts are those of reference/validate` |
| `tools/compare_test.py` | `11 of 11 edited copies of the compiler's terms judged rightly` |

`data/` has the compiler's terms for the two crates. `tools/check.sh` doesn't build the crates, so it doesn't notice if `data/` is out of date. After a change to a crate or to the compiler, run `tools/print_crate.sh CRATE --check`, which builds the crate with its proofs and compares them.

Many mutants mean the same as the original, such as `max2(b, a)` for `max2(a, b)`. They are refused too, since the checker compares forms and not meanings. The 4 that pass are changes to `unused_call` that no run can notice, and `tools/mutants.py` lists each of them: any other mutant that passes is an error.

## How it works

1. `Source.antt` and `Mir.antt` say what the two sides mean. Both take what a call gives from outside.
2. `SourceNormal.antt` and `MirTree.antt` bring both sides to one tree of steps. A step applies an operator or calls a function.
3. `Check.antt` compares the two trees and the types. `item_sound` says that a function that passes agrees, if the functions that it calls do (`Linked`). For the callee, any other proof of that would do as well as its body.
4. `Program.antt` ties calls to the bodies on both sides, and `program_sound` proves `Linked` for a list of functions in which each calls only later ones.
5. `Report.antt` finds the list, and arguments at which a function that isn't in it goes wrong. It needs no trust: each claim is checked by itself.

## What it means

These are trusted, beyond AnTT:

- **`Source.antt`** is Rust's meaning of the covered part, together with the grammar in `compiler/syntax/specs`. An overflow is a fault, as in the language that MIR has. In a source that isn't well typed, two operands of different types are `unsupported`. Not every source with a type error is refused, though: after `let x = 5;` the `x` may be used as a `u32` and as a `u8`. The compiler has to refuse those.
- **`Mir.antt`** is an evaluator, not the machine of `logic/semantics`. There is no proof that they agree. It checks the left operand of an operator against the type written with it, as the machine does. The machine also checks each value against the type of its variable, which this one doesn't: a wrong type in `Function.variables` isn't noticed. Those of the parameters and the result are compared with the source.
- **`tools/crate.py`** ties the claims to the compiler. It takes the printed terms, writes them as AnTT source, and compares what AnTT holds of that with them again. It doesn't know which source the terms were printed from: `tools/print_crate.sh --check` does. Which number is which function comes from the compiler's list `CrateCode.functions`, and the name in the source is that of the definition that this list gives.
- **A word has 64 bits** in the claims of the two crates. The checker takes either size.

The preconditions of the functions aren't used. Where one is broken, a fault on both sides counts as agreement.
