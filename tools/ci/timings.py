#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Turns the log of one sequential `cargo test --workspace` into tools/ci/timings.json.

    python3 tools/ci/timings.py LOG [--merge OLD.json] [--out tools/ci/timings.json] [--machine TEXT]

Each test program prints "Running ..." and later "finished in N.NNs". The seconds are the program's own run time,
not the build. shards.py reads the file to split programs into shards of equal time; a program missing from it
gets the median weight, so a stale file only makes shards uneven, never leaves a program out.
The file also counts the tests of each program ("running N tests"): shards.py cuts a long program into
pieces by test name only when it has enough tests for that.
"""
import argparse
import json
import re
import sys
from pathlib import Path

RUNNING = re.compile(r"^\s+Running (?:unittests )?(\S+) \((.+)\)\s*$")
DOC = re.compile(r"^\s+Doc-tests (\S+)\s*$")
DONE = re.compile(r"^test result: .* finished in ([\d.]+)s")
COUNT = re.compile(r"^running (\d+) tests?$")
# `cargo test -- -Zunstable-options --report-time` ends each line with the seconds of the test
TEST = re.compile(r"^test (\S+) \.\.\. ok <([\d.]+)s>$")
SLOW_TEST = 2.0   # the tests that took this long are kept by name, so that shards.py can spread them over the pieces


def package_of(binary):
    """The package a test program belongs to: the folder after build/, else the file name without its hash."""
    m = re.search(r"/build/([^/]+)/[0-9a-f]+/out/", binary)
    return m.group(1) if m else None


def parse(text, tests=None, slow=None):
    """{'crate::unit': seconds} from the text of a cargo test log. A dict passed as `tests` gets {'crate::unit': number of tests},
    one passed as `slow` gets {'crate::unit': {test name: seconds}} for the tests that took SLOW_TEST seconds or more."""
    units, current = {}, None
    for line in text.splitlines():
        m = TEST.match(line)
        if m:
            if slow is not None and current and float(m.group(2)) >= SLOW_TEST:
                slow.setdefault(current, {})[m.group(1)] = float(m.group(2))
            continue
        m = COUNT.match(line)
        if m and current and tests is not None:
            tests[current] = tests.get(current, 0) + int(m.group(1))
            continue
        m = RUNNING.match(line)
        if m:
            source, binary = m.groups()
            pkg = package_of(binary)
            stem = re.sub(r"-[0-9a-f]{16}$", "", Path(binary).name)
            if pkg is None:
                current = None
                continue
            if source.startswith("tests/"):
                current = f"{pkg}::test/{Path(source).stem}"
            elif source.endswith("main.rs"):
                current = f"{pkg}::bin/{stem}"
            else:
                current = f"{pkg}::lib"
            continue
        m = DOC.match(line)
        if m:
            current = f"{m.group(1).replace('_', '-')}::doc"
            continue
        m = DONE.match(line)
        if m and current:
            units[current] = units.get(current, 0.0) + float(m.group(1))
            current = None
    return units


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("log")
    ap.add_argument("--merge", help="an older timings.json whose units a missing one keeps")
    ap.add_argument("--out", default=str(Path(__file__).with_name("timings.json")))
    ap.add_argument("--machine", default="")
    a = ap.parse_args(argv)
    tests, slow = {}, {}
    units = parse(Path(a.log).read_text(encoding="utf-8", errors="replace"), tests, slow)
    if a.merge:
        old = json.loads(Path(a.merge).read_text(encoding="utf-8"))
        units, tests = {**old.get("units", {}), **units}, {**old.get("tests", {}), **tests}
        slow = {**old.get("slow_tests", {}), **slow}
    data = {"machine": a.machine, "units": {k: round(v, 2) for k, v in sorted(units.items())},
            "tests": {k: v for k, v in sorted(tests.items())},
            "slow_tests": {u: {t: round(x, 1) for t, x in sorted(names.items())} for u, names in sorted(slow.items())}}
    Path(a.out).write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    print(f"{len(units)} test programs, {sum(units.values()):.0f} s in all")
    return 0


if __name__ == "__main__":
    sys.exit(main())
