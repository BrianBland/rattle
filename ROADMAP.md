# Roadmap

Rattle is a language that looks like Rust and lets you prove what a function promises. We build it from the inside out: first the core (the compiler, the language, the proofs and the library), then the tools around it, then more platforms, then the web stack. A step is done when the check in its "Done when" column passes, and that check is a test or a command that its issue names.

The page has no dates, because we promise none. What works today, feature by feature, is in the [functionality checklist](docs/project/FUNCTIONALITY-CHECKLIST.yaml), and [Platforms and proof levels](docs/platforms.md) says what each level means.

<sub><img src="docs/images/readme/progress.svg" width="16" height="16" align="absmiddle" alt="In progress" title="In progress"> Started&emsp;In review: a pull request is open&emsp;<img src="docs/images/readme/planned.svg" width="16" height="16" align="absmiddle" alt="Planned" title="Planned"> Free to take: comment on the issue, or open one</sub>

## Done

- The compiler builds itself on Linux x86-64, and its last two builds are byte for byte equal. That was one run on one machine and took 2 h 28 min ([the record](rattle/docs/bootstrap-linux.md)). A second machine is untested.
- A first program, built, run and timed against Rust ([the note](rattle/docs/hello-world-timing.md)).
- A preview of the compiler for Windows. Its programs run, and nothing about them is proved ([Rattle on Windows](rattle/docs/windows.md)).
- `cargo rattle`, the command half of a package manager ([stack/cargo-rattle](stack/cargo-rattle/README.md)).
- A web stack in [`stack/`](stack/README.md). It is tested, and proofs cover only nine parts of `crypto` and the request-head reader of `http`.

## Now: the core

The compiler, the language, the proofs and the library come first. Everything else waits for them.

| Status | Goal | Done when | Issue |
|:-:|:--|:--|:--|
| <img src="docs/images/readme/progress.svg" width="16" height="16" align="absmiddle" alt="In progress" title="In progress"> | **Known compiler faults.** Every known way to get a wrong verdict is fixed, or the compiler refuses the program. | Each [known hole](rattle/docs/THREAT_MODEL.md#known-holes) and [known front-end bug](rattle/docs/THREAT_MODEL.md#known-bugs-in-the-front-end) has a test under `rattle/tests` that shows the fix or the refusal, and its entry leaves the threat model. | [#1](https://github.com/rattle-foundation/rattle/issues/1) |
| <img src="docs/images/readme/progress.svg" width="16" height="16" align="absmiddle" alt="In progress" title="In progress"> | **Proofs on every change.** A broken proof turns a pull request red. | A workflow builds `//compiler:proved` and `//compiler:verdicts` on every change to the compiler, the library or AnTT, and the long Linux landing gate is a required check. No workflow runs Bazel today. | [#23](https://github.com/rattle-foundation/rattle/issues/23) |
| [In review](https://github.com/rattle-foundation/rattle/pull/97) | **Source checked against MIR.** A proof is about your source, not only about the compiler's own form of it. | The [source check](rfcs/0000-source-validation.md) accepts functions with loops, calls and `match`, and one command prints how many functions of `core` and `std` it covers. | [#7](https://github.com/rattle-foundation/rattle/issues/7) |
| <img src="docs/images/readme/progress.svg" width="16" height="16" align="absmiddle" alt="In progress" title="In progress"> | **A second proof checker.** One checker bug cannot pass a false proof. | A second checker, written in Rattle with no AnTT code, has its contracts proved and accepts all of AnTT's library. | [#8](https://github.com/rattle-foundation/rattle/issues/8) |
| <img src="docs/images/readme/progress.svg" width="16" height="16" align="absmiddle" alt="In progress" title="In progress"> | **Prove without Bazel.** `cargo rattle prove` works with an installed compiler. | On a machine with no checkout, `cargo rattle prove` proves the package that `cargo rattle new` makes and refuses one with a false contract, naming it. Windows has no proof kit yet. | [#15](https://github.com/rattle-foundation/rattle/issues/15) |
| <img src="docs/images/readme/progress.svg" width="16" height="16" align="absmiddle" alt="In progress" title="In progress"> | **A download.** You try Rattle without building it for hours. | A machine that never saw the repository installs a published archive, checks its checksum, and runs `cargo rattle new hello` and `cargo rattle run`. A first preview is tracked here; it has no date. | [#24](https://github.com/rattle-foundation/rattle/issues/24) |

## Next: more of the language, then the tools

| Status | Goal | Done when | Issue |
|:-:|:--|:--|:--|
| <img src="docs/images/readme/progress.svg" width="16" height="16" align="absmiddle" alt="In progress" title="In progress"> | **A proved standard library.** Every public function says what it does. | Every public function of `std` has a contract. | [#17](https://github.com/rattle-foundation/rattle/issues/17) |
| <img src="docs/images/readme/progress.svg" width="16" height="16" align="absmiddle" alt="In progress" title="In progress"> | **Missing Rust features.** Rust programs port without hitting a gap. | Procedural macros, `asm!`, unions, async closures and the rest of the [tracked list](rattle/docs/REFERENCE.md) work or are refused with a clear error. | [#33](https://github.com/rattle-foundation/rattle/issues/33) |
| <img src="docs/images/readme/planned.svg" width="16" height="16" align="absmiddle" alt="Planned" title="Planned"> | **A language reference.** One text says what each construct means. | Each construct has an entry, and a public test suite holds any compiler to it. | [#104](https://github.com/rattle-foundation/rattle/issues/104) |
| <img src="docs/images/readme/planned.svg" width="16" height="16" align="absmiddle" alt="Planned" title="Planned"> | **What is proved, at a glance.** One list per build. | A build prints which functions are proved, which are only tested and which are assumed. | [#105](https://github.com/rattle-foundation/rattle/issues/105) |
| <img src="docs/images/readme/planned.svg" width="16" height="16" align="absmiddle" alt="Planned" title="Planned"> | **Readable proof errors.** A refused proof shows why. | A refusal shows values that break the contract, in the terms of your code. | [#106](https://github.com/rattle-foundation/rattle/issues/106) |
| <img src="docs/images/readme/progress.svg" width="16" height="16" align="absmiddle" alt="In progress" title="In progress"> | **Editor support.** Feedback while you type. | Errors, go to definition and open proof goals show in an editor. The [language server](stack/lsp/README.md) covers errors, definitions, hover and completion; open goals are missing. | [#107](https://github.com/rattle-foundation/rattle/issues/107) |
| <img src="docs/images/readme/progress.svg" width="16" height="16" align="absmiddle" alt="In progress" title="In progress"> | **Debugger.** Step through a Rattle program. | `gdb` steps through a test program line by line, shows an integer local and prints a backtrace of three nested calls. | [#27](https://github.com/rattle-foundation/rattle/issues/27) |
| <img src="docs/images/readme/planned.svg" width="16" height="16" align="absmiddle" alt="Planned" title="Planned"> | **Try a proof in the browser.** Nothing to install. | One static page checks a small AnTT proof in the browser and shows an open goal or error where it occurs. | [#48](https://github.com/rattle-foundation/rattle/issues/48) |
| <img src="docs/images/readme/progress.svg" width="16" height="16" align="absmiddle" alt="In progress" title="In progress"> | **Packages.** You publish and add a package by name. | The package index and its website are online, and `cargo rattle search`, `add` and `publish` work against them. The commands exist; the index does not. | [#28](https://github.com/rattle-foundation/rattle/issues/28) |

## Platforms

A proof about your program holds on every platform that its crate allows. A proof about the machine code needs a model of that processor and system.

| Platform | Today | Next | Issue |
|---|---|---|---|
| Linux x86-64 | Proved down to the machine code | Keep it so | |
| Windows x86-64 | A compiler preview, cross-built from Linux. Its programs run, unproved | A `rattle.exe` that CI builds and tests; proofs for Windows programs, on the model in `win-model/` | [#29](https://github.com/rattle-foundation/rattle/issues/29), [#30](https://github.com/rattle-foundation/rattle/issues/30) |
| macOS on Apple silicon | AnTT runs; the compiler does not | The compiler runs natively | [#32](https://github.com/rattle-foundation/rattle/issues/32) |
| Linux ARM64 | AnTT builds | A processor model (a small part exists in `arm64-model/`), then a backend | [#31](https://github.com/rattle-foundation/rattle/issues/31) |
| WebAssembly, RISC-V, Android, iOS, bare metal | WebAssembly has a design: [the RFC](rfcs/0000-wasm-target.md). The others are planned | A processor model and a first program for each | [#34](https://github.com/rattle-foundation/rattle/issues/34) |
| GPUs, AI chips and Python | A model of NVIDIA PTX is in `ptx-model/`; the compiler writes PTX kernels and [`stack/gpu`](stack/gpu/README.md) launches them | A proved kernel, a Python wheel | [#41](https://github.com/rattle-foundation/rattle/issues/41), [#42](https://github.com/rattle-foundation/rattle/issues/42), [#43](https://github.com/rattle-foundation/rattle/issues/43) |

## After the core

These parts are in the tree and work today. They get new work once the core allows it.

| Status | Goal | Done when | Issue |
|:-:|:--|:--|:--|
| <img src="docs/images/readme/progress.svg" width="16" height="16" align="absmiddle" alt="In progress" title="In progress"> | **Proofs for the web stack.** TLS, HTTP and `db` are tested; some parts are proved. | More of `crypto`, `tls` and `http` have theorems. Today nine parts of `crypto` and the request-head reader of `http` do. | [#36](https://github.com/rattle-foundation/rattle/issues/36) |
| <img src="docs/images/readme/progress.svg" width="16" height="16" align="absmiddle" alt="In progress" title="In progress"> | **Front end, backend and cloud.** The libraries in [`stack/`](stack/README.md). | The parts that the [README](README.md#language-libraries-and-tools) lists as being built are finished and tested. | [#35](https://github.com/rattle-foundation/rattle/issues/35), [#37](https://github.com/rattle-foundation/rattle/issues/37), [#38](https://github.com/rattle-foundation/rattle/issues/38), [#39](https://github.com/rattle-foundation/rattle/issues/39), [#40](https://github.com/rattle-foundation/rattle/issues/40) |

## Later: a language others can depend on

- **Version 1.0 with a promise.** Code that builds with 1.0 builds with every later 1.x version. Larger changes come as editions, as in Rust.
- **Windows and ARM64 proved** as far as their systems allow ([#30](https://github.com/rattle-foundation/rattle/issues/30), [#31](https://github.com/rattle-foundation/rattle/issues/31)).
- **Evidence for audits.** A report of what a program proves, what it assumes and what was only tested, in a form that a safety or security review can use.

## What we don't plan

- Intel Macs, 32-bit x86 and 32-bit ARM.
- A weaker check to make something pass, on any platform.

## Take a step

Comment on an issue to say you take it, or open one for a goal that has none. [CONTRIBUTING.md](CONTRIBUTING.md) says how a change gets in. Big designs start as an [RFC](rfcs/README.md).
