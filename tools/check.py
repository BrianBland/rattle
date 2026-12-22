#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Run here the steps of .github/workflows/ci.yml, before you open a pull request.

    python3 tools/check.py          # every step
    python3 tools/check.py --list   # name the steps, run nothing

Every failure is shown in one go. Exit status: 0 passed, 1 failed. A step that
cannot run on this machine (no actionlint, no network) is printed as NOT RUN:
copy those lines into "What I could not check" in the pull request.
Standard library only; Python 3.9 or newer.
"""
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ".github/scripts"
UPSTREAM = "https://github.com/anthropics/rattle.git"
PY = [sys.executable, "-B"]


def script(name, *args):
    return PY + [f"{SCRIPTS}/{name}", *args]


def steps():
    out = []
    if shutil.which("actionlint"):
        out.append(("workflow files (actionlint)", ["actionlint"]))
    else:
        out.append(("workflow files (actionlint)", None))
    out += [
        ("no whitespace errors", ["git", "diff", "--check", "origin/main", "HEAD"]),
        ("paths Windows can check out", script("windows_paths.py")),
        ("test ports", script("free_ports.py")),
        ("CODEOWNERS matches MAINTAINERS", script("codeowners.py", "--check")),
        ("names follow Rust", script("naming.py", "--check")),
        ("workflow time limits", script("workflow_limits.py", "--check")),
        ("project YAML templates", script("project_yaml.py", "--check")),
        ("skills keep their review step", script("skill_models.py")),
        ("feature checklist", script("functionality_checklist.py", "--check")),
        ("Markdown links", script("md_links.py")),
        ("floor documents", script("floor_docs.py")),
        ("MISTAKES.yaml guards", script("mistakes.py")),
        ("unit tests of the scripts", PY + ["-m", "unittest", "discover", "-s", SCRIPTS, "-p", "test_*.py"]),
        ("planted bugs", script("ci_controls.py")),
    ]
    return out


def main(argv):
    plan = steps()
    if "--list" in argv:
        for name, _ in plan:
            print(name)
        return 0
    failed, notrun = [], []
    for name, cmd in plan:
        if cmd is None:
            notrun.append(name)
            print(f"NOT RUN  {name}")
            continue
        done = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        ok = done.returncode == 0
        print(("ok       " if ok else "FAILED   ") + name)
        if not ok:
            failed.append(name)
            print((done.stdout + done.stderr).strip()[-2000:])
    print(f"{len(plan) - len(failed) - len(notrun)} passed, {len(failed)} failed, {len(notrun)} not run")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
