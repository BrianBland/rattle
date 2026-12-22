#!/usr/bin/env python3
# Copyright 2026 The Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Merge Open Rattle's main into this repository, after moving their files to where ours live.

    python3 tools/sync/sync.py REV             # REV is their main, for example FETCH_HEAD
    python3 tools/sync/sync.py REV --dry       # say what would happen, make nothing
    python3 tools/sync/sync.py REV --ours=BRANCH   # merge into BRANCH instead of HEAD
    python3 tools/sync/sync.py REV --branch=NAME   # name the new branch (default sync-<commit>)

Any other option is refused. The new branch must not exist yet: a branch that does is never moved,
because someone may have resolved its conflicts by hand.

Their tree keeps the notes at its root and has parts that this repository dropped (the web
page, the merge bot, the slot budget). A plain `git merge` of their main would meet every
one of those moves as a conflict. This script applies the moves in tools/sync/moves.json
to two trees, the last commit both histories share and their new main, and merges the three
trees: ours, the shared one and theirs, all in our layout. What it makes is a merge commit
with your HEAD and REV as parents, on a new branch; nothing in your checkout changes.

It reports, before anything else: the files they changed that we dropped or replaced (their
change is not taken; read it), and every change of theirs under .github/ and tools/, new, changed
or deleted, because those files run on our machines and in our CI.
Exit status: 0 merged cleanly, 1 conflicts (every conflicted path is printed; the branch is
made with the conflict markers in it, so that you can finish by hand), 2 could not start (a
revision that does not exist, an unknown option, a branch that already exists, a git failure).

Standard library only; Python 3.9 or newer; git 2.40 or newer (merge-tree --write-tree --merge-base).
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MOVES = Path(__file__).with_name("moves.json")


def git(*args, cwd=ROOT, env=None, data=None, check=True):
    done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, input=data,
                          env=dict(os.environ, **(env or {})))
    if check and done.returncode:
        print(f"sync: git {' '.join(args[:2])} failed: {done.stderr.decode('utf8', 'replace').strip()}", file=sys.stderr)
        raise SystemExit(2)
    return done


def mover(table):
    moves, prefixes = table["moves"], tuple(table["drop_prefixes"])
    files, ours = set(table["drop_files"]), set(table["ours"])

    def where(path):
        """The path in our layout, "drop" for a file we dropped, "ours" for one we rewrote."""
        if path in ours:
            return "ours"
        if path in moves:
            return moves[path]
        if path in files or path.startswith(prefixes):
            return "drop"
        return path
    return where


def entries(rev, cwd):
    out = git("ls-tree", "-r", "-z", "--full-tree", rev, cwd=cwd).stdout.decode("utf8", "surrogateescape")
    result = {}
    for rec in out.split("\0"):
        if rec:
            meta, path = rec.split("\t", 1)
            mode, _, sha = meta.split()
            result[path] = (mode, sha)
    return result


def moved_tree(rev, where, cwd):
    """A tree object holding rev's files in our layout, and the paths we left out."""
    left = []
    with tempfile.TemporaryDirectory() as tmp:
        env = {"GIT_INDEX_FILE": os.path.join(tmp, "index")}
        info = b""
        for path, (mode, sha) in entries(rev, cwd).items():
            new = where(path)
            if new in ("drop", "ours"):
                left.append((path, new))
                continue
            info += f"{mode} {sha}\t{new}\0".encode("utf8", "surrogateescape")
        git("update-index", "-z", "--index-info", cwd=cwd, env=env, data=info)
        tree = git("write-tree", cwd=cwd, env=env).stdout.decode().strip()
    return tree, left


def sync(rev, cwd=ROOT, table=None, branch=None, dry=False, out=print, ours="HEAD"):
    table = table or json.loads(MOVES.read_text(encoding="utf8"))
    where = mover(table)
    head = git("rev-parse", "--verify", "-q", ours + "^{commit}", cwd=cwd, check=False).stdout.decode().strip()
    theirs = git("rev-parse", "--verify", "-q", rev + "^{commit}", cwd=cwd, check=False).stdout.decode().strip()
    for given, found in ((ours, head), (rev, theirs)):
        if not found:
            out(f"sync: no such revision: {given}")
            return 2
    base = git("merge-base", head, theirs, cwd=cwd, check=False).stdout.decode().strip()
    if not base:
        out("sync: this history and theirs share no commit")
        return 2
    if base == theirs:
        out("sync: nothing to take, their main is already in this history")
        return 0
    base_tree, _ = moved_tree(base, where, cwd)
    their_tree, _ = moved_tree(theirs, where, cwd)
    # What they changed in files that we dropped or replaced: not taken, so it is shown.
    old, new = entries(base, cwd), entries(theirs, cwd)
    skipped = sorted(p for p in set(old) | set(new)
                     if old.get(p) != new.get(p) and where(p) in ("drop", "ours"))
    for p in skipped:
        out(f"not taken (we {'dropped' if where(p) == 'drop' else 'rewrote'} it): {p}")
    watched = sorted(p for p in set(old) | set(new) if old.get(p) != new.get(p)
                     and p.startswith((".github/", "tools/")) and where(p) == p)
    for p in watched:
        what = "new" if p not in old else "deleted" if p not in new else "changed"
        out(f"{what} on their side, taken: {p}  (read it before you push: it may need a budget or a bot we do not have)")
    # merge-tree takes commits, not trees: give each tree a commit of its own, with no parent. They are
    # loose objects that nothing refers to; `git gc` removes them.
    env = {"GIT_AUTHOR_NAME": os.environ.get("GIT_AUTHOR_NAME", "sync"), "GIT_AUTHOR_EMAIL": os.environ.get("GIT_AUTHOR_EMAIL", "sync@localhost"),
           "GIT_COMMITTER_NAME": os.environ.get("GIT_COMMITTER_NAME", "sync"), "GIT_COMMITTER_EMAIL": os.environ.get("GIT_COMMITTER_EMAIL", "sync@localhost")}
    tree_of_head = git("rev-parse", head + "^{tree}", cwd=cwd).stdout.decode().strip()
    base_c, ours_c, theirs_c = (git("commit-tree", t, cwd=cwd, env=env, data=b"tree for merge-tree\n").stdout.decode().strip()
                                for t in (base_tree, tree_of_head, their_tree))
    merged = git("merge-tree", "--write-tree", "--no-messages", f"--merge-base={base_c}", ours_c, theirs_c,
                 cwd=cwd, check=False)
    lines = merged.stdout.decode("utf8", "surrogateescape").split("\n")
    if merged.returncode not in (0, 1) or not lines[0]:
        out("sync: git merge-tree failed: " + merged.stderr.decode("utf8", "replace").strip())
        if b"merge-base" in merged.stderr:
            out("sync: this needs git 2.40 or newer (git --version)")
        return 2
    # Line 0 is the tree, then one line "MODE SHA STAGE<TAB>PATH" for each stage of each conflicted file.
    tree, conflicts = lines[0], sorted({l.split("\t", 1)[1] for l in lines[1:] if "\t" in l})
    if dry:
        out(f"dry run: {'clean' if merged.returncode == 0 else str(len(conflicts)) + ' conflicting paths'}")
        for p in conflicts:
            out(f"conflict: {p}")
        return merged.returncode
    name = branch or "sync-" + theirs[:9]
    ref = name if name.startswith("refs/") else f"refs/heads/{name}"
    if git("rev-parse", "--verify", "-q", ref, cwd=cwd, check=False).returncode == 0:
        out(f"sync: branch {name} exists; it is never moved. Delete it or pass --branch=OTHER")
        return 2
    msg = f"Merge Open Rattle {theirs[:9]} in our layout\n\nTheir files moved to where ours live by tools/sync (docs/project/SYNC.md).\n"
    commit = git("commit-tree", tree, "-p", head, "-p", theirs, cwd=cwd, env=env, data=msg.encode()).stdout.decode().strip()
    git("update-ref", ref, commit, "0" * len(commit), cwd=cwd)  # the zero id: only if the branch is still absent
    for p in conflicts:
        out(f"conflict: {p}")
    out(f"branch {name}: {commit[:9]} ({'merged cleanly' if merged.returncode == 0 else 'with conflict markers in ' + str(len(conflicts)) + ' paths'})")
    return merged.returncode


def main(argv, cwd=ROOT):
    known = ("--dry", "--ours=", "--branch=")
    unknown = [a for a in argv if a.startswith("-") and not (a == "--dry" or a.startswith(known[1:]))]
    if unknown:
        print(f"sync: unknown option: {unknown[0]}\n", file=sys.stderr)
        print(__doc__)
        return 2
    args = [a for a in argv if not a.startswith("--")]
    ours = next((a.split("=", 1)[1] for a in argv if a.startswith("--ours=")), "HEAD")
    branch = next((a.split("=", 1)[1] for a in argv if a.startswith("--branch=")), None)
    if len(args) != 1:
        print(__doc__)
        return 2
    return sync(args[0], cwd=cwd, dry="--dry" in argv, ours=ours, branch=branch)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
