# Rattle on macOS (Apple Silicon `arm64`)

Complete, 100% native, **self-hosted Apple Silicon (`aarch64-apple-darwin`)** community port of Anthropic's **Rattle** compiler, formal **AnTT** prover, Aeneas-verified `proved` kernel, and direct ARM64 + Mach-O 64-bit codegen backend (zero C compiler, zero system `ld`, and zero external `codesign` subprocesses required for emitted binaries).

> [!NOTE]
> This is an unofficial Apple Silicon macOS port of [`anthropics/rattle`](https://github.com/anthropics/rattle) under the [Apache License 2.0](../../../LICENSE). Upstream `--target x86_64-linux` ELF cross-compilation remains intact.

## Self-Hosted Fixed-Point Verification

| Stage | Builder → Output | Size | SHA-256 | Result |
|---|---|---|---|---|
| **Stage 0** | `RattleReference` + `RattleMacOS` (AnTT) → `build/stage1/bootstrap` (76 crates) | ~125 MB | — | 0 stubs, native `arm64` Mach-O |
| **Stage 2** | Stage 1 → `build/stage2/rattle` (210 crates + `libantt_facade.dylib`) | 95.3 MB | — | Native `arm64` Mach-O |
| **Stage 3** | `rattle` → `build/stage3/rattle` (210 crates, ~2.6 min) | 95,289,520 B | `8c05ba448bcb902540eef55b4d24e0a14a281478deb3c3f6c40e1cc0cb0ebebb` | `codesign -v -v` valid, `LC_UUID` embedded |
| **Stage 4** | `stage3/rattle` → `build/stage4/rattle` (210 crates, ~2.6 min) | 95,289,520 B | `8c05ba448bcb902540eef55b4d24e0a14a281478deb3c3f6c40e1cc0cb0ebebb` | **Byte-for-byte identical fixed point (`cmp` = 0)** |
| **Installed** | `build/rattle` + `build/libantt_facade.dylib` | 95.3 MB + 58.5 MB | `8c05ba448bcb902540eef55b4d24e0a14a281478deb3c3f6c40e1cc0cb0ebebb` | Links only `/usr/lib/libSystem.B.dylib` & `@loader_path/libantt_facade.dylib` |

## What Works Natively on Apple Silicon macOS

| Component | Status | Details |
|---|---|---|
| **Self-Hosted Compiler (`build/rattle`)** | Native `arm64` | Full 210-crate Rattle CLI (`build`, `interface`, `codegen-interface`, `mir`, `shims`, `interpret`, `logic`, `contracts`, `theorem`, `typing`, `verdict`, `arm64-link`). Defaults to `--target arm64-macos` while preserving upstream `--target x86_64-linux` ELF cross-compilation. |
| **Pure-Rattle ARM64 Mach-O Backend ([`compiler/backend/arm64/`](../../compiler/backend/arm64/))** | Native `arm64` | 10 `#![never_panics]` modules (`arm64.rt`, `buf.rt`, `data.rt`, `darwin.rt`, `emit.rt`, `lib.rt`, `macho.rt`, `ops.rt`, `runtime.rt`, `sha256.rt`): direct AArch64 ISA encoding, 8–128-bit & wide/carrying/saturating/atomic/SIMD/float ops, 78 `libSystem.B.dylib` imports, Darwin AAPCS64 FFI adapters, deterministic 16 KiB Mach-O + `LC_DYLD_CHAINED_FIXUPS` + `LC_UUID` + embedded SHA-256 ad-hoc `LC_CODE_SIGNATURE` (`CS_ADHOC \| CS_LINKER_SIGNED`). |
| **Embedded AnTT Formal Prover (`build/libantt_facade.dylib`)** | Native `arm64` | Native `aarch64-apple-darwin` dynamic library exporting all 141 `_rattle_shim_*` symbols (`@loader_path/libantt_facade.dylib`). Checks all 42 formal AnTT logic libraries in ~5s, proves contracts/theorems in <1s, rejects false contracts with counterexamples, and emits formally verified signed Mach-O or ELF binaries via `verdict`. |
| **Standalone AnTT & Aeneas `proved` Kernel (`antt/`)** | Native `arm64` | Patched [`artifact.rs`](../../../antt/crates/antt-elab/src/artifact.rs) (`LC_UUID` via `current_exe()`), [`raw.rs`](../../../antt/kernels/proved/store/src/raw.rs) (`MAP_PRIVATE \| MAP_ANON`, `MADV_FREE`), and [`lib.rs`](../../../antt/crates/antt-core/src/lib.rs). |
| **Stage 0 Formal Backend (`RattleMacOS`, [`src/`](src/))** | Verified | 19 pure-AnTT modules + 20 machine-checked formal theorems ([`src/Proofs.antt`](src/Proofs.antt)), independently verified by `antt-core --kernel proved` (`axioms: none`). |
| **Lean 4.33.1 `x86-model`** | Native `arm64` | `@x86`, `@x86-user`, and `@x86-demo` (994 jobs) build natively with `lake build`. |

## Quick Usage

> If you downloaded a prebuilt release tarball, unpack `rattle` and `libantt_facade.dylib` into `build/` (and `chmod +x build/rattle`). Otherwise, follow **Building From Scratch** below.

```sh
# Run full self-test (signature, native arm64 & x86_64-linux builds, formal AnTT theorem+verdict, Stage 0 proofs)
./rattle/bootstrap/macos/rattle-macos self-test

# Compile a Rattle program directly to a signed native arm64 Mach-O binary (zero C compiler/ld/codesign)
./rattle/bootstrap/macos/rattle-macos build rattle/tests/programs/hello/src/main.rt -o build/hello --profile std
./build/hello

# Cross-compile from macOS to x86_64-linux static-PIE ELF
./rattle/bootstrap/macos/rattle-macos build rattle/tests/programs/operations/src/main.rt -o build/ops.elf --profile core --target x86_64-linux

# Formally prove a Rattle program with AnTT (`logic` -> `theorem` -> `verdict`) and emit a verified arm64 Mach-O
./rattle/bootstrap/macos/rattle-macos prove rattle/bootstrap/macos/tests/proved_demo/proved_demo.rt \
  -o build/proved_demo \
  --proof Lib.antt=rattle/bootstrap/macos/tests/proved_demo/proofs.antt
./build/proved_demo; echo "exit=$?"   # exit=42 (formally proved!)

# Run the MIR interpreter natively (takes compiled `.mir` units)
./build/rattle interpret --crate-name operations --output build/ops.out \
  build/stage4/core.mir build/verify/operations.mir

# Rebuild Stage 3 -> Stage 4 and re-verify byte-for-byte fixed-point self-hosting (~4.5 min)
./rattle/bootstrap/macos/rattle-macos self-host -j 8
```

## Building From Scratch on Apple Silicon macOS

### Prerequisites
- Apple Silicon Mac (`arm64` macOS)
- Xcode Command Line Tools (`xcode-select --install`, for `install_name_tool` / `codesign` when building `libantt_facade.dylib`)
- Rust toolchain matching [`antt/rust-toolchain.toml`](../../../antt/rust-toolchain.toml) (`rustup` automatically selects `nightly-2026-08-15` inside `antt/`)
- Python 3.10+

### Full Bootstrap (Stage 0 → Stage 1 → Stage 2 → Stage 3 == Stage 4)

```sh
# 1. Build native macOS AnTT (`antt` and Aeneas-verified `antt-core`)
cargo build --release --manifest-path antt/Cargo.toml

# 2. Generate AnTT mounts and computed Rattle compiler sources
python3 rattle/bootstrap/macos/generate_mounts.py
python3 rattle/bootstrap/macos/generate_sources.py

# 3. Bootstrap Stage 1 native arm64 bootstrap compiler via Stage 0 AnTT (RattleMacOS)
python3 rattle/bootstrap/macos/build_rattle.py write-manifest compiler/cli/bootstrap build/stage1/bootstrap.crates
python3 rattle/bootstrap/macos/compile.py -j 8 --work build/stage1/bootstrap.work \
  build/stage1/bootstrap.crates build/stage1/bootstrap

# 4. Self-host Stage 2 -> Stage 3 -> Stage 4 and install verified `build/rattle` + `build/libantt_facade.dylib`
python3 rattle/bootstrap/macos/build_rattle.py self-host build/stage1/bootstrap -j 8

# 5. Verify everything end-to-end
./rattle/bootstrap/macos/rattle-macos self-test
```

## Architecture Highlights

* **Dedicated Registers**: `X0`–`X7` working/args, `X8` indirect return pointer, `X15` internal offset scratch, `X16` call/jump target, `X26` TLS delta (`TLS_REG`), `X27` Mach-O image load base (`BASE_REG`), `X28` stack limit (`LIMIT_REG`), `X29` frame pointer (`FP`), `X30` link register (`LR`). `X26`–`X29` are AAPCS64 callee-saved across `libSystem.B.dylib` and `libantt_facade.dylib` calls.
* **Mach-O 16 KiB Apple Silicon Layout ([`compiler/backend/arm64/src/macho.rt`](../../compiler/backend/arm64/src/macho.rt))**:
  * `__PAGEZERO` (`4 GiB`)
  * `__TEXT`: Mach-O header (`LC_UUID`, `LC_BUILD_VERSION`, `LC_MAIN` 32 MiB stack, `LC_LOAD_DYLIB`s, `LC_DYLD_CHAINED_FIXUPS`, `LC_CODE_SIGNATURE`) + `Pointers` + `Rodata` + `Text`
  * `__DATA`: 16 KiB `__got` (`DYLD_CHAINED_PTR_64_OFFSET`) + `Data` + zerofill `Bss` / `Tables` / `ThreadLocals`
  * `__LINKEDIT`: chained fixups + empty exports trie + strtab + pure-Rattle SHA-256 ad-hoc `LC_CODE_SIGNATURE`
* **Darwin Runtime & Syscalls ([`darwin.rt`](../../compiler/backend/arm64/src/darwin.rt), [`runtime.rt`](../../compiler/backend/arm64/src/runtime.rt))**: Maps Rattle's Linux syscall intrinsics (`read`, `write`, `openat`, `fstat`, `newfstatat`, `statx`, `getdents64`, `mmap`/`munmap`/`mremap`, `clock_gettime`, `futex` → `os_sync_wait_on_address`/`os_sync_wake_by_address_*`, `clone` → `pthread_create`, etc.) directly onto `libSystem.B.dylib` with full struct/flag/errno translation.
