# Proving with this package

This package can prove a Rattle crate, on Linux x86-64, with no checkout of the repository and no Bazel. It needs
Python 3.11 or newer (for `cargo-rattle`) and nothing else.

    tar xzf rattle-prove-x86_64-linux.tar.gz
    cd rattle-prove-x86_64-linux
    sha256sum --check --quiet SHA256SUMS
    cd /path/to/your/crate          # Rattle.json, src/lib.rt, specs/, proofs/
    /path/to/rattle-prove-x86_64-linux/cargo-rattle prove

A crate is a folder with `src/lib.rt` (or `src/main.rt` for a program), `specs/` and `proofs/`, as in the repository's
`skills/rattle/SKILL.md`, and a `Rattle.json`:

    {"name": "sift", "version": "0.1.0", "crates": {"sift": {"path": ".", "deps": ["std"]}}}

`prove` copies your crate's files before the first step and reads only the copies, so saving a file while it runs changes
nothing. It says `Proved` only after every step has run and passed. A wrong body, a loop invariant that is too weak
and a hole each give the compiler's message, no `Proved`, and exit status 101.

## What a yes rests on

- This compiler (`rattle`), which links AnTT. Neither is itself verified.
- The logic (`prove/source`, 41 AnTT libraries whose hashes the compiler knows) and the standard library's contracts
  and proofs. `prove/prebuilt` holds the results that Bazel's steps made when this package was made, and
  `prove/KIT.json` lists each file of `prove/` with its size and sha256. `prove` checks them all before it starts. A
  missing, changed or extra file is an error. That shows the files are whole, and not who made them: the archive's
  `SHA256SUMS` is only as good as where you got it.
- A yes says that the contracts hold for the code; it does not say that the contracts are the ones you want. Read `specs/`.
- To trust none of the prebuilt results: `cargo-rattle prove --recheck` checks the logic and the standard library
  again from the texts in `prove/source` (the same steps, from `prove/recipe.json`) and then your crate. It takes
  minutes and about 10 GB of disk in `target/`.

`std/`, `build.sh` and `hello.rt` are as in the plain compiler package: `build.sh` builds a program with no proofs.
