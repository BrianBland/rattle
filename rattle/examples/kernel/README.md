# A kernel for AnTT, in Rattle

The aim is a program that decides whether the declarations of a core text are well typed, as AnTT's two Rust kernels do, with a
proof that it accepts only what a written transcription of the rules derives. **It is a part of a kernel, and no part of that proof exists yet.** It has the
rules of universes and levels, functions, records (literal and declared), `let`, annotations and definitions. A file with anything else is `unsupported`.

It stays a separate program. Neither `antt check` nor `antt-core` calls it, and nothing trusts its answers.

| Folder | Contents |
|---|---|
| `src/` | The kernel, in Rattle's Rust dialect: a fault in it aborts, and an abort is no yes |
| `cli/` | The program, `rattle-kernel` |
| `corpus/` | What the two Rust kernels say of each fixture, and of 23,550 mutants of the accept fixtures and of the accepted files of `tests/`. [How it was made](corpus/README.md) |
| `tests/` | Core texts for the rules that the kernel has, each with its verdict in the first line. The Rust kernels agree with every one |
| `tools/` | The harness |

| File of `src/` | What it does |
|---|---|
| `lexer`, `parser`, `tree`, `print` | Core text to a tree, and back |
| `fragment` | The fence: refuses a file with any form or declaration that has no rule here, before anything is decided |
| `scope` | Names to numbers: bound variables are indices, and the variables of the context are numbers of their own |
| `level`, `term` | Levels in a normal form; terms and substitution |
| `eval`, `conv`, `check` | Evaluation by substitution, conversion directed by the type, typing |
| `load` | The declarations of a file, one after another |

## The comparison

A kernel reads one file and prints one line: `accept` (exit status 0), `reject KIND ITEM` (1), `limit WHAT` (3), or `unsupported WHY ITEM` (4), which is
a refusal too. Run these from this folder. `ANTT_TOOLS` names the folder of `antt` and `antt-core`.

```sh
python3 tools/reference.py            # asks the Rust kernels about each fixture whose hash is new
python3 tools/reference.py --summary
python3 tools/mutate.py               # the same, about each mutant
python3 tools/mutate.py --summary
python3 tools/compare.py KERNEL [--mutants] [--area AREA] [--why]
python3 tools/controls.py BUILD       # plants a fault in a copy of the kernel, 80 times
```

`compare.py` exits with 1 if the kernel accepts a file that the header or any of the three verdicts refuses. Two stubs test it: over the fixtures,
`tools/stub_unsupported.sh` scores 0 `FALSE_YES`, and `tools/stub_accept.sh` 1,181 (before `tests/`
was added), one for each file that is not accepted by all.

| | Files | Agrees: yes | Agrees: no | `unsupported` | Wrong no | Wrong yes |
|---|---:|---:|---:|---:|---:|---:|
| AnTT's fixtures and judge tests | 2,296 | 28 | 99 | 2,169 | 0 | 0 |
| `tests/` | 96 | 9 | 87 | 0 | 0 | 0 |
| Mutants | 23,550 | 128 | 2,352 | 21,070 | 0 | 0 |

**Most fixtures are out of reach until the kernel has data declarations:** 1,279 of the 2,169 that it refuses as `unsupported` declare one.

`controls.py` catches 79 of its 80 planted faults. The survivor is in a check that nothing reaches: the fields of a declared record that lacks a parameter, which
is no type, so no rule asks for them. `BUILD SOURCE OUTPUT` is a command that builds the program from a copy of this folder.

```sh
cd ../..; bazel build //examples/kernel/cli                        # with its proofs, about 30 seconds after the standard library's
python3 tools/round_trip.py ../../bazel-bin/examples/kernel/cli/cli
```

**What the proofs say so far.** The build's verdict is Rattle's for safe code with no contract: no undefined behavior. It says nothing of whether a
text is read rightly, or whether an accepted file is well typed. Only tests say that. For the reader: on all fixtures and mutants, what the reader takes prints back to the same tree, and what it refuses `antt check`
refuses as `Parse`.

## Core text of a library

`antt print --standalone FILE.antt`, with `"Prim.` written as another prefix, is one file that holds all that it needs, and `antt-core` takes it:

```sh
antt print --standalone antt/lib/src/Sorted.antt | sed 's/"Prim\./"Own./g' > Sorted.core.antt
```

A module that uses native literals (`solver/src/Order.antt`, `native/src/Bits.antt`) prints a text that `antt-core` refuses, since core text has none of them.
