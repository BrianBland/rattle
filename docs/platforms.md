# Platforms and proof levels

What a proof means on each platform, what CI promises there, and how the platform work fits together. The order of the work is in the [roadmap](../ROADMAP.md), and what runs today is in the [support tables](../README.md#platform-support). Issue numbers are those of [Open Rattle's tracker](https://github.com/openrattleorg/rattle/issues).

A proof about a Rattle function holds on every target that its crate allows. A proof that the machine code does what the function says is written against one processor and one operating system, so each new target needs its own.

## How far a proof reaches

Each target row says how far its proofs reach.

| Level | What is proved | Reachable for |
|---|---|---|
| **A3** | The output bytes, against a processor model and a kernel model | Linux x86-64 today; Linux ARM64 and RISC-V in principle |
| **A2** | The output bytes, against a processor or VM model; calls into the OS are stated assumptions | WebAssembly + WASI, macOS, Windows, Android |
| **A1** | The program, down to its MIR; the backend or host runtime is trusted | iOS libraries, Python wheels, PTX, SPIR-V, StableHLO |
| **A0** | Nothing about output for it; the toolchain (`antt`, `rattle`) runs there | Any host AnTT builds on |

The step from source to MIR is trusted at every level (see [THREAT_MODEL.md](../rattle/docs/THREAT_MODEL.md)).

## Tiers

Borrowed from Rust's target tiers: a tier is a promise about what CI checks.

| Tier | Promise | Today |
|---|---|---|
| 1 | Every PR runs the full gate on it; a red result blocks the merge | None. The Linux landing gate runs whole on a free runner, in its own workflow that starts after the tests passed. It cannot block a merge yet ([#1194](https://github.com/openrattleorg/rattle/issues/1194)) |
| 2 | Every PR that changes `antt/` builds it first; tests may lag | macOS arm64 (AnTT release build) and Linux ARM64 (AnTT build, not required) |
| 3 | Someone is working on it; CI may not build it | Everything else below |

## Targets

| Target | Aim | Where |
|---|---|---|
| Linux x86-64 | A3 today | |
| Linux ARM64 | A3. First, the target gets a name end to end with the same x86 bytes as before (stage S1), then a processor model that runs beside real `ubuntu-24.04-arm` runners (S2), then stages S3 to S7 | [#1](https://github.com/openrattleorg/rattle/issues/1), [#7](https://github.com/openrattleorg/rattle/issues/7), [#21](https://github.com/openrattleorg/rattle/issues/21) |
| WebAssembly and WASI | A2. It has a formal specification, no weak memory in a single thread, and it runs on free runners | [#20](https://github.com/openrattleorg/rattle/issues/20) |
| Linux RISC-V (RV64GC) | A3 | [#14](https://github.com/openrattleorg/rattle/issues/14) |
| macOS on Apple silicon; libraries for iOS and iPadOS | A2 on macOS, A1 for the libraries | [#15](https://github.com/openrattleorg/rattle/issues/15) |
| Windows x86-64 and ARM64 | A2 | [#16](https://github.com/openrattleorg/rattle/issues/16) |
| Android (`.so` with JNI) | A2 | [#19](https://github.com/openrattleorg/rattle/issues/19) |
| Python and PyTorch: proved Rattle code in wheels and custom operators | A1 | [#26](https://github.com/openrattleorg/rattle/issues/26) |
| Browser: JS and DOM calls, a UI library | A1: browser and system calls are trusted | [#56](https://github.com/openrattleorg/rattle/issues/56) |

macOS, Windows, iOS and Android have no stable system-call ABI, so their models describe library calls (`libSystem`, `ntdll`, `kernel32`). That is why they stop at A2.

## GPUs and AI chips

No free runner has a GPU, so none of this can be tested in CI yet beyond CPU Vulkan (lavapipe) and the StableHLO reference interpreter.

| Output | Reaches | Tracking |
|---|---|---|
| PTX | NVIDIA GPUs through NVIDIA's driver. CUDA-compatible, not a CUDA clone | [#22](https://github.com/openrattleorg/rattle/issues/22) |
| SPIR-V | Vulkan and OpenCL drivers: AMD, Intel, Arm, mobile. Apple Metal only through a translation layer | [#22](https://github.com/openrattleorg/rattle/issues/22) |
| AMD HIP / ROCm | AMD GPUs | [#22](https://github.com/openrattleorg/rattle/issues/22) |
| StableHLO | Google TPU and AWS Trainium and Inferentia, through their compilers. The chips' own instruction sets are not public | [#24](https://github.com/openrattleorg/rattle/issues/24) |

All of these are A1 at best: the GPU or accelerator compiler is trusted.

## How the platform work fits together

1. **Processor models** (A64 [#7](https://github.com/openrattleorg/rattle/issues/7), RV64 [#14](https://github.com/openrattleorg/rattle/issues/14), wasm [#20](https://github.com/openrattleorg/rattle/issues/20)) live in their own folders and can start now. They don't wait for stage S1 of #1.
2. **OS models**: split Linux into a neutral core plus arch layers (#1 stage S3), then Darwin and Windows.
3. **Relaxed memory**: ARM, RISC-V and GPUs are weaker than x86. Threads stay off on those targets until #1 stage S6 lands.
4. **Packaging**: Mach-O, PE/COFF, Android `.so` with JNI, iOS static libraries, wasm modules.
