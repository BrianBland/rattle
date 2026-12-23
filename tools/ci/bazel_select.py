#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Which Bazel targets a change reaches, split into shards of even time, and the run of one shard.

    python3 tools/ci/bazel_select.py select --root subject --base BASE --head HEAD --out DIR [--all]
    python3 tools/ci/bazel_select.py run --shards DIR/shards.json --kind tests --index 1 --root subject

`select` asks Bazel (`bazel query`, nothing is built) for the test targets that the changed paths reach. The
paths-to-packages part is tools/proofs/reach.py, which has no Bazel in it. The targets are then split in two kinds,
run in this order: `tests` (what `bazel test //...` runs) and `proofs` (the members of `//compiler:proved`, the
compiler's own proofs, and the proofs of the stack workspaces). Each kind is cut into shards by measured time
(`bazel_timings.json`; a target that was never timed gets a default, never zero), at most MAX_SHARDS of
SHARD_SECONDS each. What does not fit is listed as NOT RUN in the summary and left to the nightly run: a shard
that would outlast its time limit is a worse answer than a plain list of what was left out.

`run` runs one shard with `bazel test`, in the workspace folder, and exits with Bazel's status. A shard with no
target says so and succeeds: that is a change that reaches no test, which the summary also says.

Standard library only (the Bazel binary is the only other thing it needs).
"""
import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "proofs"))
import reach  # noqa: E402  (tools/proofs/reach.py: git paths to workspaces and packages, no Bazel)

SHARD_SECONDS = 1800          # one shard should take about this long on a 4-CPU runner
MAX_SHARDS = {"tests": 6, "proofs": 6}
# Seconds per target when nothing was measured: a proof checks a whole library, a test runs one program.
DEFAULT_SECONDS = {"tests": 30.0, "proofs": 120.0}
VERDICTS = "//compiler:verdicts"
# Bazel's own limits for a 4-CPU, 16 GB runner; the repository cache is shared by the shards of one run only.
BAZEL_FLAGS = ["--jobs=4", "--local_resources=cpu=4", "--local_resources=memory=14000",
               "--noshow_progress", "--curses=no"]
BUILD_FLAGS = ["--define", "checked=off", "--keep_going"]
TEST_FLAGS = ["--define", "checked=off", "--keep_going", "--flaky_test_attempts=2", "--test_output=errors"]


def lockfile_flag(cwd):
    """`error` where the workspace has a MODULE.bazel.lock (a change that moves a dependency then fails instead of
    rewriting it), `update` where it has none: there is nothing to check against, and `error` would stop every query."""
    return "--lockfile_mode=error" if (Path(cwd) / "MODULE.bazel.lock").is_file() else "--lockfile_mode=update"


def load_timings(path=HERE / "bazel_timings.json"):
    """{'defaults': {...}, 'packages': {'tests/language': seconds per target}} or empty defaults."""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def weight(label, kind, timings):
    """Seconds one target is expected to take: the longest package prefix that was measured, else the default."""
    pkg = label.split(":")[0].lstrip("@").replace("rattle//", "").lstrip("/")
    best, per = "", None
    for prefix, sec in timings.get("packages", {}).items():
        if (pkg == prefix or pkg.startswith(prefix + "/")) and len(prefix) > len(best):
            best, per = prefix, sec
    if per is not None:
        return float(per)
    return float(timings.get("defaults", {}).get(kind, DEFAULT_SECONDS[kind]))


def shard(items, kind, timings, budget=SHARD_SECONDS, cap=None):
    """items: [(workspace, label)]. -> (shards, left_out): shards = [{"ws", "labels", "seconds"}], left_out = [(ws, label)].
    A shard holds one workspace. Longest first, each on the emptiest shard (a greedy split, at most 4/3 of the best)."""
    cap = MAX_SHARDS[kind] if cap is None else cap
    by_ws = {}
    for ws, label in items:
        by_ws.setdefault(ws, []).append(label)
    out, left = [], []
    room = cap
    for ws in sorted(by_ws, key=lambda w: (w != reach.RATTLE, w)):
        labels = sorted(set(by_ws[ws]))
        w = {l: weight(l, kind, timings) for l in labels}
        total = sum(w.values())
        n = max(1, min(room, math.ceil(total / budget))) if room > 0 else 0
        if n == 0:
            left += [(ws, l) for l in labels]
            continue
        keep, used = [], 0.0
        for l in labels:                    # what does not fit in n shards of `budget` (with 1/3 slack) is left out
            if used + w[l] <= n * budget * 4 / 3 or not keep:
                keep.append(l)
                used += w[l]
            else:
                left.append((ws, l))
        load, groups = [0.0] * n, [[] for _ in range(n)]
        for l in sorted(keep, key=lambda k: (-w[k], k)):
            i = min(range(n), key=lambda j: (load[j], j))
            groups[i].append(l)
            load[i] += w[l]
        out += [{"ws": ws, "labels": sorted(g), "seconds": round(s)} for g, s in zip(groups, load) if g]
        room -= n
    return out, left


# ---- asking Bazel

def bazel_query(expr, cwd, bazel="bazel"):
    """Labels of a query. A package that does not load is an error of the tree, not an empty answer."""
    done = subprocess.run([bazel, "query", expr, lockfile_flag(cwd), "--keep_going", "--noshow_progress"], cwd=cwd,
                          capture_output=True, text=True)
    if done.returncode not in (0, 3):
        raise RuntimeError(f"bazel query failed in {cwd} (exit {done.returncode}): {done.stderr[-600:]}")
    errors = [l[:300] for l in done.stderr.splitlines() if l.startswith("ERROR:")][:5] if done.returncode == 3 else []
    return {l for l in done.stdout.splitlines() if l.strip() and not l.startswith(("INFO", "WARNING"))}, errors


def changed_paths(root, base, head):
    done = subprocess.run(["git", "diff", "--name-only", "--no-renames", base, head], cwd=root, capture_output=True, text=True)
    if done.returncode:
        return None
    return [l for l in done.stdout.splitlines() if l]


def tree_files(root):
    done = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True, check=True)
    return done.stdout.splitlines()


def select(root, base, head, everything=False, bazel="bazel", query=bazel_query, timings=None):
    """The whole selection: {"tests": [...], "proofs": [...], "left_out": [...], "notes": [...], "errors": [...]}."""
    root = Path(root)
    timings = timings if timings is not None else load_timings()
    changed = [] if everything else changed_paths(root, base, head)
    notes, errors = [], []
    reason = "everything is selected (a full run)" if everything else None
    if changed is None:
        changed, reason = [], "the changed paths could not be read, so everything is selected"
    files = tree_files(root)
    fileset = set(files)
    has_build = lambda d: (f"{d}/BUILD.bazel" in fileset) or (f"{d}/BUILD" in fileset) if d else ("BUILD.bazel" in fileset)  # noqa: E731
    plan = reach.make_plan(changed, files, has_build, full_reason=reason)
    for path, why in plan.left_out:
        notes.append(f"{path}: {why}")
    tests, proofs, left = [], [], []
    for ws in plan.workspaces:
        reach_q, all_q = reach.selection_queries(plan, ws)
        if reach_q is None:
            continue
        cwd = root / ws
        try:
            everything_set, errs = query(all_q, cwd, bazel)
            errors += [f"{ws}: {e}" for e in errs]
            labels = (query(reach_q, cwd, bazel)[0] & everything_set) if reach_q != all_q else everything_set
            if ws == reach.RATTLE:
                proved, _ = query("tests(//compiler:proved)", cwd, bazel)
                tests += [(ws, l) for l in labels if l not in proved]
                proofs += [(ws, l) for l in labels if l in proved]
                proofs += [(ws, b) for b in reach.built_not_tested(plan, ws)]
            else:
                proofs += [(ws, l) for l in labels]
        except RuntimeError as e:
            errors.append(str(e))
    return {"tests": tests, "proofs": proofs, "notes": notes, "errors": errors, "reason": reason or "",
            "workspaces": {w: sorted(plan.packages[w]) for w in plan.workspaces}, "full": dict(plan.full)}


def split(selection, timings=None, budget=SHARD_SECONDS, cap=None):
    """Cuts a selection into shards. -> the file that `run` reads."""
    timings = timings if timings is not None else load_timings()
    out = {"tests": [], "proofs": [], "not_run": [], "notes": selection["notes"], "errors": selection["errors"],
           "reason": selection["reason"], "full": selection["full"]}
    for kind in ("tests", "proofs"):
        shards_, left = shard(selection[kind], kind, timings, budget, cap)
        out[kind] = shards_
        out["not_run"] += [f"{ws}:{l}" for ws, l in left]
    return out


def matrix(shards_file, kind):
    """The GitHub matrix of one kind: always at least one entry, so a job that the plan required never vanishes."""
    n = max(1, len(shards_file[kind]))
    return {"include": [{"index": i + 1, "of": n} for i in range(n)]}


def render(shards_file):
    """Markdown for the job summary."""
    t, p, n = shards_file["tests"], shards_file["proofs"], shards_file["not_run"]
    rows = [f"| tests | {sum(len(s['labels']) for s in t)} | {len(t)} | {sum(s['seconds'] for s in t) // 60} min of work |",
            f"| proofs | {sum(len(s['labels']) for s in p)} | {len(p)} | {sum(s['seconds'] for s in p) // 60} min of work |"]
    out = ["## Bazel targets this change reaches", "", "| kind | targets | shards | expected |", "|---|---|---|---|", *rows, ""]
    if shards_file.get("reason"):
        out += [f"Everything of a workspace is selected: {shards_file['reason']}.", ""]
    for ws, why in sorted(shards_file.get("full", {}).items()):
        out += [f"- `{ws}`: all of it, because {why}"]
    if n:
        out += ["", f"**NOT RUN here: {len(n)} target(s)** did not fit the shards of one pull request. The nightly run takes them.", "",
                "<details><summary>the targets that were left out</summary>", "", *[f"- `{x}`" for x in n[:200]]]
        out += ([f"- and {len(n) - 200} more"] if len(n) > 200 else []) + ["", "</details>"]
    for e in shards_file["errors"]:
        out += ["", f"**Bazel could not load part of the tree:** {e}"]
    return "\n".join(out) + "\n"


# ---- running one shard

FLOOR_GB = 6
# With this much free disk a shard runs in one Bazel call (a call has a start-up cost of seconds); with less, a package at a time.
WHOLE_ABOVE_GB = 30


def by_package(labels):
    """The labels of a shard in groups of one package each, in the order of the first label of each package."""
    groups = {}
    for label in labels:
        groups.setdefault(label.split(":")[0], []).append(label)
    return list(groups.values())


def free_gb(path):
    return shutil.disk_usage(path).free / 2**30


def run_shard(shards_file, kind, index, root, bazel="bazel", runner=subprocess.call, free=free_gb, floor=FLOOR_GB,
              whole_above=WHOLE_ABOVE_GB):
    """Runs one shard in one Bazel call when `whole_above` GB are free, else one package at a time. A runner has 14 GB, a proof run writes far more, so when the free disk falls
    below `floor` GB after a package, `bazel clean` gives the outputs back before the next one (the next package builds
    what it needs again). The result is the first failing status, and every package runs either way."""
    group = shards_file[kind]
    if not group:
        print(f"no {kind} target is reached by this change: nothing to run (that is the answer, not a skipped job)")
        return 0
    if not 1 <= index <= len(group):
        print(f"shard {index} of {len(group)} does not exist: the matrix and the shards file disagree")
        return 1
    s = group[index - 1]
    print(f"{kind} shard {index}/{len(group)}: {len(s['labels'])} target(s) of {s['ws']}, about {s['seconds'] // 60} min expected")
    cwd = Path(root) / s["ws"]
    tmp = Path(tempfile.gettempdir() if "RUNNER_TEMP" not in os.environ else os.environ["RUNNER_TEMP"])
    status = 0
    start = free(cwd if cwd.exists() else ".")
    groups = [s["labels"]] if start > whole_above else by_package(s["labels"])
    for n, labels_of in enumerate(groups, 1):
        labels = tmp / f"bazel-{kind}-{index}-{n}.targets"
        labels.write_text("\n".join(labels_of) + "\n", encoding="utf-8")
        before = free(cwd if cwd.exists() else ".")
        # `rattle` holds the tests. The other workspaces hold only libraries and aliases, whose proofs run when they are built;
        # `bazel test` there would end with status 4 (no test targets), which is no answer.
        verb = ["test", *TEST_FLAGS] if s["ws"] == "rattle" else ["build", *BUILD_FLAGS]
        rc = runner([bazel, *verb, *BAZEL_FLAGS, lockfile_flag(cwd), f"--target_pattern_file={labels}"], cwd=cwd)
        status = status or rc
        left = free(cwd if cwd.exists() else ".")
        # the written size per package is what tools/ci/bazel_timings.json and docs/ci.md should be refreshed from
        print(f"{labels_of[0].split(':')[0]}{' and ' + str(len(labels_of) - 1) + ' more' if len(groups) == 1 and len(labels_of) > 1 else ''}: status {rc}, wrote {before - left:.1f} GB, {left:.1f} GB of disk free")
        if left < floor:
            print(f"less than {floor} GB free: bazel clean")
            runner([bazel, "clean"], cwd=cwd)
    return status


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("select")
    s.add_argument("--root", required=True)
    s.add_argument("--base")
    s.add_argument("--head", default="HEAD")
    s.add_argument("--all", action="store_true")
    s.add_argument("--budget", type=int, default=SHARD_SECONDS, help="seconds of work one shard should hold")
    s.add_argument("--max-shards", type=int, help="shards per kind")
    s.add_argument("--out", required=True)
    s.add_argument("--bazel", default="bazel")
    s.add_argument("--github-output")
    s.add_argument("--summary")
    r = sub.add_parser("run")
    r.add_argument("--shards", required=True)
    r.add_argument("--kind", required=True, choices=["tests", "proofs"])
    r.add_argument("--index", type=int, required=True)
    r.add_argument("--root", required=True)
    r.add_argument("--bazel", default="bazel")
    r.add_argument("--floor-gb", type=float, default=FLOOR_GB, help="run bazel clean when less than this is free")
    r.add_argument("--whole-above-gb", type=float, default=WHOLE_ABOVE_GB, help="run a shard in one call above this much free disk")
    a = ap.parse_args(argv)
    if a.cmd == "select":
        if not a.all and not a.base:
            ap.error("select needs --base, or --all")
        sel = select(a.root, a.base, a.head, a.all, a.bazel)
        sh = split(sel, budget=a.budget, cap=a.max_shards)
        Path(a.out).mkdir(parents=True, exist_ok=True)
        (Path(a.out) / "shards.json").write_text(json.dumps(sh), encoding="utf-8")
        if a.github_output:
            with open(a.github_output, "a", encoding="utf-8") as fh:
                for kind in ("tests", "proofs"):
                    fh.write(f"{kind}=" + json.dumps(matrix(sh, kind), separators=(",", ":")) + "\n")
                fh.write("not_run=" + str(len(sh["not_run"])) + "\n")
        text = render(sh)
        if a.summary:
            with open(a.summary, "a", encoding="utf-8") as fh:
                fh.write(text)
        print(text)
        return 1 if sh["errors"] else 0
    sh = json.loads(Path(a.shards).read_text(encoding="utf-8"))
    return run_shard(sh, a.kind, a.index, a.root, a.bazel, floor=a.floor_gb, whole_above=a.whole_above_gb)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
