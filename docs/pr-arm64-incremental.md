# PR A (`feat/arm64-incremental`): Native ARM64 Incremental Compilation (`--target arm64-macos` & `--target aarch64-linux`)

## 1. Summary

Implemented native ARM64 incremental compilation for `rattle build --unproved --incremental` (and `--watch`) on both `--target arm64-macos` (Apple Silicon ad-hoc SHA-256 signed Mach-O) and `--target aarch64-linux` / `arm64-linux` (64 KiB-aligned `LSE=0` static-PIE and `--image` dynamic-PIE ELF64).

Previously, `rattle build --unproved --incremental --target arm64-macos|aarch64-linux` fell through to the x86-64 incremental pipeline (`build/incremental.rt` → `executable.rt` → `codegen::Program::link_shared`), ignoring `--target` and emitting a ~17 MB x86-64 ELF after ~73 s of cold x86-64 stdlib specialization.

With `feat/arm64-incremental`, 1-line edit-to-runnable-binary latency drops to **22.6 ms** (`aarch64-linux` `cli-router`), **54.0 ms** (`aarch64-linux` `notes-sqlite --image libsqlite3.so.0`), and **63.9 ms** (`arm64-macos` `cli-router`), beating the `< 300 ms` gate by **4.7×–13.3×** and the `< 150 ms` stretch goal by **2.3×–6.6×**. All three acceptance gates pass with zero regressions on `x86_64-linux`, `rattle-macos self-test` (4/4), and PR #6's `linux_arm64_dynamic` suite.

---

## 2. Architecture

All changes stay strictly within `arm64_macos` (`#![never_panics]`) and `cli/rattle` (`#![never_panics]` on incremental paths), leaving `driver`, `layout`, `mir`, and `x86_64-linux --incremental` untouched.

### 2.1 Skip x86-64 Codegen in Incremental CLI Driver (`cli/rattle/src/build/{kept,round,incremental,whole}.rt`)
- **`Kept::arm64: Option<Arm64Kept>`** (`kept.rt`): When `arguments.target` is `Target::Arm64Macos | Target::Arm64Linux`, `Kept` skips `Specialized` / x86 `Object` creation completely and stores per-crate MIR (`KeptBodies`, `unit: Option<Arc<Unit>>`, `last_unit: Option<Arc<Unit>>`, `foreign: Vec<Name>`).
- **Incremental MIR via `Session::bodies_again`** (`kept.rt`, `round.rt`):
  - `round::run_arm64` runs file change detection (`round::look`), topological interface waves (`Step::Interfaces`), and stale MIR updates (`Step::Arm64Mir`).
  - Unchanged crates (all 7 stdlib crates `core`, `os`, `global`, `access`, `alloc`, `heap`, `std`) short-circuit via `Kept::is_current` with **zero work** and keep identical `Arc<Unit>` pointers.
  - Prebuilt library crates (`Origin::Built` from `.rti`/`.rtc`/`.rtb`, e.g., `prepare_std.py`) load `.rtb` once on cold start and watch `["rti", "rtc", "rtb"]` timestamps.
  - Edited source crates re-lower only touched MIR batches via `Session::bodies_again` (`still_laid_out`), and failed rounds clear `arm64.unit` while retaining `last_unit` so reverting after an error reuses the `Arc<Unit>` in O(1).
- **Incremental ID Collision & Foreign Checking (`Arm64State`, `incremental.rt`)**:
  - Maintains `id_names` and `id_funcs` (with separate per-crate `crate_name_ids` / `crate_func_ids` ownership lists so edits to `main` cleanly replace `id_funcs[main_id]` while preserving `id_names[main_id]`), checking unchanged stdlib crates once on cold start and validating only edited leaf crates per round.
- **Error Hygiene & Apple Silicon AMFI Safety (`incremental.rt`)**:
  - Every ARM64 round calls `disk::remove_old(arguments.output)` before building so any syntax, type, borrow, layout, or link error leaves **no stale executable** at the output path.
  - Successful builds write to a fresh temp inode via `disk::write_executable_bytes` and atomically rename into place, preventing macOS Apple Silicon AMFI vnode-cache `SIGKILL`s on consecutive executions.

### 2.2 Stateful Incremental ARM64 Backend (`backend/arm64/src/incremental.rt`, `lib.rt`)
`Arm64Incremental` exploits two exact invariants of Rattle MIR and `arm64_macos`:
1. `emit::compile_function` is a pure function of `(type_impl_map, PackedFunction, canonical generic args, foreign_adapter_ids, is_linux, short_branches)`.
2. `layout::Types` reads only `Declaration::Type` and `Declaration::Impl` from `ItemMap`.

Key mechanisms:
- **Crate-level `Arc::ptr_eq` diffing (`sync_crates`)**: Unchanged crates (`core..std`) require zero re-indexing. Only edited crates update `funcs`, `statics`, `locals`, and crossings.
- **Structural invalidation & safe pure-addition fast path**:
  - Every crate snapshots `(ItemId, PackedDeclaration)` for all `Declaration::Type` and `Declaration::Impl` items.
  - If any existing `Type` or `Impl` is **modified or removed** (e.g., struct field added/modified/removed, enum/impl change), `rebuild_type_impl_map()` + `clear_structural_caches()` trigger a full clean recompile so layouts are always 100% equivalent to a fresh build.
  - Pure additions of new `Type`/`Impl` IDs (e.g., adding a helper function with a closure) insert incrementally into `type_impl_map` without invalidating cached functions.
  - Modifications to `Declaration::Static` (string literals / `.rodata`) or `Declaration::ThreadLocal` never touch `type_impl_map` and re-encode only the modified static/local.
- **Table-independent canonical types & dense O(1) caches**:
  - `CanonTypes` maps `layout::Concrete` ↔ stable `u32` `CanonTypeId` via `Types::view`/`arguments_of`, and reconstructs any `Concrete` on demand in a fresh `Types` table via `mir::TermBuf` + `Types::instantiate` with zero modifications to `layout`.
  - `CanonCallees` maps `(ItemId, Vec<CanonTypeId>)` → dense `u32` `ccid`; `func_cache`, `table_cache`, `syscall_cache`, BFS `Worklist` bit-vectors, and `OffsetTable` all use direct dense `Vec` indexing rather than hashing `ItemKey` across ~15,000 fixups.
  - Cached functions store pre-encoded little-endian ARM64 machine-code bytes (`Vec<u8>`) + `CanonFixup` lists (`16 B` `Copy` targets). Stage 7 copies each function with a single `extend_from_slice` and patches `b`/`bl` and `movz`/`movk` fixups directly in place.
  - Full `--image <lib>` support on both `arm64-macos` (chained fixups ordinal 2) and `aarch64-linux` (dynamic-PIE ELF64 with `DT_NEEDED`, `DT_RUNPATH`, hosted `glibc` `_start`/`pthread_create`, and `adapter_cache` keyed by `(adapter_id, got_slot)`).

### 2.3 Zero-Call Unrolled SHA-256 & Chunked Zero Padding (`sha256.rt`, `macho.rt`, `linux_elf.rt`)
- Profiling revealed that `sha256::compress` previously invoked ~2,000 non-inlined helper calls (`rotr`, `get_u32`, `set_u32`, `set_u8`, `.get().unwrap_or()`) per 64-byte block, adding ~1,355 ms to macOS Mach-O UUID + `LC_CODE_SIGNATURE` signing on a 395 KB binary and ~550 s when linking the 56 MB `rattle` compiler itself.
- Rewrote `sha256::compress` using `split_first_chunk::<64>()`, array destructuring (`let &[b0..b63] = block`), 16 rolling `u32` locals (`w0..w15`), and macro-unrolled 64-round inline bit-rotations with zero function calls and zero bounds checks (`#![never_panics]` clean, bit-for-bit identical digests).
- Replaced byte-by-byte zero-padding loops in `macho.rt` and `linux_elf.rt` with 4 KiB `ZERO_PAGE` slice copies.
- Side-effect speedup: linking the 56.5 MB self-hosted `rattle` macOS compiler dropped from **654.8 s → 102.2 s** (6.4× faster), and linking `build/linux-rattle/rattle` dropped from **392.0 s → 73.2 s** (5.4× faster).

---

## 3. Acceptance Gate Results

### Gate 1 — Latency Gate (`< 300 ms`, stretch `< 150 ms`)

Measured over 5 consecutive 1-line edits per session (`--threads 8`, prebuilt stdlib `.rti`/`.rtc`/`.rtb`; every emitted binary verified with `codesign -v -v` on macOS or live execution + `LSE=0` check inside `omarchy-mobile-build:latest` on Linux):

| Target & Workload | LOC | Cold Build (Wall / CPU) | 1-Line Edit Wall (Median / Min–Max) | 1-Line Edit CPU (Median) | Binary Size & Hygiene |
|---|---|---|---|---|---|
| **`arm64-macos`** `cli-router` (`build/rattle`) | 733 | 799.5 ms / 1,070 ms | **63.9 ms** (59.0–66.7 ms) | **60 ms** | 395,376 B, `codesign -v -v` PASS |
| **`aarch64-linux`** `cli-router` (`build/linux-rattle/rattle`) | 733 | 764.3 ms / 1,270 ms | **22.6 ms** (22.3–25.7 ms) | **20.0 ms** | 395,824 B, Static-PIE, **`LSE=0`**, `LLSC=76` |
| **`aarch64-linux`** `notes-sqlite` (`--image libsqlite3.so.0`) | 509 | 672.7 ms / 1,040 ms | **54.0 ms** (50.1–56.3 ms) | **50.0 ms** | 268,640 B, Dynamic-PIE (SQLite 3.54.1), **`LSE=0`**, `LLSC=70` |

*Note:* With source stdlib on container-local filesystem (`aarch64-linux` `cli-router`), cold start is 21.4 s and 1-line edit latency is **26.6–29.3 ms** wall (20–40 ms CPU), confirming stdlib source crates incur negligible incremental overhead once loaded.

### Gate 2 — 5-Edit Correctness & Fresh-Build Equivalence (`rattle/bootstrap/macos/tests/arm64_incremental/run_tests.py`)

Every valid round's binary is executed and verified 100% identical (exit code + stdout) against a fresh non-incremental full build of the same source, alongside `codesign -v -v` (macOS) and `LSE=0, LLSC>0` (Linux):

| Round | Edit Description | `arm64-macos` (`build/rattle`) | `aarch64-linux` (`omarchy-mobile-build:latest`) |
|---|---|---|---|
| R0 | Cold initial build | **PASS** (536.0 ms, `codesign=OK`, `rc=10`) | **PASS** (392.1 ms, `LSE=0 LLSC=70`, `rc=10`) |
| R1 | Function body edit (arithmetic + exit code) | **PASS** (60.0 ms, `codesign=OK`, `rc=11`) | **PASS** (10.6 ms, `LSE=0 LLSC=70`, `rc=11`) |
| R2 | New concrete + generic helper functions added & called | **PASS** (44.8 ms, `codesign=OK`, `rc=12`) | **PASS** (9.3 ms, `LSE=0 LLSC=70`, `rc=12`) |
| R3 | String literal edit (`.rodata` change) | **PASS** (31.2 ms, `codesign=OK`, `rc=13`) | **PASS** (10.9 ms, `LSE=0 LLSC=70`, `rc=13`) |
| R4 | Struct field added & modified (layout invalidation) | **PASS** (215.9 ms, `codesign=OK`, `rc=14`) | **PASS** (130.8 ms, `LSE=0 LLSC=70`, `rc=14`) |
| R5 | Revert back to original | **PASS** (253.9 ms, `codesign=OK`, `rc=10`) | **PASS** (101.9 ms, `LSE=0 LLSC=70`, `rc=10`) |
| R6 | Syntax error (expects `failed`, stderr error, no output file) | **PASS** (11.7 ms, `output absent`) | **PASS** (11.4 ms, `output absent`) |
| R7 | Type error (expects `failed`, stderr error, no output file) | **PASS** (10.3 ms, `output absent`) | **PASS** (11.4 ms, `output absent`) |
| R8 | Recovery edit (valid build after consecutive errors) | **PASS** (39.6 ms, `codesign=OK`, `rc=18`) | **PASS** (13.0 ms, `LSE=0 LLSC=70`, `rc=18`) |
| SQL-R0/R1 | Dynamic `--image libsqlite3.so.0` cold + live string edit | N/A | **PASS** (386.2 ms cold / **15.1 ms** edit, `LSE=0 LLSC=20`) |

### Gate 3 — Diagnostics, Fallback & Non-Regression
- **`x86_64-linux` `--incremental` non-regression**: **PASS** — continues emitting valid `EM_X86_64` ELF64 across cold + edited rounds.
- **`./rattle/bootstrap/macos/rattle-macos self-test`**: **4/4 PASS**
  1. `build/rattle` ad-hoc signature valid (`codesign -v -v`)
  2. Native `hello` (`exit=0`), native `operations` (`exit=7`), cross-compiled `x86_64-linux` ELF (`63,344 B`)
  3. Native AnTT formal proving (`proved_demo` theorem + verdict → signed Mach-O, `exit=42`)
  4. Stage 0 `RattleMacOS` AnTT proofs (`19` modules, `493` declarations admitted, `0` rejected)
- **PR #6 `rattle/bootstrap/macos/tests/linux_arm64_dynamic/run_docker_test.sh`** (in `omarchy-mobile-build:latest`): **PASS**
  - Static-PIE `hello`, dynamic-PIE `libdyn_test.so` + `libc.so.6` + `libm.so.6` + `libpthread.so.0`, 8-thread `pthread_create` + TLS, full AAPCS64 FFI ABI
  - Baseline `.text`: `LSE=0 LLSC=100`; `-O3 --whole-program --no-fallback` `.text`: `LSE=0 LLSC=392`
- **Rebuilt native Linux compiler `build/linux-rattle/rattle`**: `56,404,672 B`, `.text`: **`LSE=0 LLSC=802`**

---

## 4. Reproducible Commands

```bash
# 1. Run full automated correctness, error-recovery, and non-regression suite (macOS + x86_64 + Arch ARM64 Docker)
python3 rattle/bootstrap/macos/tests/arm64_incremental/run_tests.py --target all -j 8

# 2. Run macOS self-test (4/4)
./rattle/bootstrap/macos/rattle-macos self-test

# 3. Run PR #6 aarch64-linux dynamic linking regression suite
DOCKER_IMAGE=omarchy-mobile-build:latest bash rattle/bootstrap/macos/tests/linux_arm64_dynamic/run_docker_test.sh
```
