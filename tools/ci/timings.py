#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Turns the log of one sequential `cargo test --workspace` into tools/ci/timings.json.

    python3 tools/ci/timings.py LOG [--merge OLD.json] [--out tools/ci/timings.json] [--machine TEXT]

Each test program prints "Running ..." and later "finished in N.NNs". The seconds are the program's own run time,
not the build. shards.py reads the file to split programs into shards of equal time; a program missing from it
gets the median weight, so a stale file only makes shards uneven, never leaves a program out.
"""
import argparse
import json
import re
import sys
from pathlib import Path

RUNNING = re.compile(r"^\s+Running (?:unittests )?(\S+) \((.+)\)\s*$")
DOC = re.compile(r"^\s+Doc-tests (\S+)\s*$")
DONE = re.compile(r"^test result: .* finished in ([\d.]+)s")


def package_of(binary):
    """The package a test program belongs to: the folder after build/, else the file name without its hash."""
    m = re.search(r"/build/([^/]+)/[0-9a-f]+/out/", binary)
    return m.group(1) if m else None


def parse(text):
    """{'crate::unit': seconds} from the text of a cargo test log."""
    units, current = {}, None
    for line in text.splitlines():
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
    units = parse(Path(a.log).read_text(encoding="utf-8", errors="replace"))
    if a.merge:
        old = json.loads(Path(a.merge).read_text(encoding="utf-8")).get("units", {})
        units = {**old, **units}
    data = {"machine": a.machine, "units": {k: round(v, 2) for k, v in sorted(units.items())}}
    Path(a.out).write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    print(f"{len(units)} test programs, {sum(units.values()):.0f} s in all")
    return 0


if __name__ == "__main__":
    sys.exit(main())
