# Rattle `--target aarch64-linux` (`arm64-linux`) Backend Report

## 1. Summary

Added a zero-dependency, static-PIE ELF64 `--target aarch64-linux` (alias `arm64-linux`) backend to `xymoxy/rattle` on branch `feat/aarch64-linux`. The backend compiles Rattle MIR — both unproved (`build`, `arm64-link`) and formally proved via `AnTT` (`verdict`) — directly into standalone 64-bit ARM64 Linux executables with zero external linker, zero libc, and zero `PT_INTERP`.

All five verification gates (**Gates A–E**) passed end-to-end on real `linux/arm64` Docker (`FROM scratch`) and under `qemu-aarch64 -cpu cortex-a53` (Raspberry Pi Zero 2 W ARMv8.0-A silicon compatibility), alongside 4/4 green `rattle-macos self-test` with zero regressions on `--target arm64-macos` and `--target x86_64-linux`.

---

## 2. Architecture

The Linux backend reuses 100% of `rattle/compiler/backend/arm64/src/{emit,ops,data,buf}.rt` and maintains `#![never_panics]` across the entire `arm64_macos` crate.

### 2.1 ARMv8.0-A Baseline Codegen (`arm64.rt`, `ops.rt`, `emit.rt`)
- Added `svc(imm16)`, `CLREX`, `ldaxr(w, rt, rn)`, and `stlxr(w, rs, rt, rn)` encoders to `arm64.rt`.
- Parameterised `FnCtx` / `compile_function` with `armv80_atomics: bool`:
  - `Arm64Os::Macos` keeps ARMv8.1 LSE (`swpal`, `ldaddal`, `casal`) unchanged.
  - `Arm64Os::Linux` emits ARMv8.0-A LL/SC (`ldaxr`/`stlxr` + `clrex`) loops across all 8/16/32/64-bit atomic operations (`swap`, strong `compare_exchange`, and `fetch_{add,sub,and,or,xor,nand,min,max}`).
- Because `emit.rt` uses `BASE_REG`-relative 32-bit `movz`/`movk` offsets (never `ADRP`) and baseline ARMv8.0-A AdvSIMD/FP instructions, every emitted Linux binary is 100% ARMv8.0-A compatible (Raspberry Pi Zero 2 W Cortex-A53, Pi 3/4/5, AWS Graviton, Android `arm64-v8a`).

### 2.2 Static-PIE ELF64 Emitter (`linux_elf.rt`)
Emits a 4-Phdr `ET_DYN` (`3`), `EM_AARCH64` (`183`) static-PIE ELF with `0x10000` (64 KiB) segment alignment so a single binary runs cleanly across 4 KiB, 16 KiB, and 64 KiB ARM64 Linux kernels:

| Program Header | Flags | Alignment | Contents |
|---|---|---|---|
| `PT_LOAD` 0 | `PF_R` | `0x10000` | `Elf64_Ehdr`, 4× `Elf64_Phdr`, `pointers` relocation table, `.rodata` |
| `PT_LOAD` 1 | `PF_R \| PF_X` | `0x10000` | `.text` (`RT_START`, runtime routines, syscall stubs, monomorphized code) |
| `PT_LOAD` 2 | `PF_R \| PF_W` | `0x10000` | `.data` (`p_filesz`, min 16 B) + `.bss` + main-thread `locals` (`p_memsz`) |
| `PT_GNU_STACK` | `PF_R \| PF_W` | `0x10` | Strictly non-executable stack |

Zero `PT_INTERP`, zero dynamic linker, strict W^X across every segment.

### 2.3 Direct `svc #0` Linux Runtime (`linux_runtime.rt`)
- **`_start` (`emit_start`):**
  - Computes PIE load bias via `BASE_REG = adr(0) - MARKER_START_OFF`.
  - Reads Linux ELF initial stack (`argc = [SP]`, `argv = SP + 8`, `envp = argv + (argc + 1) * 8`).
  - Applies 24-byte `R_RELATIVE` static pointer relocations across `[PointersStart..PointersEnd)`.
  - Copies `argv`/`envp` into anonymous `mmap(222)` memory and records the 6 bounds in `RT_BOUNDS`.
  - Queries `prlimit64(261, pid=0, RLIMIT_STACK=3)` to place `LIMIT_REG` safely below `ulimit -s` (clamped with a 512 KiB safety margin; 7.5 MiB default if unlimited).
  - Zeroes `TLS_REG`/`FP`, calls `main`, and terminates via `exit_group(94)`.
- **Page management:** `map_pages` → `mmap(222)` (`PROT_RW=3`, `MAP_PRIVATE|MAP_ANONYMOUS=0x22`, checking `cmn x0, #4095; b.hs`), `unmap_pages` → `munmap(215)`, `remap_pages` → zero-copy `mremap(216, MREMAP_MAYMOVE=1)`.
- **Synchronisation:** `wait` → `futex(98, FUTEX_WAIT_PRIVATE=128)` (infinite wait, zero timeout → `sched_yield(124)`, and relative `timespec` timeout); `wake` → `futex(98, FUTEX_WAKE_PRIVATE=129)` clamping `u32::MAX` (`wake_all`) to `INT_MAX` (`0x7FFF_FFFF`).
- **Threads (`emit_spawn`):**
  - Allocates stack (8 MiB default, 2 MiB minimum, rounded to 64 KiB) + 64 KiB bottom guard page protected with `mprotect(226, PROT_NONE=0)`.
  - Allocates isolated per-thread TLS via `mmap` when `MARKER_LOCALS_SIZE > 0`, computing `TLS_REG = tls_base - (BASE_REG + locals_start)`.
  - Spawns thread via raw `clone(220)` (`CLONE_VM|CLONE_FS|CLONE_FILES|CLONE_SIGHAND|CLONE_THREAD|CLONE_SYSVSEM = 0x0005_0F00`).
  - Child runs `*(entry_desc - 8)(arg)`, unmaps TLS if allocated, then performs register-only `munmap(215)` on its stack followed immediately by `svc #0` `exit(93)` with zero post-`munmap` memory accesses.

### 2.4 Compiler & CLI Wiring
- `arm64_macos::Arm64Os { Macos, Linux }` + `compile_program_for(os, ...)` in `rattle/compiler/backend/arm64/src/lib.rt` (preserving `compile_program` for `Arm64Os::Macos`; rejecting `--image` / foreign functions on `aarch64-linux` with a clear Phase 1 message).
- Added `Target::Arm64Linux` accepting `--target aarch64-linux` and `--target arm64-linux` across `arguments.rt`, `steps.rt` (`arm64-link`), `build.rt`, `build/whole.rt`, `proved.rt` (`verdict`), `hosted.rt`, `rattle-macos`, and `prove_macos.py`.

---

## 3. Verified Linux `aarch64` (`asm-generic`) ABI Mappings

Verified empirically against real `linux/arm64` kernel headers inside `--platform linux/arm64` Docker before emission:

- **`open` / `openat` flag remapping (x86-64 → aarch64, branchless bit swap):**
  - `O_DIRECTORY`: `0x10000` → `0x4000`
  - `O_NOFOLLOW`: `0x20000` → `0x8000`
  - `O_DIRECT`: `0x4000` → `0x10000`
  - `O_LARGEFILE`: `0x8000` → `0x20000`
  - All other flags (`O_ACCMODE`, `O_CREAT=0x40`, `O_EXCL=0x80`, `O_TRUNC=0x200`, `O_APPEND=0x400`, `O_NONBLOCK=0x800`, `O_CLOEXEC=0x80000`) are identical.
- **`struct stat` repacking (128-byte `aarch64` `asm-generic` → 144-byte `x86_64` expected by Rattle `std`)** on `fstat(80)`, `stat`, `lstat`, and `newfstatat(79)`:
  - `st_dev` (`0→0`), `st_ino` (`8→8`), `st_nlink` (`u32@20 → u64@16`), `st_mode` (`u32@16 → u32@24`), `st_uid` (`24→28`), `st_gid` (`28→32`), `st_rdev` (`32→40`), `st_size` (`48→48`), `st_blksize` (`u32@56 → u64@56`), `st_blocks` (`64→64`), `st_atim`/`st_mtim`/`st_ctim` (`72..120` identical).
- **Removed legacy x86-64 syscalls lowered to `asm-generic`:**
  - `open` → `openat(56)`, `stat`/`lstat` → `newfstatat(79)`, `mkdir` → `mkdirat(34)`, `rmdir`/`unlink` → `unlinkat(35)`, `rename`/`renameat` → `renameat2(276)`, `link` → `linkat(37)`, `symlink` → `symlinkat(36)`, `readlink` → `readlinkat(78)`, `access` → `faccessat(48)`, `chmod` → `fchmodat(53)`, `chown`/`lchown` → `fchownat(54)`, `dup2` → `fcntl(25, F_GETFD)` / `dup3(24)`, `pipe` → `pipe2(59)`, `poll` → `ppoll(73)`, `epoll_create` → `epoll_create1(20)`, `epoll_wait` → `epoll_pwait(22)`, `eventfd` → `eventfd2(19)`, `inotify_init` → `inotify_init1(26)`, `report` → `write(64, fd=2)`.
- **Full `std` coverage:** Direct `svc #0` dispatch for all `setsockopt_*` (`208`), `getsockopt_*` (`209`), `fcntl_*` (`25`), `ioctl_*` (`29`), `prctl_*` (`167`), `accept4`/`accept4_no_address` (`242`), `recvfrom`/`recvfrom_no_address` (`207`), `statx` (`291`), `sendmsg`/`recvmsg` (`211`/`212`), `socketpair` (`199`), `getdents64` (`61`), `getcwd` (`17`), `clock_gettime` (`113`), `getrandom` (`278`), `sched_getaffinity` (`123`), with 32-bit sign-extension on `dirfd` (`AT_FDCWD = -100`).

---

## 4. Verification Results (All Gates Passed)

### Regression Check (`rattle-macos self-test`)
- **4/4 PASS:** ad-hoc signed `build/rattle` (`95,437,264 B`), native `arm64-macos` `hello` (`exit=0`) & `operations` (`exit=7`), cross-compiled `x86_64-linux` ELF (`63,344 B`), native `AnTT` proving of `proved_demo` (`exit=42`), and Stage 0 `RattleMacOS` AnTT verification (`493` declarations admitted, `0` rejected).

### Gate A — ELF64 & W^X Hygiene + `FROM scratch` Execution
- `readelf -h -l` confirmed `ELF64`, `ET_DYN`, `EM_AARCH64`, `0x10000` alignment on all 3 `PT_LOAD` segments (`R`, `R E`, `RW`), `PT_GNU_STACK` `RW`, zero `PT_INTERP`.
- `hello` (`--target aarch64-linux`) printed `hello` (`exit=0`) inside a **`FROM scratch`** `linux/arm64` Docker container (`--memory=512m --cpus=1`).
- `operations` (`--target arm64-linux` alias) returned `exit=7` natively and under `qemu-aarch64 -cpu cortex-a53`.
- `--image` on `--target aarch64-linux` cleanly rejected (`exit=1`) with the Phase 1 diagnostic.

### Gate B — Full Stdlib, Syscalls, Threading, TLS & Loopback TCP
All 7 binaries cross-compiled cleanly and passed inside `linux/arm64` Docker:
1. `hello` — `hello`, `exit=0`.
2. `operations` — `exit=7`.
3. `smoke` — `Hello from native Rattle ARM64 on macOS!`, `exit=55` (`fib(10)`).
4. `features` (linked via `arm64-link --target aarch64-linux`) — `ALL 7 SUITES PASSED OK!` (`u128`, floats/NaN, `clz`/`ctz`/`popcnt`, atomics, `map`/`remap`/`unmap`, `spawn`+`futex`, fs).
5. `fs_test` — `ALL DARWIN FS/STAT/GETDENTS64/RENAME SYSCALLS PASSED!` (testing `fs::write`/`read_to_string`, `metadata`/`statx`/`fstat`, `pread64`, `rename`, x86 `O_DIRECTORY=0x10000` remapping, `getdents64`, `unlinkat`).
6. `cat` — stdin→stdout pipe copy verified (`rattle-aarch64-cat-ok`).
7. `linux_arm64_suite` (`rattle/bootstrap/macos/tests/linux_arm64_suite/src/main.rt`) — all 5 subsystems passed:
   - `argv` / `envp` / `getcwd`
   - 8/16/32/64-bit ARMv8.0-A LL/SC atomics (`fetch_add/sub/or/and/xor`, `swap`, `compare_exchange` hit & miss)
   - 8 concurrent `clone` threads hammering contended atomics, `Mutex`, `RwLock`, `Barrier`, `Condvar`, timed `futex` (`park_timeout`), and per-thread `#[thread_local]` isolation
   - `stat`/`lstat`/`fstat` 128→144 byte layout verification, `O_DIRECTORY` `-ENOTDIR` check, `read_dir`, `mkdir`/`rmdir`/`rename`/`symlink`/`readlink`/`chmod`/`access`/`pipe`/`dup2`/`poll`/`getrandom`/`available_parallelism`
   - Loopback TCP socket (`TcpListener::bind("127.0.0.1:0")` + client thread `TcpStream::connect` + ping/pong round-trip)

### Gate C — Raspberry Pi Zero 2 W ARMv8.0-A Silicon Gate (`qemu-aarch64 -cpu cortex-a53`)
- `hello`, `operations`, `features`, `fs_test`, `linux_arm64_suite` (all 8 threads + contended 8/16/32/64-bit atomics + TLS + TCP), `proved_demo`, and `sentinel_safety_core` ALL ran under `qemu-aarch64 -cpu cortex-a53` with **zero `SIGILL` faults**.
- Disassembly verification (`objdump -D -b binary -m aarch64`):
  - `linux_suite_arm64`: **`0` LSE opcodes**, **`144` ARMv8.0-A `ldaxr`/`stlxr` opcodes**.
  - `demo_linux` (21-crate ray tracer): **`0` LSE opcodes**, **`88` ARMv8.0-A `ldaxr`/`stlxr` opcodes**.

### Gate D — Formal `AnTT` `verdict` Gate
- `proved_demo` proved in `2.1s`, emitted `131,088`-byte static-PIE ELF via `rattle verdict --target aarch64-linux` in `1.6s`.
- Verified `exit=42` inside `FROM scratch` `linux/arm64` Docker (`--memory=512m --cpus=1`) and under `qemu-aarch64 -cpu cortex-a53`.
- Negative check: mutating postcondition to `ensures { result ≡ 43 }` was rejected by `AnTT` (`exit=1`) with an explicit counterexample (`known.add_checked.result = 42`) and zero binary emitted.

### Gate E — Multi-Threaded SIMD Stress + Proved Sentinel Safety Kernel PoC
1. **21-Crate Multi-Threaded SIMD Ray Tracer (`examples/ray_tracer/demo`):**
   - Cross-compiled to `demo_linux` (`1,772,416 B`, 1.69 MiB) vs native `demo_macos` (`1,807,152 B`).
   - Rendered `fast town 240 135` (`97,215 B` PPM) inside `linux/arm64` Docker (saturating `734%` CPU across raw `clone` worker threads).
   - **Byte-for-byte identical SHA-256** against native Apple Silicon `arm64-macos`:
     `852593d530476cfd545bfa99a9f5833e35c5ffedb254611fff86ed4803129fdc`
2. **Proved Sentinel Safety Core (`rattle/examples/sentinel_safety_core/`):**
   - Pure-Rattle `#![total]` kernel proving 23/23 formal `AnTT` obligations (zero axioms, zero holes): linear single-use `Witness`, `Lease` mutual exclusion & owner-only release, and `ActionBound` numeric clamping with fail-closed `0` actuation for unauthorized callers.
   - Emitted via `rattle verdict` to both signed `arm64-macos` (`99,888 B`, `1,490,944 B` max RSS) and static-PIE `aarch64-linux` (`131,088 B`, **`396 KiB` max RSS**).
   - Verified `exit=0` inside `FROM scratch` `linux/arm64` Docker (`--memory=512m --cpus=1`) and under `qemu-aarch64 -cpu cortex-a53`.

---

## 5. Binary Sizes & Linux Memory Footprint

| Binary (`aarch64-linux` static-PIE ELF64) | File Size | Linux Max RSS | `FROM scratch` | `cortex-a53` QEMU |
|---|---:|---:|:---:|:---:|
| `sentinel_safety_core` (AnTT-proved, `#![total]`) | `131,088 B` (128 KiB) | `396 KiB` | PASS (`exit=0`) | PASS (`exit=0`) |
| `proved_demo` (AnTT-proved, `#![total]`) | `131,088 B` (128 KiB) | — | PASS (`exit=42`) | PASS (`exit=42`) |
| `operations` / `smoke` / `features` / `cat` | `131,088 B` (128 KiB) | — | PASS | PASS |
| `fs_test` (full `std`) | `329,072 B` (321 KiB) | — | PASS | PASS |
| `hello` (full `std`) | `329,976 B` (322 KiB) | `424 KiB` | PASS (`exit=0`) | PASS (`exit=0`) |
| `linux_arm64_suite` (8 threads, TLS, TCP, fs) | `854,792 B` (835 KiB) | `4,628 KiB` | — | PASS (`exit=0`) |
| `ray_tracer/demo` (21 crates, SIMD, MT) | `1,772,416 B` (1.69 MiB) | `700,024 KiB` | — | — (`0` LSE opcodes) |

---

## 6. Phase 2 Roadmap

1. **Dynamic ELF64 + Foreign Shims (`--image`):** Add `PT_INTERP` (`/lib/ld-linux-aarch64.so.1` or musl), `PT_DYNAMIC` + `.rela.plt` / `.got.plt`, and AAPCS64 Linux foreign adapters so `rattle` itself can link `libantt_facade.so` on Linux ARM64.
2. **Native ARM64 Linux Self-Hosting:** Build `libantt_facade.so` on `aarch64-linux` (Raspberry Pi 5, AWS Graviton, or ARM64 Docker) and run Stage 3 → Stage 4 byte-for-byte fixed-point self-hosting natively on Linux ARM64.
3. **Relocatable Object & Library Emission (`.o` / `.a` / `.so`):** Export `#[no_mangle] pub extern "C"` entrypoints (e.g. `sentinel_safety_core` static archive `libsentinel_core.a`) for direct linking into Rust (`sentinel-d`), Android NDK (`arm64-v8a`), and iOS (`arm64-apple-ios`) hosts.
4. **Optional ARMv8.1+ LSE Tuning Flag:** Expose `--cpu armv8.1-lse` (keeping ARMv8.0-A LL/SC as the safe default for Pi Zero 2 W / Cortex-A53) for higher throughput on Pi 5 / Graviton3+.
