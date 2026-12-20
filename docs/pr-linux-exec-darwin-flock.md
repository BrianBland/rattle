# PR: Linux `execve`/`fork`/`wait4` syscalls and Darwin `_flock` (+ `rename`/`unlink`/`O_NOFOLLOW`) adapters

**Branch:** `feat/linux-exec-and-darwin-flock` (based on `xymoxy/rattle:main` `0f74a5596`)

## Summary

Adds pure-Rattle Linux process-control syscalls (`execve`, `fork`, `wait4`) for both `x86_64-linux` and `aarch64-linux` static-PIE targets, and completes Apple Silicon `arm64-macos` Darwin advisory file locking (`_flock`) and supporting atomic state-file syscalls (`rename`, `unlink`, `O_NOFOLLOW`) so real zero-dependency utilities (`cli-router` and `thermal-charge`) compile and execute natively across Linux `aarch64` static-PIE and macOS `arm64-macos` with zero C code and zero FFI.

## Changes

### 1. Linux `execve`, `fork`, and `wait4` (`x86_64-linux` + `aarch64-linux` static-PIE)
- **`rattle/compiler/backend/runtime/src/calls.rt`** (`x86_64-linux`):
  - `("fork", 57, 0)` — `__NR_fork = 57`, 0 narrow args.
  - `("execve", 59, 0)` — `__NR_execve = 59`, 3 pointer args.
  - `("wait4", 61, 5)` — `__NR_wait4 = 61`, 32-bit narrow mask `0b0101` (`pid: i32` arg0 + `options: i32` arg2).
- **`rattle/compiler/backend/arm64/src/linux_runtime.rt`** (`aarch64-linux` `asm-generic`, verified against `/usr/include/asm-generic/unistd.h` and `/usr/include/asm/unistd_64.h` inside `omarchy-mobile-build:latest`):
  - `SYS_EXECVE = 221` — direct `svc #0` in `lookup_direct_syscall`.
  - `"fork"` — lowered via `SYS_CLONE = 220` with `flags = SIGCHLD (17)`, `stack = 0`, `ptid = 0`, `tls = 0`, `ctid = 0` (`aarch64` `asm-generic` omits `SYS_fork`).
  - `SYS_WAIT4 = 260` — sign-extends 32-bit `pid` (`X0`) and `options` (`X2`) via `sxtw` before `svc #0` so negative `pid` values such as `-1` (wait for any child) follow the Linux aarch64 syscall ABI.
- **`rattle/library/std/src/os/linux.rt`**:
  - Added `#[system_call]` declarations in `mod raw` and `#[partial] #[unconfined] pub unsafe fn` wrappers:
    - `execve(path: *const u8, argv: *const *const u8, envp: *const *const u8) -> isize`
    - `fork() -> isize`
    - `wait4(pid: i32, status: *mut i32, options: i32, rusage: *mut u8) -> isize`
  - On `arm64-macos`, these cleanly return `-ENOSYS` (`-38`) for runtime probing.

### 2. Darwin `_flock` and atomic state-file adapters (`arm64-macos`)
- **`rattle/compiler/backend/arm64/src/darwin.rt`**:
  - Imported `"_flock"` (`IMP_FLOCK = 78`) from `/usr/lib/libSystem.B.dylib` (`LIBSYSTEM_IMPORTS: [&str; 79]`).
  - Wired `"flock" => CallKind::Flock`, `"unlink" => CallKind::Unlink`, `"rename" => CallKind::Rename`.
- **`rattle/compiler/backend/arm64/src/runtime.rt`**:
  - `CallKind::Flock`: zero-extends `fd` (`X0`) and `operation` (`X1`), calls `_flock` (Darwin `LOCK_SH=1, LOCK_EX=2, LOCK_NB=4, LOCK_UN=8` match Linux bit-for-bit, verified against `MacOSX.sdk/usr/include/sys/fcntl.h` and Linux `asm-generic/fcntl.h`), sign-extends `W0 -> X0`, and converts Darwin `-1` + `*__error()` via `check_posix_error` (`EAGAIN`/`EWOULDBLOCK` `35 -> -11`, `EBADF` `9 -> -9`, `ENOLCK` `77 -> -37`, `ENOTSUP`/`EOPNOTSUPP` `45/102 -> -95`).
  - `CallKind::Unlink` / `CallKind::Rename`: lower legacy `unlink(path)` and `rename(old, new)` to existing `IMP_UNLINKAT` / `IMP_RENAMEAT` with Darwin `AT_FDCWD = -2`.
  - `emit_openat_body`: maps Linux `O_NOFOLLOW` (`0x2_0000`) to Darwin `O_NOFOLLOW` (`0x100`), returning `-ELOOP` (`-40`) when opening symlinks.

### 3. Regression test suite
- **`rattle/bootstrap/macos/tests/linux_exec_flock/src/main.rt`**:
  - Exercises `flock` (`LOCK_EX`/`LOCK_SH`/`LOCK_NB`/`LOCK_UN`, `-EAGAIN` contention across two open file descriptions, `-EBADF`), `O_NOFOLLOW` (`-ELOOP`), `rename`, and `unlink` on both `arm64-macos` and `aarch64-linux`.
  - Exercises `fork`, `execve` (real `argv`/`envp` + pipe capture + `-ENOENT`), `wait4` (specific PID and `-1` any-child + exit-status decoding), and cross-process `flock` contention across `fork` on `aarch64-linux`, and verifies `-ENOSYS` probing on `arm64-macos`.

## Verification Results

### Compiler & Stdlib Cache Built
- Compiler: `build/rattle` (`56,038,896` bytes, SHA-256 `956c3e2ac6d8c3eef2bc0dca3e8172c50edba5346e1dcd18b478422136f1c3fb`, `codesign -v -v` valid on disk, 210/210 MIR crates, `check_native.py` 6/6 OK across `--baseline` and `-O3`).
- Stdlib cache: `build/stdlib-cache/` (all 7 crates: `core`, `os`, `global`, `access`, `alloc`, `heap`, `std`).

### Gate 1 — `rattle-macos self-test` (4/4 PASS)
```text
$ ./rattle/bootstrap/macos/rattle-macos self-test
1/4 ... build/rattle: valid on disk / satisfies its Designated Requirement
2/4 ... [PASS] native hello: exit=0 stdout='hello\n'
        [PASS] native operations: exit=7
        [PASS] cross-compiled x86_64-linux ELF: 63,344 bytes
3/4 ... [prove] checked all 42 logic libraries in 96.1s
        [prove] theorem PROVED in 5.5s (118,120 bytes)
        [prove] VERDICT PASSED & binary emitted in 4.5s (99,904 bytes)
        [PASS] formally proved native Mach-O: exit=42
4/4 ... library `RattleMacOS`: 19 module(s), 493 declaration(s) admitted, 0 not
All native macOS Apple Silicon Rattle self-tests passed!
```

### Gate 2 — `linux_exec_flock` + static-PIE `cli-router` (`execve`) + `linux_arm64_suite`

| Binary | Target | Size (bytes) | `PT_INTERP` | ARMv8.1 LSE count (`.text` `R E` `PT_LOAD`) | Result |
|---|---|---:|---:|---:|---|
| `linux_exec_flock_macos` | `arm64-macos` | `181,984` | N/A (Mach-O) | N/A | PASS (`codesign -v -v` valid) |
| `linux_exec_flock_aarch64` | `aarch64-linux` | `198,896` | `0` (`ET_DYN`) | `0 / 21,557` insns | PASS (`linux/arm64` container) |
| `linux_exec_flock_x86_64` | `x86_64-linux` | `98,632` | `0` (`ET_DYN`) | N/A (`EM_X86_64`) | PASS (valid ELF64) |
| `cli-router-aarch64` | `aarch64-linux` | `395,840` | `0` (`ET_DYN`) | `0 / 80,544` insns | PASS (`execve` dispatch + 698 Omarchy cmds) |
| `linux_arm64_suite_aarch64` | `aarch64-linux` | `527,112` | `0` (`ET_DYN`) | `0 / 109,456` insns | PASS (6/6 suites) |

Exact `cli-router-aarch64` verification output inside `omarchy-mobile-build:latest` (`--platform linux/arm64`):
```text
Command metadata check passed (1 commands)
resolve=/tmp/tmp.LZnbGo4h5y/bin/omarchy-demo-greet	hello	world
exec_rc=7 out=GREET_DISPATCH argv0=/tmp/tmp.LZnbGo4h5y/bin/omarchy-demo-greet args=[alpha|beta] env=tok_static_pie
direct_rc=7 out=GREET_DISPATCH argv0=/tmp/tmp.LZnbGo4h5y/bin/omarchy-demo-greet args=[gamma|delta] env=tok_direct
CLI_ROUTER_STATIC_PIE_EXECVE_ALL_PASS
```
And against the real Omarchy `bin/` directory mounted read-only:
```text
Command metadata check passed (698 commands)
/omarchy-bin/omarchy-version
```

> **Note on `qemu-aarch64 -cpu cortex-a53`:** `qemu-aarch64` is not installed on the macOS host or inside `omarchy-mobile-build:latest` (`which qemu-aarch64` empty in both). Runtime verification was performed natively on `aarch64` Linux inside `omarchy-mobile-build:latest` (`--platform linux/arm64`), and ARMv8.0-A / Cortex-A53 ISA safety was verified statically by extracting the entire executable `PT_LOAD` (`R E`) segment of every `aarch64-linux` ELF binary and disassembling every 32-bit instruction with `objdump -D -b binary -m aarch64`, confirming **0 ARMv8.1 LSE atomic instructions** (`cas*`, `swp*`, `ldadd*`, `ldclr*`, `ldeor*`, `ldset*`, `ldsmax*`, `ldsmin*`, `ldumax*`, `ldumin*`, `st*` LSE forms).

### Gate 3 — `thermal-charge` (`arm64-macos` + `aarch64-linux` static-PIE)

| Binary | Target | Size (bytes) | `PT_INTERP` | ARMv8.1 LSE count | Result |
|---|---|---:|---:|---:|---|
| `thermal-charge-macos` | `arm64-macos` | `378,976` | N/A (Mach-O) | N/A | PASS (`codesign -v -v` valid) |
| `thermal-charge-aarch64` | `aarch64-linux` | `396,544` | `0` (`ET_DYN`) | `0 / 68,639` insns | PASS (`linux/arm64` container) |

Exact Gate 3 outputs:
```text
[Gate 3a] thermal-charge (arm64-macos, 378,976 B):
  [PASS] macOS cross-process flock contention blocked 263ms until unlock -> throttled (500000 uA)
  [PASS] macOS thermal state machine (normal -> throttled -> paused -> throttled -> normal -> restore + symlink refusal)
[Gate 3b] thermal-charge (aarch64-linux static-PIE, 396,544 B, PT_INTERP=0, LSE=0/68639 insns):
  [PASS] linux/arm64 cross-process flock contention blocked 306ms until unlock -> throttled (500000 uA)
  [PASS] linux/arm64 thermal state machine (normal -> throttled -> paused -> throttled -> normal -> restore + symlink refusal)
```

## Reproduction Commands

```bash
# 1. Self-test (Gate 1)
./rattle/bootstrap/macos/rattle-macos self-test

# 2. Native arm64-macos flock + O_NOFOLLOW + Darwin -ENOSYS probe
./rattle/bootstrap/macos/rattle-macos build \
  rattle/bootstrap/macos/tests/linux_exec_flock/src/main.rt \
  --target arm64-macos -o /tmp/linux_exec_flock_macos
codesign -v -v /tmp/linux_exec_flock_macos
/tmp/linux_exec_flock_macos

# 3. Static-PIE aarch64-linux flock + fork/execve/wait4 + LSE=0 + cortex-a53 QEMU
./rattle/bootstrap/macos/rattle-macos build \
  rattle/bootstrap/macos/tests/linux_exec_flock/src/main.rt \
  --target aarch64-linux -o /tmp/linux_exec_flock_arm64
docker run --rm --platform linux/arm64 -v /tmp/linux_exec_flock_arm64:/t/test:ro rust:1-slim sh -eu -c '
  ! readelf -lW /t/test | grep -q INTERP
  /t/test
'

# 4. x86_64-linux static-PIE cross-compile check
./rattle/bootstrap/macos/rattle-macos build \
  rattle/bootstrap/macos/tests/linux_exec_flock/src/main.rt \
  --target x86_64-linux -o /tmp/linux_exec_flock_x64
file /tmp/linux_exec_flock_x64
```
