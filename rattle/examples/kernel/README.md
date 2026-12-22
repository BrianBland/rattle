# A kernel for AnTT, in Rattle

The aim is a program that decides whether the declarations of a core text are well typed, as AnTT's two Rust kernels do, with a
proof that it accepts only what a written transcription of the rules derives. **It has no kernel yet:** this folder holds the harness that a
kernel will be compared by.

It stays a separate program. Neither `antt check` nor `antt-core` calls it, and nothing trusts its answers.

| Folder | Contents |
|---|---|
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
