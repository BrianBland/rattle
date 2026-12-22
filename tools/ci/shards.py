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

Every test program of a crate lands in exactly one shard: a program missing
from timings.json gets the median weight, never zero, and is still run.
"""
import argparse
import json
import math
import re
import shlex
import statistics
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SHARD_SECONDS = 420   # one shard should take about this long
MAX_SHARDS = 8
DEFAULT_SECONDS = 5.0
# A test program that takes longer than this (measured on the build machine, 12 CPUs) is left to the merge
# queue: on a 4-CPU runner it took over 40 minutes, longer than a pull request should wait for one program.
HEAVY_SECONDS = 400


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


def queue_only(timings):
    """The test programs too long for a pull request's shards; the landing gate in the merge queue runs them."""
    return {u for u, sec in timings.get("units", {}).items() if sec > HEAVY_SECONDS}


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
    seen = [known[u] for u in units if u in known]
    default = statistics.median(seen) if seen else DEFAULT_SECONDS
    return {u: max(known.get(u, default), 0.1) for u in units}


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
    units = [u for u in unit_names(meta, set(crates)) if u not in skip]
    mine = lpt(weights_for(units, timings), n)[i - 1]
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
    return lines


def metadata(antt_dir):
    done = subprocess.run(["cargo", "metadata", "--no-deps", "--offline", "--format-version", "1"],
                          cwd=antt_dir, capture_output=True, text=True, check=True, timeout=120)
    return json.loads(done.stdout)


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=["args", "units", "run"])
    ap.add_argument("--crates", required=True, help="comma separated")
    ap.add_argument("--shard", default="1/1")
    ap.add_argument("--timings", default=str(HERE / "timings.json"))
    ap.add_argument("--antt", default=str(ROOT / "antt"))
    a = ap.parse_args(argv)
    crates = [c for c in a.crates.split(",") if c]
    meta = metadata(a.antt)
    timings = load_timings(a.timings)
    if a.what == "units":
        units = [u for u in unit_names(meta, set(crates)) if u not in landing_skip(a.antt) | queue_only(timings)]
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
