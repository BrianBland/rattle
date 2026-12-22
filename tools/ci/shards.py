#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Even shards by measured time.

timings.json holds the seconds each test program took on a CI-sized machine
(tools/ci/timings.py writes it from a real run). A shard is a set of test
programs; the longest ones are placed first, each on the shard that is
emptiest so far (longest-processing-time-first, at most 4/3 of the best split).

    shards.py args --crates antt,antt-elab --shard 2/3     # cargo commands for shard 2
    shards.py units --crates antt                          # every unit, with its seconds
    shards.py piece --unit antt-elab::lib --shard 2/5      # one cut of one test program, by test name

Every test program of a crate lands in exactly one shard: a program missing
from timings.json gets the median weight, never zero, and is still run.

A program with thousands of tests (antt-elab's unit tests take 40 minutes on a
runner) is cut into pieces by test name: timings.json says how many tests it has,
and the pieces are placed on the shards like any other unit. A piece lists the
tests of the program, sorts the names and runs every n-th one with --exact, so
the pieces together run each test once, with the same assertions.
"""
import argparse
import json
import math
import os
import re
import shlex
import statistics
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SHARD_SECONDS = 300   # one shard should take about this long
MAX_SHARDS = 10
DEFAULT_SECONDS = 5.0
# A test program that takes longer than this (measured on the build machine, 12 CPUs) is left to the merge
# queue: on a 4-CPU runner it took over 40 minutes, longer than a pull request should wait for one program.
HEAVY_SECONDS = 400
# A program above this many seconds is cut into pieces of about PIECE_SECONDS each, when it has the tests for it.
SPLIT_SECONDS = 400
PIECE_SECONDS = 300
MAX_PIECES = 8
MIN_TESTS_PER_PIECE = 20
# One cargo call takes at most this many characters of test names: Windows allows 32,000 for a whole command line,
# Linux about 2 million. Fewer calls waste less at the end of each, where the last long test runs alone.
NAMES_CHARS = 24000 if os.name == "nt" else 200000


def load_timings(path):
    """timings.json with the per-crate sums added under "antt"; {} when there is none."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    crates = {}
    for key, sec in data.get("units", {}).items():
        crates[key.split("::", 1)[0]] = crates.get(key.split("::", 1)[0], 0.0) + sec
    data["antt"] = crates
    return data


def pieces_of(unit, timings):
    """Into how many pieces a test program is cut: 1 unless it is long and timings.json counts enough tests in it.
    Only a program of the test harness can be cut (a lib, a bin, or a tests/ file), and never the doc tests."""
    sec = timings.get("units", {}).get(unit)
    if sec is None or sec <= SPLIT_SECONDS or unit.endswith("::doc"):
        return 1
    n = min(MAX_PIECES, math.ceil(sec / PIECE_SECONDS))
    return n if timings.get("tests", {}).get(unit, 0) >= n * MIN_TESTS_PER_PIECE else 1


def queue_only(timings):
    """The test programs too long for a pull request's shards; the landing gate in the merge queue runs them.
    A program that can be cut into pieces is not among them: each piece is short."""
    return {u for u, sec in timings.get("units", {}).items() if sec > HEAVY_SECONDS and pieces_of(u, timings) == 1}


def with_pieces(units, timings):
    """The units, each program that is cut replaced by its pieces, named 'crate::lib@2/5'."""
    out = []
    for u in units:
        n = pieces_of(u, timings)
        out += [f"{u}@{k}/{n}" for k in range(1, n + 1)] if n > 1 else [u]
    return out


def whole(piece):
    """('crate::lib', 2, 5) for 'crate::lib@2/5'; (name, 1, 1) for a unit that is not cut."""
    name, _, rest = piece.partition("@")
    k, _, n = rest.partition("/")
    return name, int(k or 1), int(n or 1)


def lpt(weights, n):
    """Place {name: seconds} on n shards, longest first, each on the emptiest. Returns n lists of names."""
    out = [[] for _ in range(n)]
    load = [0.0] * n
    for name in sorted(weights, key=lambda k: (-weights[k], k)):
        i = min(range(n), key=lambda j: (load[j], j))
        out[i].append(name)
        load[i] += weights[name]
    return out


def shard_count(total, per=SHARD_SECONDS, most=MAX_SHARDS):
    return max(1, min(most, math.ceil(total / per)))


def unit_names(meta, crates):
    """Every test program of the crates: 'crate::lib', 'crate::doc', 'crate::test/NAME', 'crate::bin/NAME'."""
    out = []
    for p in meta["packages"]:
        if p["name"] not in crates:
            continue
        for t in p["targets"]:
            kind = set(t["kind"])
            if kind & {"lib", "rlib", "proc-macro", "dylib", "cdylib", "staticlib"}:
                if t.get("test", True):
                    out.append(f"{p['name']}::lib")
                if t.get("doctest", True) and "lib" in kind:
                    out.append(f"{p['name']}::doc")
            elif "bin" in kind and t.get("test", True):
                out.append(f"{p['name']}::bin/{t['name']}")
            elif "test" in kind:
                out.append(f"{p['name']}::test/{t['name']}")
    return sorted(set(out))


def landing_skip(antt_dir):
    """The test programs that devloop.sh's landing gate leaves out (LANDING_SKIP), as 'crate::test/name'.
    They take 100 to 520 s each; the nightly run and a run without --landing keep them."""
    try:
        text = (Path(antt_dir) / "devloop.sh").read_text(encoding="utf-8")
    except OSError:
        return set()
    m = re.search(r"^LANDING_SKIP=\((.*?)\)", text, re.M | re.S)
    return {f"{a}::test/{b}" for a, b in re.findall(r"([\w-]+):([\w-]+)", m.group(1))} if m else set()


def weights_for(units, timings):
    known = timings.get("units", {})
    seen = [known[whole(u)[0]] for u in units if whole(u)[0] in known]
    default = statistics.median(seen) if seen else DEFAULT_SECONDS
    return {u: max(known.get(whole(u)[0], default) / whole(u)[2], 0.1) for u in units}


def shard_matrix(slow_crates, timings, meta=None):
    """The job matrix for the slow crates: {"include": [{"shard": i, "of": n}, ...]}, or [] for none."""
    if not slow_crates:
        return {"include": [{"shard": 1, "of": 1}]}  # a matrix needs one entry; the job's `if` keeps it from running
    total = sum(timings.get("antt", {}).get(c, DEFAULT_SECONDS) for c in slow_crates)
    total -= sum(sec for u, sec in timings.get("units", {}).items() if u in queue_only(timings) and u.split("::")[0] in slow_crates)
    n = shard_count(total)
    return {"include": [{"shard": i, "of": n} for i in range(1, n + 1)]}


def commands(meta, crates, timings, i, n, skip=frozenset()):
    """Shell lines for shard i of n (1-based), one cargo call per crate. `skip` names programs to leave out."""
    units = with_pieces([u for u in unit_names(meta, set(crates)) if u not in skip], timings)
    mine = lpt(weights_for(units, timings), n)[i - 1]
    # a program whose pieces all landed on this shard is run whole, in one cargo call
    count = {}
    for u in mine:
        count[whole(u)[0]] = count.get(whole(u)[0], 0) + 1
    cut = sorted(u for u in mine if whole(u)[2] > 1 and count[whole(u)[0]] < whole(u)[2])
    mine = {whole(u)[0] for u in mine if u not in cut}
    by_crate = {}
    for u in sorted(mine):
        crate, what = u.split("::", 1)
        by_crate.setdefault(crate, []).append(what)
    lines = []
    for crate, whats in sorted(by_crate.items()):
        args = []
        for w in whats:
            if w == "lib":
                args.append("--lib")
            elif w.startswith("bin/"):
                args += ["--bin", w[4:]]
            elif w != "doc":
                args += ["--test", w[5:]]
        every = len(whats) == len(unit_names(meta, {crate}))
        cargo = "cargo test --locked --no-fail-fast -p " + crate
        if every:
            lines.append(cargo)
            continue
        # cargo refuses --doc beside the other target options, so the doc tests are a call of their own
        if args:
            lines.append(cargo + " " + " ".join(args))
        if "doc" in whats:
            lines.append(cargo + " --doc")
    for u in cut:
        name, k, of = whole(u)
        # run from antt/, so the script is named by its whole path
        me = shlex.quote(Path(__file__).resolve().as_posix())
        lines.append(f"{shlex.quote(Path(sys.executable).as_posix())} -B {me} piece --unit {name} --shard {k}/{of}")
    return lines


def test_names(antt_dir, crate, target):
    """Every test of one test program, sorted: the harness's own list. [] when it could not be listed."""
    listed = subprocess.run(["cargo", "test", "--locked", "-p", crate, *target, "--", "--list", "--format", "terse"],
                            cwd=antt_dir, capture_output=True, text=True)
    if listed.returncode:
        print(listed.stdout + listed.stderr, file=sys.stderr)
        return []
    return sorted(m.group(1) for m in re.finditer(r"^(.+): test$", listed.stdout, re.M))


def cut_of(names, k, n, slow=None):
    """Piece k of n (1-based) of the sorted test names. Together the pieces are every name, once.
    The tests that timings.json knows to be slow ({name: seconds}) go first, each on the emptiest piece, as the
    programs go on the shards; every other test goes to every n-th place of the sorted names."""
    present = set(names)
    heavy = {name: sec for name, sec in (slow or {}).items() if name in present}
    load, mine = [0.0] * n, []
    for name in sorted(heavy, key=lambda x: (-heavy[x], x)):
        j = min(range(n), key=lambda p: (load[p], p))
        load[j] += heavy[name]
        if j == k - 1:
            mine.append(name)
    return sorted(mine + [name for name in names if name not in heavy][k - 1::n])


def name_batches(names, most=NAMES_CHARS):
    """The names in groups that fit one command line."""
    batch, size = [], 0
    for name in names:
        if batch and size + len(name) + 1 > most:
            yield batch
            batch, size = [], 0
        batch.append(name)
        size += len(name) + 1
    if batch:
        yield batch


def run_piece(antt_dir, unit, k, n, slow=None):
    """Run piece k of n of one test program, with --exact on its tests. Fails when the list is empty or a test fails."""
    crate, what = unit.split("::", 1)
    target = ["--lib"] if what == "lib" else ["--bin", what[4:]] if what.startswith("bin/") else ["--test", what[5:]]
    names = test_names(antt_dir, crate, target)
    if not names:
        print(f"shards.py: no test of {unit} could be listed, so no piece of it can run", file=sys.stderr)
        return 1
    mine = cut_of(names, k, n, slow)
    print(f"piece {k}/{n} of {unit}: {len(mine)} of its {len(names)} tests", flush=True)
    bad = 0
    for batch in name_batches(mine):
        line = ["cargo", "test", "--locked", "--no-fail-fast", "-p", crate, *target, "--", "--exact", *batch]
        bad += bool(subprocess.run(line, cwd=antt_dir).returncode)
    return 1 if bad else 0


def metadata(antt_dir):
    done = subprocess.run(["cargo", "metadata", "--no-deps", "--offline", "--format-version", "1"],
                          cwd=antt_dir, capture_output=True, text=True, check=True, timeout=120)
    return json.loads(done.stdout)


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=["args", "units", "run", "piece"])
    ap.add_argument("--crates", default="", help="comma separated")
    ap.add_argument("--unit", default="", help="piece: the program to cut, as 'crate::lib' or 'crate::test/name'")
    ap.add_argument("--shard", default="1/1")
    ap.add_argument("--timings", default=str(HERE / "timings.json"))
    ap.add_argument("--antt", default=str(ROOT / "antt"))
    a = ap.parse_args(argv)
    crates = [c for c in a.crates.split(",") if c]
    if a.what == "piece":
        i, n = (int(x) for x in a.shard.split("/"))
        return run_piece(a.antt, a.unit, i, n, load_timings(a.timings).get("slow_tests", {}).get(a.unit))
    if not crates:
        ap.error("--crates is needed")
    meta = metadata(a.antt)
    timings = load_timings(a.timings)
    if a.what == "units":
        units = with_pieces([u for u in unit_names(meta, set(crates)) if u not in landing_skip(a.antt) | queue_only(timings)], timings)
        for u, s in sorted(weights_for(units, timings).items()):
            print(f"{s:8.1f}  {u}")
        return 0
    i, n = (int(x) for x in a.shard.split("/"))
    lines = commands(meta, crates, timings, i, n, landing_skip(a.antt) | queue_only(timings))
    if a.what == "args":
        print("\n".join(lines))
        return 0
    failed = []
    for line in lines:   # every crate runs, whatever an earlier one did
        print(f"+ {line}", flush=True)
        if subprocess.run(shlex.split(line), cwd=a.antt).returncode:
            failed.append(line)
    for line in failed:
        print(f"FAILED: {line}\n  run it alone: (cd antt && {line})")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
