# Clauses

This checks that the contract which AnTT is given for a function is the one that its source says. The compiler makes that statement from the text of `requires`, `ensures` and the marks, and nothing else checks the step (`docs/THREAT_MODEL_DETAILS.md`). A clause that is lost or misread there leaves a proof of something else.

| File | Content |
|---|---|
| `src/Syntax.antt` | `Contract`: named clauses, when a call ends, and when it may panic. Its terms have sorts |
| `src/Sorts.antt`, `src/Operations.antt` | The sorts, and a table of the names that a clause may use from core's `specs` and the integers: how each is written, what it takes and which definition it means. The definitions are core's own files, by the links in `mounts/core` |
| `src/Meaning.antt` | `statement`: what a `Contract` says of a call, with the operators that a clause's text gets from `RattleGenerated.Prelude` |
| `src/Statements.antt` | The compiler's statements for 25 functions, moved by a script |
| `src/Readings.antt` | The same contracts, read by hand from the source, and `NAME-same`: both are equal for all arguments |
| `src/Words.antt`, `src/Expressions.antt`, `src/Clauses.antt` | The reader of a clause: its words, how they group, and what they say. Each result comes with a derivation in a relation that states the rules (`Splits`, `Reads`, `Denotes`, `States`) |
| `src/Functions.antt` | The reader of a function: `Item crate text Γ s c` says that the text is a function with the contract `c`. The tree comes from the language's own grammar, `Rattle.syntax.specs.Grammar.file` |
| `src/Ghosts.antt` | A trait's clause with what an `impl` says of the trait's ghosts in the place of their names |
| `src/Texts.antt`, `src/Chain.antt` | The text of each of the 25 functions, and for each that it says what the compiler stated, for all arguments |
| `src/Compare.antt`, `src/Examples.antt`, `src/Check.antt` | The checker. `check_clauses` gives `validated` with a proof that both sides state the same, `mismatch` with values where they differ, or `unvalidated` with a reason. `validated-says` is what the first one means |
| `controls/` | Readings with one mistake in each, which AnTT has to refuse. A few still mean the same as the text, such as `other + self` for `self + other`. They are refused because AnTT doesn't compute one to the other |
| `crates/shapes` | Functions with shapes that are rare in the library |
| `data/` | The compiler's kernel terms, as `antt print` shows them, and the census of the library's clauses |

## Checking it

Run `bootstrap/mounts/generate.sh` first. With `ANTT` set to the `antt` binary:

| Command | What has to come out |
|---|---|
| `$ANTT check --no-cache src` | Every declaration is admitted |
| `tools/check_statements.sh` | `25 of 25 statements are the compiler's`, and `7 of 7 edited terms refused` |
| `tools/controls.sh` | `429 of 429 planted bugs refused`, and `431 of 431 wrong texts refused`. Each wrong text can still be read, which AnTT checks too. 67 harmless edits are admitted, and 186 texts of forms that are left out are not read |
| `tools/specs_test.sh` | The controls of clauses about signed integers, `Option`, pairs and core's `specs`, of a trait's clauses in an `impl`, and of `Wrapping` and `Saturating`. It takes 34 functions, 33 methods of traits, 27 functions of the two types and one of a `NonZero`, which use every width and row of the table between them. `14 of 14 edited terms refused`, each for the reason that its edit gives, and every mutant and changed text |
| `tools/mutate.sh core TERMS` | The counts for core below, `40372 of 40372 mutants of 2823 functions refused` and `11914 of 11914 changed texts of 1027 functions refused` |
| `tools/report_test.sh` | `3 of 3 edited statements found`, `24 of 24 misleading sources read rightly`, and `27 of 27 misleading sources and terms have the right outcome`: texts and terms that two reviews misled the report with, or could have |
| `tools/census_test.sh` | `census.txt: same`, and both planted clauses are counted |

After an edit of `src/Readings.antt`, run `tools/controls.py write`. After one of a covered function's text, run `tools/texts.py src/Texts.antt`, `tools/chain.py src/Chain.antt` and `tools/text_controls.py write`.

`TERMS` is a new folder that `tools/print_terms.sh core TERMS` fills. To build a crate's contracts alone:

    bazel build --aspects=//reference/clauses:contracts.bzl%contracts --output_groups=contracts //library/core:core

Then give what `antt print` shows of each `Rattle-core-contracts*.oantt` in `core.contracts.cache` to `tools/extract.py`.

## The library's core

`tools/report.sh core` gives each of the crate's 9,137 functions an outcome, where each copy that a macro makes of a function counts. With `OUTCOMES=FILE` it writes them there, one line for each function.

| Outcome | Functions |
|---|---|
| validated: AnTT admits that its text says the compiler's statement | 2,823 |
| mismatch | 0 |
| unvalidated | 5,723 |
| without a clause, in the text and for the compiler | 591 |

The compiler shows 7,395 functions with a clause, so 38.2% of these are covered. 1,221 of the validated ones are in an `impl` of a trait, where the clauses are the trait's and the ghosts in them are the `impl`'s. Most of the 2,823 are copies that a macro makes for each integer type: there are 1,027 ways in which their clauses are written. What stands in the way of the others first is mostly a bound's methods (1,701), a type of the crate (1,513, all but `Option`, `NonZero`, the slices, `Wrapping` and `Saturating`), a floating number (540) or a predicate of the crate (369).

The 9,137 are the functions that the compiler has a contract for in `Rattle-core-contracts`. The report also counts 1,211 functions that have a clause in the text and aren't among them: 1,139 are private to the crate or in an `impl` that is, and 72 are public but have another number in the compiler's name for their `impl`. Nothing is checked for these.

Only `validated` is AnTT's verdict. That a function is in the last row, or that it is a mismatch because the compiler lost its clauses or its trait's, is what `tools/report.py` finds in the text. For 426 functions the compiler has no clause and the script finds no text or no trait, or an item that it can't read beside them, so a lost clause of theirs would not be seen as one. They count as unvalidated.

A mismatch comes with values for which the clauses differ, or with how their form does, such as another name or a clause too few.

The mutants change the compiler's term in one place each, in the ways that `tools/mutate.py` lists, and the changed texts do the same on the other side, for one function of each of the 1,027 ways. Of these, 1,474 are refused only because they can no longer be read, such as each that names another trait. The checker gives values or another form for 18,896 of the mutants and leaves 21,476 undecided: it tries no values for the relations of `specs`, and an `≡` with its sides swapped is not the same to it. None is validated. They are no proof that every other change would be refused: `validated-says` is.

## Using the checker

The compiler's driver doesn't run this. To have a verdict on a function, give `check_clauses` these:

- the marks of its crate (`is_total` and `never_panics`, of `#![total]` and `#![never_panics]`)
- the function's text in UTF-8, alone or within its `impl`, after macros are expanded
- the statement that the compiler emits, as a `Contract`. `deep_contract` in `tools/statements.py` makes one from the kernel's term
- numbers to try for a counterexample. They have no part in `validated`

Then `validated-says` turns the verdict into the claim about the compiler's own statement, if that equals `statement` of the `Contract` by `refl`. `tools/report.py` writes all of this for a crate.

## What it means

For one of the 25 functions, the statement that callers and the proof of its body use has the clauses of the hand reading: the same names, in the same order, with the same meaning, and the same marks.

It doesn't say that the reading is right. A person compares it with the text. Nor does it say anything of:

- a function with a starred or an IO clause, a `spec`, a ghost parameter or a bound whose methods the contract names, since a `Statement` has no place for them. `RefSlice::len` is left out for its `spec rows`.
- a function that never returns. `-> !` is read as the unit type, as the compiler's term has it.
- the integer type of a value. `u8` and `usize` are both `ℕ` in a contract, here as in the compiler's term.
- the effects a function is allowed, which are in the compiler's `NAME-allows`. The terms in `data/` leave it out.
- the function's body.

## What the reader leaves out

It gives nothing for a text with something that it has no rule for: a word that is no binder, number, operator or row of the table, `↔`, a `λ` that isn't a width's or a ghost's, a type ascription, a floating type, a bound on a type parameter, a bound of a trait's `impl`, a method that the `impl` leaves to the trait, a starred clause, one named `io`, two clauses of one name, a function called `main`, a `spec`, a ghost parameter, an attribute that it doesn't know. So a function is left out rather than read wrongly.

A line break counts as a space. AnTT's layout would end a term at a line that is too far to the left, so the compiler refuses such a text and has no statement for it.

## What is trusted

- The compiler binary that wrote the terms, and `antt print`.
- `tools/compare_statements.py`. Its head lists the rewrites that it makes. One replaces a level variable by 0, and one leaves out `these-ghosts` and `this-call`, which it checks are unused. `tools/statements_to_antt.py` isn't trusted, since its result is compared.
- That the `-requires`, `-ensures`, `-total_if` and `-panics_only_if` of a function are what its contract is built from. The record `NAME-contract` is not read.
- `tools/unfold.py`. For a trait's method in an `impl` the compiler states the trait's own definition at the members of the `impl`, and this works that out as AnTT would: a function at its arguments, and a field of a record. It refuses a term where a binder would catch another's name. `tools/unfold_test.py` has its controls.
- `tools/traits.py` with `../bodies/tools/items.py`. They find a function by the name that the compiler gives it, expand the crate's macros, and cut out the function in its `impl`, and for a trait's method the trait too, with all of their types and ghosts. That the compiler expands a macro so is not checked. The types of a trait's own parameters aren't read: each sort is from the `impl`'s function.
- That these two know what a name means. AnTT takes a type such as `u32` or `Wrapping`, a trait, and a word such as `max` by its name alone. The scripts follow the name through `use`, `*` and the prelude, and leave the function out if it may be anything else, if a `ghost` line gives such a word another meaning, or if its module has an item that they can't read.
- `src/Operations.antt`, which says what a name of `specs` means. `tools/names_test.py` compares it with core's files. A clause or a ghost that names `specs` is read only in core.
- `src/Sorts.antt`, whose records `Wrapping` and `Saturating` stand for core's two types. `tools/names_test.py` compares them with the compiler's definitions, and the report with the source's.
- For the 25 functions of `src/Texts.antt`, `tools/texts.py`, which cuts them out of their files and writes a macro's type for `$T`.
- The rules of `src/Functions.antt` that no relation states apart from the reader: the sort of each type, how clauses are named, and what a mark means. `char` and the unsigned types are `nat`, the signed ones are `integer`, a `NonZero` is its number, and `RefSlice`, `MutSlice`, `Wrapping` and `Saturating` are core's.
- The logic's definitions, which both sides use.
