#!/usr/bin/env python3
"""Run ARM64 engine regressions through the installed Rattle driver, without a network."""
from pathlib import Path
import argparse
import signal
import subprocess as sp
import tempfile

TESTS = Path(__file__).resolve().parent / 'tests'

# An unproved build's `as` keeps the low bits, as in Rust, through these items of `core` (#943). The minimal
# fixture cores predate that, so each gets them here.
CASTS = '''
#[intrinsic = "truncating_cast"]
#[lang = "truncating_cast"]
pub fn truncating_cast<From, To>(value: From) -> To;
#[intrinsic = "rounding_cast"]
#[lang = "rounding_cast"]
pub fn rounding_cast<From, To>(value: From) -> To;
#[intrinsic = "saturating_cast"]
#[lang = "saturating_cast"]
pub fn saturating_cast<From, To>(value: From) -> To;
#[lang = "float_cast"]
pub trait FloatCast<To> {
    fn cast(self) -> To;
}
impl FloatCast<f32> for f32 {
    fn cast(self) -> f32 { self }
}
impl FloatCast<f64> for f32 {
    fn cast(self) -> f64 { rounding_cast(self) }
}
impl FloatCast<f32> for f64 {
    fn cast(self) -> f32 { rounding_cast(self) }
}
impl FloatCast<f64> for f64 {
    fn cast(self) -> f64 { self }
}
'''


def private_io_test(source):
    # Use a private file. The bundled test writes to a fixed name under /tmp.
    data = source.read_text().replace('struct Big {', '#[derive(Drop)]\nstruct Big {')
    marker = 'let path: [u8; 27] = ['
    start = data.index(marker) + len(marker)
    end = data.index('];', start)
    name = b'rattle_codegen_scratch.tmp\0'
    assert len(name) == 27
    return data[:start] + ', '.join(map(str, name)) + data[end:]


def check(compiler, folder, suite, args, expected, stdout):
    lib = TESTS / ('features' if suite == 'registers' else suite)
    main = lib / 'app/src/main.rt'
    if suite == 'features':
        code = private_io_test(main)
        main = folder / 'main.rt'
        main.write_text(code)
    if suite == 'registers':
        main = TESTS / 'registers/main.rt'
    core = lib / 'core/src/lib.rt'
    # These minimal fixtures originally targeted the older stage-0 frontend.
    text = core.read_text().replace(
        'spawn_thread(entry: fn(*mut u8), arg: *mut u8, stack: usize)',
        'spawn_thread<T>(entry: unsafe fn(*mut T), arg: *mut T, stack: u64)')
    # Declaring the prelude makes the crate `core`, which alone may declare an intrinsic.
    prelude = 'pub mod prelude {}' if suite == 'smoke' else 'pub mod prelude { pub use crate::Drop; }'
    core = folder / 'core.rt'
    core.write_text(f'#[lang = "prelude"] {prelude}\n' + text + CASTS)
    binary = folder / suite
    sp.run([compiler, 'build', '--unproved', '--target', 'arm64-macos', *args,
            '--crate-name', 'app', '--output', binary, '--library-crates', 'core,std',
            f'core={core}', f'std={lib}/std/src/lib.rt,core',
            f'app={main},core,std'], cwd=folder, check=True, timeout=90)
    sp.run(['codesign', '--verify', binary], cwd=folder, check=True)
    run = sp.run([binary], cwd=folder, capture_output=True, timeout=30)
    if (run.returncode, run.stdout) != (expected, stdout):
        raise SystemExit(f'{suite} {args}: exit={run.returncode}, {run.stdout!r}, {run.stderr!r}')
    print(f'{suite} {args[0]} OK', flush=True)


def check_remainder(compiler, folder, args):
    """The remainder of floats, with the real library."""
    lib = TESTS.parents[2] / 'library'
    crates = {'core': '', 'os': ',core', 'global': ',core', 'access': ',core,os',
              'alloc': ',core,global', 'heap': ',core,os,access,alloc',
              'std': ',core,os,access,heap,global,alloc'}
    binary = folder / 'remainder'
    sp.run([compiler, 'build', '--unproved', '--target', 'arm64-macos', *args,
            '--crate-name', 'app', '--output', binary, '--library-crates', ','.join(crates),
            *(f'{name}={lib}/{name}/src/lib.rt{uses}' for name, uses in crates.items()),
            f'app={TESTS}/remainder/src/main.rt,core,os,std'], cwd=folder, check=True, timeout=90)
    run = sp.run([binary], cwd=folder, capture_output=True, timeout=30)
    if run.returncode != 55:
        raise SystemExit(f'remainder {args}: exit={run.returncode}, {run.stderr!r}')
    print(f'remainder {args[0]} OK', flush=True)


def check_spawn_failure(compiler, folder, args):
    """A thread that can't get its own thread locals doesn't start, with the real library."""
    lib = TESTS.parents[2] / 'library'
    crates = {'core': '', 'os': ',core', 'global': ',core', 'access': ',core,os',
              'alloc': ',core,global', 'heap': ',core,os,access,alloc',
              'std': ',core,os,access,heap,global,alloc'}
    binary = folder / 'spawn_failure'
    sp.run([compiler, 'build', '--unproved', '--target', 'arm64-macos', *args,
            '--crate-name', 'app', '--output', binary, '--library-crates', ','.join(crates),
            *(f'{name}={lib}/{name}/src/lib.rt{uses}' for name, uses in crates.items()),
            f'app={TESTS}/spawn_failure/src/main.rt,core,os,std'], cwd=folder, check=True, timeout=90)
    run = sp.run([binary], cwd=folder, capture_output=True, timeout=30)
    if run.returncode != 42:
        raise SystemExit(f'spawn_failure {args}: check {run.returncode} failed, {run.stderr!r}')
    print(f'spawn_failure {args[0]} OK', flush=True)


def check_sockets(compiler, folder, args):
    """Socket addresses, which have Linux's bytes in a program, with the real library."""
    lib = TESTS.parents[2] / 'library'
    crates = {'core': '', 'os': ',core', 'global': ',core', 'access': ',core,os',
              'alloc': ',core,global', 'heap': ',core,os,access,alloc',
              'std': ',core,os,access,heap,global,alloc'}
    binary = folder / 'sockets'
    sp.run([compiler, 'build', '--unproved', '--target', 'arm64-macos', *args,
            '--crate-name', 'app', '--output', binary, '--library-crates', ','.join(crates),
            *(f'{name}={lib}/{name}/src/lib.rt{uses}' for name, uses in crates.items()),
            f'app={TESTS}/sockets/src/main.rt,core,os,std'], cwd=folder, check=True, timeout=90)
    run = sp.run([binary], cwd=folder, capture_output=True, timeout=30)
    if run.returncode != 42:
        raise SystemExit(f'sockets {args}: check {run.returncode} failed, {run.stderr!r}')
    print(f'sockets {args[0]} OK', flush=True)


def check_syscall_verify(compiler, folder, args):
    """Calls whose numbers Linux and Darwin give differently (getcwd, pipe, clocks, lseek, kill, nanosleep)."""
    lib = TESTS.parents[2] / 'library'
    crates = {'core': '', 'os': ',core', 'global': ',core', 'access': ',core,os',
              'alloc': ',core,global', 'heap': ',core,os,access,alloc',
              'std': ',core,os,access,heap,global,alloc'}
    binary = folder / 'syscall_verify'
    sp.run([compiler, 'build', '--unproved', '--target', 'arm64-macos', *args,
            '--crate-name', 'app', '--output', binary, '--library-crates', ','.join(crates),
            *(f'{name}={lib}/{name}/src/lib.rt{uses}' for name, uses in crates.items()),
            f'app={TESTS}/syscall_verify/src/main.rt,core,os,std'], cwd=folder, check=True, timeout=90)
    run = sp.run([binary], cwd=folder, capture_output=True, timeout=30)
    if run.returncode != 0 or not run.stdout.endswith(b'syscall_verify ok\n'):
        raise SystemExit(f'syscall_verify {args}: exit={run.returncode}, {run.stdout!r}, {run.stderr!r}')
    print(f'syscall_verify {args[0]} OK', flush=True)


def check_thread_stack(compiler, folder, args):
    """Stack sizes that a thread asks for, with the real library."""
    lib = TESTS.parents[2] / 'library'
    crates = {'core': '', 'os': ',core', 'global': ',core', 'access': ',core,os',
              'alloc': ',core,global', 'heap': ',core,os,access,alloc',
              'std': ',core,os,access,heap,global,alloc'}
    binary = folder / 'thread_stack'
    sp.run([compiler, 'build', '--unproved', '--target', 'arm64-macos', *args,
            '--crate-name', 'app', '--output', binary, '--library-crates', ','.join(crates),
            *(f'{name}={lib}/{name}/src/lib.rt{uses}' for name, uses in crates.items()),
            f'app={TESTS}/thread_stack/src/main.rt,core,os,std'], cwd=folder, check=True, timeout=90)
    run = sp.run([binary], cwd=folder, capture_output=True, timeout=30)
    if run.returncode != 42:
        raise SystemExit(f'thread_stack {args}: check {run.returncode} failed, {run.stderr!r}')
    print(f'thread_stack {args[0]} OK', flush=True)


def check_thread_leak(compiler, folder, args):
    """A thread that has ended gives its stack back: `vmmap` shows no stack region for it."""
    lib = TESTS.parents[2] / 'library'
    crates = {'core': '', 'os': ',core', 'global': ',core', 'access': ',core,os',
              'alloc': ',core,global', 'heap': ',core,os,access,alloc',
              'std': ',core,os,access,heap,global,alloc'}
    binary = folder / 'thread_leak'
    sp.run([compiler, 'build', '--unproved', '--target', 'arm64-macos', *args,
            '--crate-name', 'app', '--output', binary, '--library-crates', ','.join(crates),
            *(f'{name}={lib}/{name}/src/lib.rt{uses}' for name, uses in crates.items()),
            f'app={TESTS}/thread_leak/src/main.rt,core,os,std'], cwd=folder, check=True, timeout=90)
    threads = 3000
    process = sp.Popen([binary, str(threads)], cwd=folder, stdin=sp.PIPE, stdout=sp.PIPE, text=True)
    try:
        if process.stdout.readline().strip() != 'done':
            raise SystemExit(f'thread_leak {args}: the program did not finish')
        summary = sp.run(['vmmap', '-summary', str(process.pid)], capture_output=True, text=True,
                         timeout=30).stdout
        process.stdin.write('\n')
        process.stdin.close()
        code = process.wait(timeout=30)
    finally:
        process.kill()
    rows = [line.split() for line in summary.splitlines() if line.startswith('Stack ') and 'Guard' not in line]
    if code != 42 or len(rows) != 1:
        raise SystemExit(f'thread_leak {args}: exit {code}, vmmap rows {rows}')
    regions = int(rows[0][-1])
    # Without the fix there is one region for every thread that has run (about 3000 here).
    if regions > 100:
        raise SystemExit(f'thread_leak {args}: {regions} stack regions are left after {threads} threads')
    print(f'thread_leak {args[0]} OK ({regions} stack regions)', flush=True)


def check_callbacks(compiler, folder, args):
    """C calls an `extern "C" fn` on each kind of thread, with that thread's own locals."""
    lib = TESTS.parents[2] / 'library'
    crates = {'core': '', 'os': ',core', 'global': ',core', 'access': ',core,os',
              'alloc': ',core,global', 'heap': ',core,os,access,alloc',
              'std': ',core,os,access,heap,global,alloc'}
    callers = folder / 'libcallers.dylib'
    sp.run(['cc', '-O1', '-dynamiclib', '-install_name', callers, '-o', callers, TESTS / 'callbacks/callers.c'],
           check=True, timeout=60)
    binary = folder / 'callbacks'
    sp.run([compiler, 'build', '--unproved', '--target', 'arm64-macos', *args, '--image', callers,
            '--crate-name', 'app', '--output', binary, '--library-crates', ','.join(crates),
            *(f'{name}={lib}/{name}/src/lib.rt{uses}' for name, uses in crates.items()),
            f'app={TESTS}/callbacks/src/main.rt,core,os,access,std'], cwd=folder, check=True, timeout=90)
    run = sp.run([binary], cwd=folder, capture_output=True, timeout=60)
    if run.returncode != 42:
        raise SystemExit(f'callbacks {args}: exit={run.returncode}, {run.stderr!r}')
    print(f'callbacks {args[0]} OK', flush=True)


def check_variadic(compiler, folder, args):
    """What C reads for `...`: the calls that every target makes, and then Apple's rules, with the real library."""
    lib = TESTS.parents[2] / 'library'
    crates = {'core': '', 'os': ',core', 'global': ',core', 'access': ',core,os',
              'alloc': ',core,global', 'heap': ',core,os,access,alloc',
              'std': ',core,os,access,heap,global,alloc'}
    common = TESTS.parents[2] / 'tests/ffi/variadic'
    for name, test, expected, stdout in (('calls', common, 0, (common / 'expected.txt').read_bytes()),
                                         ('stack', TESTS / 'variadic', 42, b'')):
        # An `--image` stands in for the C library too, so it passes on what that has.
        readers = folder / f'lib{name}.dylib'
        sp.run(['cc', '-O1', '-dynamiclib', '-Wl,-reexport-lSystem', '-install_name', readers, '-o', readers,
                test / 'readers.c'], check=True, timeout=60)
        binary = folder / f'variadic_{name}'
        sp.run([compiler, 'build', '--unproved', '--target', 'arm64-macos', *args, '--image', readers,
                '--crate-name', 'app', '--output', binary, '--library-crates', ','.join(crates),
                *(f'{name}={lib}/{name}/src/lib.rt{uses}' for name, uses in crates.items()),
                f'app={test}/src/main.rt,core,os,std'], cwd=folder, stdin=sp.DEVNULL, check=True, timeout=90)
        run = sp.run([binary], cwd=folder, capture_output=True, timeout=60)
        if (run.returncode, run.stdout) != (expected, stdout):
            raise SystemExit(f'variadic {name} {args}: exit={run.returncode}, {run.stdout!r}, {run.stderr!r}')
        print(f'variadic {name} {args[0]} OK', flush=True)


def check_casts(compiler, folder, args):
    """Casts to and from 128 bits, in both dialects, with the real library."""
    lib = TESTS.parents[2] / 'library'
    crates = {'core': '', 'os': ',core', 'global': ',core', 'access': ',core,os',
              'alloc': ',core,global', 'heap': ',core,os,access,alloc',
              'std': ',core,os,access,heap,global,alloc'}
    for source in ('main.rt', 'rust.rs'):
        binary = folder / 'casts'
        sp.run([compiler, 'build', '--unproved', '--target', 'arm64-macos', *args,
                '--crate-name', 'app', '--output', binary, '--library-crates', ','.join(crates),
                *(f'{name}={lib}/{name}/src/lib.rt{uses}' for name, uses in crates.items()),
                f'app={TESTS}/casts/src/{source},core,os,std'], cwd=folder, check=True, timeout=90)
        run = sp.run([binary], cwd=folder, capture_output=True, timeout=30)
        if run.returncode != 55:
            raise SystemExit(f'casts {source} {args}: section {run.returncode - 1} differs from rustc, {run.stderr!r}')
        print(f'casts {source} {args[0]} OK', flush=True)


def build_with_library(compiler, folder, args, name, *options):
    """Builds the program in the folder `name` with the real library."""
    lib = TESTS.parents[2] / 'library'
    crates = {'core': '', 'os': ',core', 'global': ',core', 'access': ',core,os',
              'alloc': ',core,global', 'heap': ',core,os,access,alloc',
              'std': ',core,os,access,heap,global,alloc'}
    binary = folder / name
    sp.run([compiler, 'build', '--unproved', '--target', 'arm64-macos', *args, *options,
            '--crate-name', 'app', '--output', binary, '--library-crates', ','.join(crates),
            *(f'{crate}={lib}/{crate}/src/lib.rt{uses}' for crate, uses in crates.items()),
            f'app={TESTS}/{name}/src/main.rt,core,os,std'], cwd=folder, stdin=sp.DEVNULL, check=True, timeout=90)
    return binary


def check_constant_arguments(compiler, folder, args):
    """Constants of 16 bytes in calls of up to eleven arguments."""
    binary = build_with_library(compiler, folder, args, 'constant_arguments')
    run = sp.run([binary], cwd=folder, capture_output=True, timeout=30)
    if run.returncode != 42:
        raise SystemExit(f'constant_arguments {args}: check {run.returncode} failed, {run.stderr!r}')
    print(f'constant_arguments {args[0]} OK', flush=True)


def check_large_frames(compiler, folder, args):
    """A function whose frame doesn't fit in the stack ends the program as a stack overflow, on any thread."""
    binary = build_with_library(compiler, folder, args, 'large_frames')
    for thread in ([], ['thread']):
        for frame in range(11):
            run = sp.run([binary, str(frame), *thread], cwd=folder, capture_output=True, timeout=30)
            if run.returncode != (42 if frame == 0 else -signal.SIGTRAP):
                raise SystemExit(f'large_frames {args} {frame} {thread}: exit={run.returncode}, {run.stderr!r}')
    print(f'large_frames {args[0]} OK', flush=True)


def check_foreign_thread(compiler, folder, args):
    """A thread that C starts drops its thread locals, in a program that starts none itself, with the real library."""
    # Each crate optimized alone goes through other passes than `--whole-program`.
    for options in (args, ['-O3', '--no-fallback']) if '-O3' in args else (args,):
        binary = build_with_library(compiler, folder, options, 'foreign_thread')
        run = sp.run([binary], cwd=folder, capture_output=True, timeout=30)
        if run.returncode != 42:
            raise SystemExit(f'foreign_thread {options}: check {run.returncode} failed, {run.stderr!r}')
        print(f'foreign_thread {" ".join(options)} OK', flush=True)


def check_c_enums(compiler, folder, args):
    """C gets and gives an enum with no fields as the integer that it is, by Apple's rules for short ones."""
    enums = folder / 'libenums.dylib'
    sp.run(['cc', '-O1', '-dynamiclib', '-install_name', enums, '-o', enums, TESTS / 'c_enums/enums.c'],
           check=True, timeout=60)
    binary = build_with_library(compiler, folder, args, 'c_enums', '--image', enums)
    run = sp.run([binary], cwd=folder, capture_output=True, timeout=30)
    if run.returncode != 42:
        raise SystemExit(f'c_enums {args}: check {run.returncode} failed, {run.stderr!r}')
    print(f'c_enums {args[0]} OK', flush=True)


def check_c_pointers(compiler, folder, args):
    """Calls through `extern "C" fn` pointers to C's functions and to the program's own, by each side."""
    callees = folder / 'libcallees.dylib'
    sp.run(['cc', '-O1', '-dynamiclib', '-install_name', callees, '-o', callees, TESTS / 'c_pointers/callees.c'],
           check=True, timeout=60)
    binary = build_with_library(compiler, folder, args, 'c_pointers', '--image', callees)
    run = sp.run([binary], cwd=folder, capture_output=True, timeout=30)
    if run.returncode != 42:
        raise SystemExit(f'c_pointers {args}: check {run.returncode} failed, {run.stderr!r}')
    # A panic that C's call would have to pass through ends the process there, and so does the end of the stack.
    for how, why, message in (('panic', signal.SIGILL, b'panicked'), ('deep', signal.SIGTRAP, b'')):
        run = sp.run([binary, how], cwd=folder, capture_output=True, timeout=30)
        if run.returncode != -why or run.stdout or message not in run.stderr:
            raise SystemExit(f'c_pointers {args} {how}: exit={run.returncode}, {run.stdout!r}, {run.stderr!r}')
    # The caller fits before the copy of its argument does, so one of these sizes has room for only the caller.
    codes = [sp.run([binary, str(size)], cwd=folder, capture_output=True, timeout=30).returncode
             for size in range(1, 17)]
    if set(codes) != {42, -signal.SIGTRAP}:
        raise SystemExit(f'c_pointers {args}: exit codes {codes} for a large argument')
    print(f'c_pointers {args[0]} OK', flush=True)


def check_debug_info(compiler, folder):
    """The ARM64 backend writes no line tables, so `-g` has to fail and not be ignored."""
    source = folder / 'debug_info.rt'
    source.write_text('fn main() {}\n')
    for target in ('arm64-macos', 'aarch64-linux'):
        for args in ([], ['--baseline'], ['-O3'], ['--incremental']):
            binary = folder / 'debug_info'
            run = sp.run([compiler, 'build', '--unproved', '-g', '--target', target, *args, '--crate-name', 'app',
                          '--output', binary, f'app={source}'], cwd=folder, capture_output=True, text=True,
                         stdin=sp.DEVNULL, timeout=30)
            if run.returncode == 0 or 'the ARM64 backend writes no line tables' not in run.stderr or binary.exists():
                raise SystemExit(f'-g {target} {args}: exit={run.returncode}, {run.stderr!r}')
        print(f'-g {target} refused OK', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('compiler', type=Path)
    compiler = parser.parse_args().compiler.resolve()
    with tempfile.TemporaryDirectory() as temp:
        check_debug_info(compiler, Path(temp))
        for args in (['--baseline'], ['-O3', '--whole-program', '--no-fallback']):
            check(compiler, Path(temp), 'smoke', args, 55, b'Hello from native Rattle ARM64 on macOS!\n')
            check(compiler, Path(temp), 'features', args, 0, b'ALL 7 SUITES PASSED OK!\n')
            check(compiler, Path(temp), 'registers', args, 0, b'')
            check_remainder(compiler, Path(temp), args)
            check_spawn_failure(compiler, Path(temp), args)
            check_sockets(compiler, Path(temp), args)
            check_syscall_verify(compiler, Path(temp), args)
            check_thread_stack(compiler, Path(temp), args)
            check_thread_leak(compiler, Path(temp), args)
            check_callbacks(compiler, Path(temp), args)
            check_casts(compiler, Path(temp), args)
        for args in (['--baseline'], ['-O3', '--whole-program', '--no-fallback'], ['--incremental']):
            check_constant_arguments(compiler, Path(temp), args)
            check_large_frames(compiler, Path(temp), args)
            check_variadic(compiler, Path(temp), args)
            check_foreign_thread(compiler, Path(temp), args)
            check_c_enums(compiler, Path(temp), args)
            check_c_pointers(compiler, Path(temp), args)


if __name__ == '__main__':
    main()
