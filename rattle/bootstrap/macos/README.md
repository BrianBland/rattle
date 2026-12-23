# Running Rattle on Apple Silicon

These commands run from the Foundation repository root in a native arm64 shell.
Use Python 3.11 or newer, Xcode command line tools, Rust with the toolchain
pinned in `antt`, and a trusted native xymoxy v0.1.3 compiler with its matching
`libantt_facade.dylib` beside it. Commands below write to this checkout's
ignored build directories. They do not install a system compiler.

Run [`check_programs.py`](check_programs.py) only in a checkout you trust.
It executes `BUILD.bazel` files as Python. Restricting the available builtins
does not sandbox that code.

## Build a compiler and run the repository's hello world

Set `SEED` to the absolute path of the existing native Rattle executable.
The seed is a trust assumption. The architecture and ad hoc signature checks
below cannot establish who built a binary.

```sh
mac=rattle/bootstrap/macos
(cd antt && cargo build --release --locked -p antt -p antt-core)
python3 -B "$mac/generate_mounts.py"
python3 -B "$mac/generate_sources.py"
python3 -IB "$mac/bootstrap_from_seed.py" --seed "$SEED" -j 4
build/stage1/hello
```

The old parser predates three language items and the Windows target name.
For the first compiler build only, the helper removes those annotations in
temporary copies. It dereferences source symlinks while copying them and
discards the copies before the smoke test. It keeps the seed installation
and the tracked sources unchanged. To repeat just the test, pass
`--smoke-only` in place of `--seed "$SEED"`.

Stage 1 compiles the seven original library crates and
[hello world](../../examples/hello-world-timing/rattle/src/main.rt) to MIR,
then emits and signs an ARM64 Mach-O. The test checks the file type, signature,
exit status, standard output and standard error. The use of `--unproved` for
the native link is explicit.

## Rebuild the full compiler and test it

```sh
python3 -B "$mac/build_rattle.py" self-host build/stage1/bootstrap -j 4
cmp build/stage2/rattle build/stage3/rattle
cmp build/stage3/rattle build/stage4/rattle
python3 -B "$mac/check_native.py" build/rattle
```

Stage 1 builds the full compiler in stage 2. Stages 2 and 3 each build their
successor from the same sources. The latter two builds share the Rust AnTT
facade built for stage 2. The builder compares the compiler executables and
copies the result to `build/rattle` on a match. The comparison checks
reproducibility for that configuration. It cannot establish compiler correctness.
Use a fresh worktree for independent builds since the builder shares a Cargo
workspace and the generated logic tables within one checkout.

`check_native.py` checks that `--print compiler-path` resolves a symlink to
the compiler. To run the separate [refusal tests](../../tests/unproved/refusals.sh),
put GNU `realpath` on `PATH`. They use `realpath -s`, which macOS lacks.

The raw compiler retains the original target default. Pass `--target arm64-macos`
explicitly or use this wrapper, which selects it by default.

```sh
python3 -B "$mac/rattle-macos" build rattle/examples/hello-world-timing/rattle/src/main.rt -o build/hello
build/hello
```

Only `build`, `arm64-link` and `verdict` without `--mir` accept an ARM64 target.
For a staged build, run `mir` without `--target` and pass `--target arm64-macos`
to `arm64-link --unproved`. The front end still uses the default x86-64 Linux
configuration for source conditions. The low-level `object`, `imports` and
`link` commands implement the x86-64 pipeline.

## Proof boundary

The native build and smoke test use `--unproved`. An AnTT verdict for
ARM64 covers the program's MIR. The ARM64 emitter, Darwin runtime, Mach-O
writer and machine execution are outside that verdict.

## Source and credit

* [xy](https://github.com/xymoxy/rattle) developed the Apple Silicon port.
  Its history includes bthnmrgz's code generation optimizations and Daniel
  Morris's work on incremental builds, target support and Darwin system calls.
  The imported backend and bootstrap share files with revision
  `c31dc415a7a11cd810da9801f97f4546e52d647e` of that fork.
* noler-projects adapted the port in the two source snapshots recorded in
  the import commits, `f5b1ec59ccf4bdf346f729c8390dedcf26f7c04f` and
  `7527ef25f3069820cd50935c19c8e32686b2ed33`. ABOY-lm corrected the
  proof scope and Python compatibility. The corresponding commits preserve
  author and assistance credits.
* The Foundation integration reconciles the CLI, Windows handling, host
  identity and bootstrap sources. It adds the temporary seed compatibility
  step and the native hello-world check.
