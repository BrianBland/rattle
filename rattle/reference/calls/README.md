# Functions that call each other, from source to MIR

`reference/validate` checks that the MIR of a function means what its source means, for functions of `u32` and `bool` that call nothing. This folder does the same for a crate whose functions call each other, and for every integer type. The compiler isn't changed, and its driver doesn't run this.

A function is **validated** if AnTT admits a claim about the text of its file and the compiler's own MIR. For `max3`, whose body is `max2(max2(a, b), c)`, the claim is:

    pub max3-agrees : (depth : ℕ) → 17 ≤ depth → (x0 : ℤ) (x1 : ℤ) (x2 : ℤ) →
        Agree (run_text bits64 text depth "max3" [ int u32 x0, int u32 x1, int u32 x2 ])
          (run_mir bits64 functions depth 278929934712358621 [ int u32 x0, int u32 x1, int u32 x2 ])

The name stands there as its bytes. `Agree` says that both sides give the same value or both fault, and that neither leaves what the two evaluators cover. `depth` is how many calls deep a run may go, and 17 is the number of functions in the list. The claim is for all integers, so also for those that the type can't hold.

## What is covered

- `bool`, `u8` to `u128`, `i8` to `i128`, `usize` and `isize`
- `+ - * / %`, comparisons, `let`, blocks, `if` with `else` at the end of a block or as the value of a `let`
- `f(x, …)` for a function of the same file

Not covered, and so **unvalidated**: an `if` anywhere else, such as in an argument, `&&`, `||`, `!`, a negative literal, casts, shifts, loops, `return`, references, methods, generic functions, functions with an attribute, functions with no result, recursion, and calls of another crate.

A function that calls an unvalidated one is unvalidated too.

## Run it

Run `bootstrap/mounts/generate.sh` first. With `ANTT` set to the `antt` binary, `tools/check.sh` takes about a minute and has to show:

| Part | What has to come out |
|---|---|
| the library | Every declaration is admitted |
| `tools/crate.py`, for `crates/chain` and `crates/widths` | `17 validated + 0 mismatch + 0 unvalidated = 17` and `36 validated + 0 mismatch + 0 unvalidated = 36` |
| `tools/controls.py` | `37 of 37 planted bugs refused, 30 of them with arguments at which the two sides differ` |
| `tools/mutants.py` | `631 of 631 mutants` for `chain`, and `264 of 264 mutants` for `widths` |
| `tools/slice2.py` | `300 of 300 verdicts are those of reference/validate` |
| `tools/compare_test.py` | `11 of 11 edited copies of the compiler's terms judged rightly` |

`data/` has the compiler's terms for the two crates. `tools/print_crate.sh CRATE --check` builds a crate with its proofs and compares them.

Many mutants mean the same as the original, such as `max2(b, a)` for `max2(a, b)`. They are refused too, since the checker compares forms and not meanings.

## How it works

1. `Source.antt` and `Mir.antt` say what the two sides mean. Both take what a call gives from outside.
2. `SourceNormal.antt` and `MirTree.antt` bring both sides to one tree of steps. A step applies an operator or calls a function.
3. `Check.antt` compares the two trees and the types. `item_sound` says that a function that passes agrees, if the functions that it calls do (`Linked`). For the callee, any other proof of that would do as well as its body.
4. `Program.antt` ties calls to the bodies on both sides, and `program_sound` proves `Linked` for a list of functions in which each calls only later ones.
5. `Report.antt` finds the list, and arguments at which a function that isn't in it goes wrong. It needs no trust: each claim is checked by itself.

## What it means

These are trusted, beyond AnTT:

- **`Source.antt`** is Rust's meaning of the covered part, together with the grammar in `compiler/syntax/specs`. An overflow is a fault, as in the language that MIR has. In a source that isn't well typed, two operands of different types are `unsupported`.
- **`Mir.antt`** is an evaluator, not the machine of `logic/semantics`. There is no proof that they agree. The machine also checks each value against the type of its variable, which this one doesn't: a wrong type in `Function.variables` isn't noticed. Those of the parameters and the result are compared with the source.
- **`tools/crate.py`** ties the claims to the compiler. It takes the printed terms, writes them as AnTT source, and compares what AnTT holds of that with them again. Which number is which function comes from the compiler's list `CrateCode.functions`, and the name in the source is that of the definition that this list gives.
- **A word has 64 bits** in the claims of the two crates. The checker takes either size.

The preconditions of the functions aren't used. Where one is broken, a fault on both sides counts as agreement.
