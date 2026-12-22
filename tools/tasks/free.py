#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Which tasks are free? Reads GitHub, writes nothing, needs no token.

    python3 tools/tasks/free.py                       # the free tasks, best first
    python3 tools/tasks/free.py --area web --size small --json
    python3 tools/tasks/free.py --newcomer            # small tasks and good first issues first

A task is free when it is open, has nobody on it, is not a tracking issue (nor split into parts), is
not blocked, and no open pull request promises to close it. A blocker closed as "not planned" is not
resolved, although GitHub's own `-is:blocked` search counts it as resolved. Order: tasks of a core
milestone first, those that come after the core last, then the oldest.
"""
import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import api  # noqa: E402
import rules  # noqa: E402


def labels_of(raw):
    return [(label["name"] if isinstance(label, dict) else label) for label in raw.get("labels", [])]


def view(raw, cfg):
    """The parts of an issue that the rules need."""
    names = labels_of(raw)
    area = [n.split(":", 1)[1].strip() for n in names if n.startswith("area:")]
    size = next((n.split(":", 1)[1].strip() for n in names if n.startswith("size:")), None)
    ms = (raw.get("milestone") or {}).get("title")
    deps = raw.get("issue_dependencies_summary") or {}
    subs = raw.get("sub_issues_summary") or {}
    return {
        "number": raw["number"], "id": raw.get("id"), "title": raw["title"], "url": raw.get("html_url", ""),
        "state": raw["state"], "labels": names, "area": area, "size": size, "milestone": ms,
        "core": bool(ms and ms.startswith(cfg["core_milestone_prefix"])), "after_core": "after the core" in names,
        "good_first": "good first issue" in names,
        "assignees": [a["login"] for a in raw.get("assignees", [])],
        "claimed": cfg["claim_label"] in names or bool(raw.get("assignees")),
        "tracking": any(n in cfg["tracking_labels"] for n in names) or bool(subs.get("total")),
        "has_blockers": bool(deps.get("total_blocked_by")), "files": rules.parse_files(raw.get("body") or ""),
        "skip": any(n in cfg["skip_labels"] for n in names), "is_pr": "pull_request" in raw,
        "updated": raw.get("updated_at"), "user": (raw.get("user") or {}).get("login"),
    }


def pr_covers(prs, cfg, now, repo=None):
    """{issue number: [pull request numbers]} for the open pull requests that are not long dead."""
    out = {}
    for pr in prs:
        if pr.get("state") != "open":
            continue
        quiet = (now - rules.parse_time(pr["updated_at"])).days if pr.get("updated_at") else 0
        if quiet > cfg["pr_quiet_days"]:
            continue
        for n in rules.closes((pr.get("body") or "") + "\n" + (pr.get("title") or ""), repo):
            out.setdefault(n, []).append(pr["number"])
    return out


def blockers(client, number):
    """Blockers that are not resolved: open, or closed as not planned. [(number, why)]."""
    out = []
    for b in client.paged(f"/issues/{number}/dependencies/blocked_by"):
        if b.get("state") == "open":
            out.append((b["number"], "open"))
        elif b.get("state_reason") == "not_planned":
            out.append((b["number"], "closed as not planned"))
    return out


def free_tasks(client, cfg, now, area=None, size=None, newcomer=False, with_blocked=False, limit=None,
               exclude=(), issues=None, prs=None):
    raw = issues if issues is not None else client.paged("/issues", state="open")
    prs = prs if prs is not None else client.paged("/pulls", state="open")
    covered = pr_covers(prs, cfg, now, client.repo)
    found = []
    for r in raw:
        v = view(r, cfg)
        if v["is_pr"] or v["state"] != "open" or v["claimed"] or v["tracking"] or v["skip"] or v["number"] in exclude:
            continue
        if v["number"] in covered:
            continue
        if area and area not in v["area"] or size and v["size"] != size:
            continue
        found.append(v)

    def order(v):
        if newcomer:
            return (not v["good_first"], rules.SIZES.index(v["size"]) if v["size"] in rules.SIZES else 9,
                    not v["core"], v["after_core"], v["number"])
        return (not v["core"], v["after_core"], v["number"])

    found.sort(key=order)
    out = []
    for v in found:
        v["blocked_by"] = blockers(client, v["number"]) if v["has_blockers"] else []
        if v["blocked_by"] and not with_blocked:
            continue
        out.append(v)
        if limit and len(out) >= limit:
            break
    return out


def line(v):
    where = ",".join(v["area"]) or "-"
    return f"#{v['number']:<5} {v['size'] or '-':<7} {where:<10} {rules.printable(v['title'])}" + (" [blocked]" if v.get("blocked_by") else "")


def main(argv=None, client=None, now=None, out=None):
    out = out or sys.stdout
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--repo", default="rattle-foundation/rattle")
    p.add_argument("--area", help="only tasks with the label `area: NAME`")
    p.add_argument("--size", choices=rules.SIZES)
    p.add_argument("--newcomer", action="store_true", help="good first issues and small tasks first")
    p.add_argument("--blocked", action="store_true", help="also list blocked tasks")
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    cfg = rules.load_config()
    client = client or api.Client.from_env(a.repo, readonly=True)
    now = now or datetime.now(timezone.utc)
    try:
        tasks = free_tasks(client, cfg, now, a.area, a.size, a.newcomer, a.blocked, a.limit)
    except api.ApiError as e:
        print(f"free.py: {e}" + ("\nSet GITHUB_TOKEN to raise the limit (60 requests an hour without one)." if e.limited else ""), file=sys.stderr)
        return 2
    if a.json:
        keep = ("number", "title", "url", "area", "size", "milestone", "core", "good_first", "files", "labels", "blocked_by")
        json.dump([{k: t[k] for k in keep} for t in tasks], out, indent=2)
        out.write("\n")
    else:
        for t in tasks:
            out.write(line(t) + "\n")
        if not tasks:
            out.write("No free task matches. Nothing is wrong: all of them are taken, blocked or covered by a pull request.\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
