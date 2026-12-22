#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Which stack/ crates a pull request's negative controls cover, and on how many runners.

stack/controls.py holds about 2,400 controls. A pull request used to run all of
them however small the change. A control plants a bug in one crate and
needs that crate's tests to catch it, so a change can only break the controls
of the crates it changes and of the crates built on them (test.sh's CRATES
lists each crate's dependencies).

So a pull request runs the controls of the changed crates and every crate that
depends on them, on one runner for every PER_PART of them (at least one). A change to anything in stack/ that is not one crate's folder (test.sh,
controls.py, a shared file) runs everything, and so does every run on main.

tools/ci/plan.py calls plan() and prints the answer with the rest of the plan:
the crates whose controls run (empty: every crate), whether any control is in scope,
and the matrix of parts.
"""
import ast
import math
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# A part is sized by time, not by count: the controls of one part take about this long
# on a free runner. SECONDS_PER_CONTROL is the measured mean (tools/ci/timings.json says the real one).
PART_SECONDS = 420
SECONDS_PER_CONTROL = 2.2
PER_PART = int(PART_SECONDS / SECONDS_PER_CONTROL)
# Files outside stack/ that decide how the controls run: changing one runs them all.
RUNS_ALL = {".github/workflows/ci.yml", "tools/ci/stack_scope.py"}


def crates(test_sh):
    """{folder: {folders it depends on}} from test.sh's CRATES."""
    block = re.search(r"^CRATES=\(\n(.*?)^\)", test_sh, re.M | re.S)[1]
    rows = re.findall(r'^\s*"([\w-]+):(\w+):([\w,]*)"', block, re.M)
    folder_of = {name: folder for folder, name, _ in rows}
    return {folder: {folder_of[d] for d in deps.split(",") if d} for folder, _, deps in rows}


def counts(controls):
    """{crate folder: number of controls} from controls.py's CONTROLS rows."""
    out = {}
    for control in controls:
        out[control[0]] = out.get(control[0], 0) + 1
    return out


def load_controls(path):
    """controls.py's CONTROLS list, read as data. The file is never run: this is called
    on a pull request's copy in a job whose answer decides what must pass, and a
    program that the pull request wrote must not give that answer (ast.literal_eval
    refuses anything that is not a plain literal)."""
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "CONTROLS" for t in node.targets):
            return ast.literal_eval(node.value)
    raise ValueError(f"{path} has no CONTROLS list")


def scope(files, graph):
    """The folders whose controls a change can break, or None for every crate."""
    changed = set()
    for f in files:
        if f in RUNS_ALL:
            return None
        if not f.startswith("stack/"):
            continue
        parts = f.split("/")
        if len(parts) < 3 or parts[1] not in graph:
            return None  # test.sh, controls.py or another shared file
        changed.add(parts[1])
    reach = set(changed)
    grew = True
    while grew:
        grew = False
        for folder, deps in graph.items():
            if folder not in reach and deps & reach:
                reach.add(folder)
                grew = True
    return reach


def parts(controls, per_part=PER_PART):
    """The matrix for this many controls: one part for every PER_PART, at least one."""
    return list(range(1, max(1, math.ceil(controls / per_part)) + 1))


def plan(files, graph, per_crate, everything=False, per_part=PER_PART):
    """(crate names for controls.py, whether controls run, the parts matrix)."""
    reach = None if everything else scope(files, graph)
    if reach is None:
        return [], True, parts(sum(per_crate.values()), per_part)
    wanted = sorted(f for f in reach if per_crate.get(f))
    if not wanted:
        return [], False, [1]
    return wanted, True, parts(sum(per_crate[f] for f in wanted), per_part)
