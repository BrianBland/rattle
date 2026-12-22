# Clauses

This checks that the contract which AnTT is given for a function is the one that its source says. The compiler makes that statement from the text of `requires`, `ensures` and the marks, and nothing else checks the step (`docs/THREAT_MODEL_DETAILS.md`). A clause that is lost or misread there leaves a proof of something else.

| File | Content |
|---|---|
| `src/Syntax.antt` | `Contract`: named clauses, when a call ends, and when it may panic. Its terms have sorts |
| `src/Meaning.antt` | `statement`: what a `Contract` says of a call, with the operators that a clause's text gets from `RattleGenerated.Prelude` |
| `src/Statements.antt` | The compiler's statements for 25 functions, moved by a script |
| `src/Readings.antt` | The same contracts, read by hand from the source, and `NAME-same`: both are equal for all arguments |
| `src/Words.antt`, `src/Expressions.antt`, `src/Clauses.antt` | The reader of a clause: its words, how they group, and what they say. Each result comes with a derivation in a relation that states the rules (`Splits`, `Reads`, `Denotes`, `States`) |
| `src/Functions.antt` | The reader of a function: `Item crate text Γ s c` says that the text is a function with the contract `c`. The tree comes from the language's own grammar, `Rattle.syntax.specs.Grammar.file` |
| `src/Texts.antt`, `src/Chain.antt` | The text of each of the 25 functions, and for each that it says what the compiler stated, for all arguments |
| `controls/` | Readings with one mistake in each, which AnTT has to refuse. A few still mean the same as the text, such as `other + self` for `self + other`. They are refused because AnTT doesn't compute one to the other |
| `crates/shapes` | Functions with shapes that are rare in the library |
| `data/` | The compiler's kernel terms, as `antt print` shows them, and the census of the library's clauses |

## Checking it

Run `bootstrap/mounts/generate.sh` first. With `ANTT` set to the `antt` binary:

| Command | What has to come out |
|---|---|
| `$ANTT check --no-cache src` | Every declaration is admitted |
| `tools/check_statements.sh` | `25 of 25 statements are the compiler's`, and `7 of 7 edited terms refused` |
| `tools/controls.sh` | `429 of 429 planted bugs refused`, and `392 of 392 wrong texts refused`. Each wrong text can still be read, which AnTT checks too. 67 harmless edits are admitted, and 186 texts of forms that are left out are not read |
| `tools/census_test.sh` | `census.txt: same`, and both planted clauses are counted |

After an edit of `src/Readings.antt`, run `tools/controls.py write`. After one of a covered function's text, run `tools/texts.py src/Texts.antt`, `tools/chain.py src/Chain.antt` and `tools/text_controls.py write`.

To print a crate's terms again, build its contracts alone:

    bazel build --aspects=//reference/clauses:contracts.bzl%contracts --output_groups=contracts //library/core:core

Then give what `antt print` shows of each `Rattle-core-contracts*.oantt` in `core.contracts.cache` to `tools/extract.py`.

## What it means

For one of the 25 functions, the statement that callers and the proof of its body use has the clauses of the hand reading: the same names, in the same order, with the same meaning, and the same marks.

It doesn't say that the reading is right. A person compares it with the text. Nor does it say anything of:

- a function with a starred or an IO clause, a `spec`, a ghost parameter or a bound whose methods the contract names, since a `Statement` has no place for them. `RefSlice::len` is left out for its `spec rows`.
- a function that never returns. `-> !` is read as the unit type, as the compiler's term has it.
- the integer type of a value. `u8` and `usize` are both `ℕ` in a contract, here as in the compiler's term.
- the effects a function is allowed, which are in the compiler's `NAME-allows`. The terms in `data/` leave it out.
- the function's body.

## What the reader leaves out

It gives nothing for a text with something that it has no rule for: a word that is no binder, number or operator of the table, `¬`, `↔`, `λ`, a type ascription, a signed or a floating type, a bound on a type parameter, a trait's `impl`, a starred clause, one named `io`, two clauses of one name, a function called `main`, a `spec`, a ghost parameter, an attribute that it doesn't know. So a function is left out rather than read wrongly.

A line break counts as a space. AnTT's layout would end a term at a line that is too far to the left, so the compiler refuses such a text and has no statement for it.

## What is trusted

- The compiler binary that wrote the terms, and `antt print`.
- `tools/compare_statements.py`. Its head lists the rewrites that it makes. One replaces a level variable by 0, and one leaves out `these-ghosts` and `this-call`, which it checks are unused. `tools/statements_to_antt.py` isn't trusted, since its result is compared.
- That the `-requires`, `-ensures`, `-total_if` and `-panics_only_if` of a function are what its contract is built from. The record `NAME-contract` is not read.
- `tools/texts.py`, which cuts a function out of its file and writes a macro's type for `$T`. That the compiler expands the macro so is not checked.
- The rules of `src/Functions.antt` that no relation states apart from the reader: the sort of each type, how clauses are named, and what a mark means. `char` and the unsigned types are `nat`, and `RefSlice` and `MutSlice` are core's.
- The logic's definitions, which both sides use.
