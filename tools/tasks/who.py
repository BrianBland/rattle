#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Who is working on these paths? Reads GitHub, writes nothing, needs no token for a short list.

    python3 tools/tasks/who.py stack/http/ stack/tls/lib.rs [--json]

Looks at the tasks that somebody holds (their `Files:` line) and at the real file lists of the open
pull requests. Without a token GitHub allows 60 requests an hour, and each pull request costs one.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import api  # noqa: E402
import free  # noqa: E402
import rules  # noqa: E402


def pr_files(client, number):
    return [f["filename"] for f in client.paged(f"/pulls/{number}/files")]


def working_on(client, cfg, paths, limit=None, issues=None, prs=None, files_of=None):
    """[{'kind': 'task'|'pull request', 'number', 'who', 'shared': [...]}] for the given paths."""
    wanted = [p for p in (rules.clean_path(x) for x in paths) if p]
    files_of = files_of or (lambda n: pr_files(client, n))
    raw = issues if issues is not None else client.paged("/issues", state="open")
    prs = prs if prs is not None else client.paged("/pulls", state="open")
    found = []
    for r in raw:
        v = free.view(r, cfg)
        if v["is_pr"] or not v["claimed"]:
            continue
        hit = rules.shared_paths(wanted, v["files"])
        if hit:
            found.append({"kind": "task", "number": v["number"], "who": ", ".join(v["assignees"]) or "(label only)", "title": v["title"], "shared": hit})
    for pr in prs[: limit or cfg["overlap_pr_limit"]]:
        hit = rules.shared_paths(wanted, files_of(pr["number"]))
        if hit:
            found.append({"kind": "pull request", "number": pr["number"], "who": pr["user"]["login"], "title": pr["title"], "shared": hit[:5]})
    return found


def main(argv=None, client=None, out=None):
    out = out or sys.stdout
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("paths", nargs="+")
    p.add_argument("--repo", default="rattle-foundation/rattle")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    cfg = rules.load_config()
    client = client or api.Client.from_env(a.repo, readonly=True)
    try:
        found = working_on(client, cfg, a.paths)
    except api.ApiError as e:
        print(f"who.py: {e}" + ("\nSet GITHUB_TOKEN to raise the limit." if e.limited else ""), file=sys.stderr)
        return 2
    if a.json:
        json.dump(found, out, indent=2)
        out.write("\n")
    else:
        for f in found:
            out.write(f"{f['kind']} #{f['number']} ({f['who']}): {rules.printable(f['title'])}\n    touches {rules.printable(', '.join(f['shared']))}\n")
        if not found:
            out.write("Nobody holds a task or has an open pull request on these paths.\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
