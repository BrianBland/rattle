# Roadmap

Rattle should be a language for real work: as easy to start as Rust, with a proof for what matters. This project has its own focus: first the core (the compiler, the language, the proofs and the library), then the tools, then the platforms, and then everything else. This page says what we do now, what comes next, and how you can tell that a step is done. It is a plan, not a promise, and it has no dates, because none was announced. Work happens when someone does it, and you can take any step. What works today, feature by feature, is in the [functionality checklist](docs/project/FUNCTIONALITY-CHECKLIST.yaml); the same plan, with more detail, is in [ROADMAP.yaml](docs/project/ROADMAP.yaml). Issue numbers are those of [Open Rattle's tracker](https://github.com/openrattleorg/rattle/issues).

<sub><img src="docs/images/readme/progress.svg" width="16" height="16" align="absmiddle" alt="In progress" title="In progress"> Started&emsp;<img src="docs/images/readme/planned.svg" width="16" height="16" align="absmiddle" alt="Planned" title="Planned"> Free to take: comment on the issue, or open one</sub>

## Done

- The compiler bootstraps on Linux x86-64, and its last two builds are byte for byte equal: one run on one machine, 2 h 28 min ([the record](rattle/docs/bootstrap-linux.md)). A second machine is untested.
- A first program, built, run and timed against Rust ([the note](rattle/docs/hello-world-timing.md)).
- A preview of the compiler for Windows: its programs run, and nothing about them is proved ([Rattle on Windows](rattle/docs/windows.md)).
- `cargo rattle`, the command half of a package manager ([stack/cargo-rattle](stack/cargo-rattle/README.md)).
- A web stack in [`stack/`](stack/README.md): tested, with proofs only for nine parts of `crypto` and the request-head reader of `http`.

## Now: the core

The compiler, the language, the proofs and the library come first. Everything else waits for them.

| Status | Goal | Done when | Issue |
|:-:|:--|:--|:--|
| <img src="docs/images/readme/progress.svg" width="16" height="16" align="absmiddle" alt="In progress" title="In progress"> | **Known compiler bugs** | Each [known hole](rattle/docs/THREAT_MODEL.md#known-holes) and [known front-end bug](rattle/docs/THREAT_MODEL.md#known-bugs-in-the-front-end) is fixed, or refused with a clear error, and its entry leaves the threat model |  |
| <img src="docs/images/readme/progress.svg" width="16" height="16" align="absmiddle" alt="In progress" title="In progress"> | **Proofs on every change** | A workflow runs the compiler's proof tests (`//compiler:proved`, `//compiler:verdicts`) on every change; no workflow runs Bazel yet, and the Linux landing gate is a required check | [#1103](https://github.com/openrattleorg/rattle/issues/1103), [#640](https://github.com/openrattleorg/rattle/issues/640), [#1194](https://github.com/openrattleorg/rattle/issues/1194) |
| <img src="docs/images/readme/planned.svg" width="16" height="16" align="absmiddle" alt="Planned" title="Planned"> | **Proved from the source text** | For a core of the language, the step from source to MIR is checked too, not trusted. A design only: [the RFC](rfcs/0000-source-validation.md) |  |
| <img src="docs/images/readme/planned.svg" width="16" height="16" align="absmiddle" alt="Planned" title="Planned"> | **A second proof checker** | A second, independent checker reads what the first accepts, so that one bug in a checker cannot pass a false proof. Not started |  |
| <img src="docs/images/readme/progress.svg" width="16" height="16" align="absmiddle" alt="In progress" title="In progress"> | **Prove without Bazel** | `cargo rattle prove` proves a small program with a compiler you have installed, with no repository and no Bazel, and refuses a wrong contract. It is being built, on Linux. Not yet: Windows (nothing models it), and a check of who made the proof kit |  |
| <img src="docs/images/readme/progress.svg" width="16" height="16" align="absmiddle" alt="In progress" title="In progress"> | **Optimized code on Windows** | Windows builds are optimized as Linux ones are. Today the Windows compiler is a preview, and its programs are unproved ([Rattle on Windows](rattle/docs/windows.md)) | [#16](https://github.com/openrattleorg/rattle/issues/16), [#294](https://github.com/openrattleorg/rattle/issues/294) |

## Next: more of the language, then the tools

| Status | Goal | Done when | Issue |
|:-:|:--|:--|:--|
| <img src="docs/images/readme/progress.svg" width="16" height="16" align="absmiddle" alt="In progress" title="In progress"> | **A proved standard library** | Every public function has a contract | [#235](https://github.com/openrattleorg/rattle/issues/235) |
| <img src="docs/images/readme/progress.svg" width="16" height="16" align="absmiddle" alt="In progress" title="In progress"> | **Missing Rust features** | Procedural macros, `asm!`, unions, async closures and the rest of the list | [#1150](https://github.com/openrattleorg/rattle/issues/1150) |
| <img src="docs/images/readme/planned.svg" width="16" height="16" align="absmiddle" alt="Planned" title="Planned"> | **A language reference** | It says what each construct means, and a public test suite holds any compiler to it |  |
| <img src="docs/images/readme/planned.svg" width="16" height="16" align="absmiddle" alt="Planned" title="Planned"> | **What is proved, at a glance** | Every build can print one list: proved, only tested, assumed |  |
| <img src="docs/images/readme/planned.svg" width="16" height="16" align="absmiddle" alt="Planned" title="Planned"> | **Readable proof errors** | A refused proof shows values that break it, in the terms of your code |  |
| <img src="docs/images/readme/progress.svg" width="16" height="16" align="absmiddle" alt="In progress" title="In progress"> | **Editor support** | Errors, go to definition and open proof goals while you type | [#1163](https://github.com/openrattleorg/rattle/issues/1163) |
| <img src="docs/images/readme/progress.svg" width="16" height="16" align="absmiddle" alt="In progress" title="In progress"> | **Debugger** | Line tables and variables in `gdb` and in Windows debuggers | [#234](https://github.com/openrattleorg/rattle/issues/234) |
| <img src="docs/images/readme/progress.svg" width="16" height="16" align="absmiddle" alt="In progress" title="In progress"> | **Packages** | You publish and add a package by name. `cargo rattle` has the commands; the index and its website are not online | [#405](https://github.com/openrattleorg/rattle/issues/405) |
| <img src="docs/images/readme/progress.svg" width="16" height="16" align="absmiddle" alt="In progress" title="In progress"> | **One command to start** | `cargo rattle new`, `build` and `run` exist, and every build is unproved. Done when they work with a download | [#1154](https://github.com/openrattleorg/rattle/issues/1154) |

## Platforms

A proof about your program holds on every platform that its crate allows. A proof about the machine code needs a model of that processor and system. [Platforms and proof levels](docs/platforms.md) has the details.

| Platform | Today | Next step | Where |
|---|---|---|---|
| Linux x86-64 | Proved down to the machine code | Keep it so | |
| Windows x86-64 | A preview of the compiler, cross-built from Linux. Its programs run, unproved | A model of Windows, the missing system calls, optimized builds | [#16](https://github.com/openrattleorg/rattle/issues/16) |
| macOS on Apple silicon | AnTT runs; the compiler does not | The compiler runs natively | [#15](https://github.com/openrattleorg/rattle/issues/15), [#998](https://github.com/openrattleorg/rattle/issues/998) |
| Linux ARM64 | AnTT builds | A processor model (a small part exists in `arm64-model/`), then a backend | [#1](https://github.com/openrattleorg/rattle/issues/1), [#7](https://github.com/openrattleorg/rattle/issues/7) |
| WebAssembly | A design: [the RFC](rfcs/0000-wasm-target.md) | A processor model and a backend | [#20](https://github.com/openrattleorg/rattle/issues/20) |
| RISC-V, Android, iOS, bare metal | Planned | A model or a first program | [#14](https://github.com/openrattleorg/rattle/issues/14), [#19](https://github.com/openrattleorg/rattle/issues/19), [#15](https://github.com/openrattleorg/rattle/issues/15), [#1158](https://github.com/openrattleorg/rattle/issues/1158) |
| GPUs, AI chips and Python | Research | A proved kernel, a Python wheel | [#22](https://github.com/openrattleorg/rattle/issues/22), [#24](https://github.com/openrattleorg/rattle/issues/24), [#26](https://github.com/openrattleorg/rattle/issues/26) |

## After the core

These parts are in the tree and work today. They get new work once the core allows it.

| Status | Goal | Done when | Issue |
|:-:|:--|:--|:--|
| <img src="docs/images/readme/progress.svg" width="16" height="16" align="absmiddle" alt="In progress" title="In progress"> | **Proofs for the web stack** | TLS, HTTP and `db` are tested today. Nine parts of `crypto` and the request-head reader of `http` are proved | [#1037](https://github.com/openrattleorg/rattle/issues/1037) |
| <img src="docs/images/readme/progress.svg" width="16" height="16" align="absmiddle" alt="In progress" title="In progress"> | **Front end, backend and cloud** | The parts of [`stack/`](stack/README.md) that the [README](README.md#language-libraries-and-tools) lists as being built | [#261](https://github.com/openrattleorg/rattle/issues/261), [#271](https://github.com/openrattleorg/rattle/issues/271), [#70](https://github.com/openrattleorg/rattle/issues/70) |
| <img src="docs/images/readme/progress.svg" width="16" height="16" align="absmiddle" alt="In progress" title="In progress"> | **GPUs, AI chips and Python** | A proved kernel, a Python wheel | [#22](https://github.com/openrattleorg/rattle/issues/22), [#24](https://github.com/openrattleorg/rattle/issues/24), [#26](https://github.com/openrattleorg/rattle/issues/26) |

## Later: a language others can depend on

- **Downloads:** there are none before 1.0, unless the project decides otherwise ([#1052](https://github.com/openrattleorg/rattle/issues/1052)).
- **Version 1.0 with a promise:** code that builds with 1.0 builds with every later 1.x version. Larger changes come as editions, as in Rust.
- **Windows and ARM64 proved** as far as their systems allow.
- **Evidence for audits:** a report of what a program proves, what it assumes and what was only tested, in a form that a safety or security review can use.

## What we don't plan

- Intel Macs, 32-bit x86 and 32-bit ARM.
- A weaker check to make something pass, on any platform.

## Take a step

Comment on an issue to say you take it, or open one for a goal that has none. [CONTRIBUTING.md](CONTRIBUTING.md) says how a change gets in. Big designs start as an [RFC](rfcs/README.md).
