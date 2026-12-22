# A kernel for AnTT, in Rattle

The aim is a program that decides whether the declarations of a core text are well typed, as AnTT's two Rust kernels do, with a
proof that it accepts only what a written transcription of the rules derives. **It has no kernel yet:** so far it reads and prints core
text, and answers `unsupported` or `reject Parse`.

It stays a separate program. Neither `antt check` nor `antt-core` calls it, and nothing trusts its answers.

| Folder | Contents |
|---|---|
| `src/` | The reader and the printer, in Rattle's Rust dialect: a fault in them aborts, and an abort is no yes |
| `cli/` | The program, `rattle-kernel` |
| `corpus/` | What the two Rust kernels say of each fixture, and of 22,619 mutants of the accept fixtures. [How it was made](corpus/README.md) |
| `tools/` | The harness |

## The comparison

A kernel reads one file and prints one line: `accept` (exit status 0), `reject KIND ITEM` (1), `limit WHAT` (3), or `unsupported WHY ITEM` (4), which is
a refusal too. Run these from this folder. `ANTT_TOOLS` names the folder of `antt` and `antt-core`.

```sh
python3 tools/reference.py            # asks the Rust kernels about each fixture whose hash is new
python3 tools/reference.py --summary
python3 tools/mutate.py               # the same, about each mutant
python3 tools/mutate.py --summary
python3 tools/compare.py KERNEL [--mutants] [--area AREA] [--why]
```

`compare.py` exits with 1 if the kernel accepts a file that the header or any of the three verdicts refuses. Two stubs test it: over the fixtures,
`tools/stub_unsupported.sh` scores 0 `FALSE_YES`, and `tools/stub_accept.sh` 1,181, one for each file that is not accepted by all.

```sh
cd ../..; bazel build //examples/kernel/cli                        # with its proofs, about 40 seconds after the standard library's
python3 tools/round_trip.py ../../bazel-bin/examples/kernel/cli/cli
```

**What the proofs say so far.** The build's verdict is Rattle's for safe code with no contract: no undefined behavior. It says nothing of whether a
text is read rightly. Tests say that: on all fixtures and mutants, what the reader takes prints back to the same tree, and what it refuses `antt check`
refuses as `Parse`.

## Core text of a library

`antt print --standalone FILE.antt`, with `"Prim.` written as another prefix, is one file that holds all that it needs, and `antt-core` takes it:

```sh
antt print --standalone antt/lib/src/Sorted.antt | sed 's/"Prim\./"Own./g' > Sorted.core.antt
```

A module that uses native literals (`solver/src/Order.antt`, `native/src/Bits.antt`) prints a text that `antt-core` refuses, since core text has none of them.
