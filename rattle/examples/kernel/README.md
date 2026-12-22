# A kernel for AnTT, in Rattle

The aim is a program that decides whether the declarations of a core text are well typed, as AnTT's two Rust kernels do, with a
proof that it accepts only what a written transcription of the rules derives. **Of that proof only the part about levels exists.** It has the
rules of universes and levels, functions, records (literal and declared), data declarations with their eliminators (parameters, indices, several sorts, constructors with dimensions and faces), `let`,
annotations, definitions and axioms; the interval, cofibrations, systems, partial types, cubical subtypes and extension types; `coe` and `hcom` at every type, with `fcoe` and `tcoe`;
V types and composites of types; and proposition symbols and sealed constants. A file with a native literal is `unsupported`.

It stays a separate program. Neither `antt check` nor `antt-core` calls it, and nothing trusts its answers.

| Folder | Contents |
|---|---|
| `src/` | The kernel, in Rattle's Rust dialect: a fault in it aborts, and an abort is no yes |
| `cli/` | The program, `rattle-kernel` |
| `corpus/` | What the two Rust kernels say of each fixture, and of 25,111 mutants of the accept fixtures and of the accepted files of `tests/`. [How it was made](corpus/README.md) |
| `tests/` | Core texts for the rules that the kernel has, each with its verdict in the first line. The Rust kernels agree with every one |
| `tools/` | The harness |
| `specs/`, `proofs/` | The rules, transcribed in AnTT, and the proofs of the contracts in `src/` |

| File of `src/` | What it does |
|---|---|
| `lexer`, `parser`, `tree`, `print` | Core text to a tree, and back |
| `fragment` | The fence: refuses a file with any form or declaration that has no rule here, before anything is decided |
| `scope` | Names to numbers: bound variables are indices, and the variables of the context are numbers of their own |
| `class` | The walk of `raw-terms.md`: each place asks for text of one class, under a face that cannot hold too |
| `level`, `term` | Levels in a normal form; terms and substitution |
| `cof` | Cofibrations: what is assumed, what it entails, and the conjunctions that cover a hypothesis |
| `kan` | What `coe`, `hcom` and `tcoe` compute to at each type |
| `universe` | V types and composites of types: when they are formed, what is in them, and `coe` and `hcom` at them |
| `boundary` | The faces of a constructor: their equations, the grammar of the terms on them, and the dependent reading that types the eliminator's methods |
| `eval`, `conv`, `check` | Evaluation by substitution, conversion directed by the type, typing |
| `signature`, `data` | Data declarations: their shape with strict positivity; their typing, the eliminators and how these compute |
| `load` | The declarations of a file, one after another |

## The comparison

A kernel reads one file and prints one line: `accept` (exit status 0), `reject KIND ITEM` (1), `limit WHAT` (3), or `unsupported WHY ITEM` (4), which is
a refusal too. As with `antt-core`, `--allow-axioms NAME,...` lets the axioms of these names through, and without it a file with an axiom is refused. Run these from this folder. `ANTT_TOOLS` names the folder of `antt` and `antt-core`.

```sh
python3 tools/reference.py            # asks the Rust kernels about each fixture whose hash is new
python3 tools/reference.py --summary
python3 tools/mutate.py               # the same, about each mutant
python3 tools/mutate.py --summary
python3 tools/compare.py KERNEL [--mutants] [--area AREA] [--why]
python3 tools/controls.py BUILD       # plants each of 445 faults in a copy of the kernel
```

`compare.py` exits with 1 if the kernel accepts a file that the header or any of the three verdicts refuses. Two stubs test it: over the fixtures,
`tools/stub_unsupported.sh` scores 0 `FALSE_YES`, and `tools/stub_accept.sh` 1,181 (before `tests/`
was added), one for each file that is not accepted by all.

| | Files | Agrees: yes | Agrees: no | `unsupported` | Wrong no | Wrong yes |
|---|---:|---:|---:|---:|---:|---:|
| AnTT's fixtures and judge tests | 2,296 | 1,115 | 1,179 | 2 | 0 | 0 |
| `tests/` | 226 | 30 | 196 | 0 | 0 | 0 |
| Mutants | 25,111 | 3,442 | 21,647 | 22 | 0 | 0 |

What is `unsupported`: a declaration that takes a name under `Prim`, which `antt-core` refuses and no rule does (2 files and 13 mutants). Nine mutants meet the step limit.

`controls.py` catches 434 of its 445 planted faults. The eleven survivors change no answer:

- Others stand before four of the checks. No rule asks for the fields of a declared record that lacks a parameter, which is no type. The walk refuses a pretype before
  `hcom` does. A later constructor in a face is out of scope. And two `tcoe` of one line and one argument have the same indices, since the argument's type has them.
- The same holds of four faults in the comparison of two `cap`: their argument is one neutral term, whose type gives the composite.
- Three wrong parts of a `vin` or a `box` that a Kan rule builds are never read: at the face where such a part counts, the type is another, and `coe` or `hcom` is computed anew there.

`BUILD SOURCE OUTPUT` is a command that builds the program from a copy of this folder.

```sh
cd ../..; bazel build //examples/kernel/cli                        # with its proofs, about 30 seconds after the standard library's
python3 tools/round_trip.py ../../bazel-bin/examples/kernel/cli/cli
```

**What the proofs say so far.** The build's verdict is Rattle's: no undefined behavior, and the contracts of `src/level.rt`. Each function there is proved to do
what its row of section 5 of `theory.md` says (T5.1 to T5.5, transcribed in `specs/Levels.antt`): `equal` and `at_most` say yes only of levels that are equal, or
in order, under every assignment. `specs/Judgments.antt` transcribes the typing rules for universes, functions, records and definitions, with checked example
derivations in `proofs/Examples.antt`. **No theorem connects the typing code to those rules yet**, so nothing proved says that an accepted file is well typed. Only
tests say that. For the reader: on all fixtures and mutants, what the reader takes prints back to the same tree, and what it refuses `antt check`
refuses as `Parse`.

## Core text of a library

`antt print --standalone FILE.antt`, with `"Prim.` written as another prefix, is one file that holds all that it needs, and `antt-core` takes it:

```sh
antt print --standalone antt/lib/src/Sorted.antt | sed 's/"Prim\./"Own./g' > Sorted.core.antt
```

A module that uses native literals (`solver/src/Order.antt`, `native/src/Bits.antt`) prints a text that `antt-core` refuses, since core text has none of them.
