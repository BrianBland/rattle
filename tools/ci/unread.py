#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Files of rattle/ that no Bazel target reads, though the nearest BUILD file above them is the root one.

A file in a folder that has no BUILD file belongs to no package. The root package of `rattle/` (`rattle/BUILD.bazel`)
can still read it, through a glob or by naming it; if it does neither, no target can see the file, and a change to it
reaches no proof and no test. Until now the plan took such a file for a file of the root package, and the root package
holds `//:bootstrapped`, which every test depends on: a new folder with no BUILD file (a benchmark, say) selected all
4,380 tests and 369 proofs of Rattle, about 28 shards and 1,270 minutes of work.

`reason(path, build_text)` says why a file is read by nothing, or None when it may be read. It never says so when it is
in doubt: a BUILD file that loads a macro, a glob whose pattern is not a literal list, or one that cannot be read.
A file that another BUILD or .bzl file names as a label of the root package (`//:benchmarks/x`, `@rattle//:benchmarks/x`)
is read too: Labels asks git grep once.

A README of the bootstrap folder (`rattle/bootstrap/release/README-linux.md`) is the one global path that is also named
here: `bootstrap/` as a whole is read by every rule, but its prose is read by none.

Standard library only: the plan runs from a sparse checkout of tools/ci.
"""
import posixpath
import re
import subprocess

# What every rule of rattle/ reads (the same text as plan.BAZEL_BUILD; test_unread.py keeps the two equal).
GLOBAL = re.compile(r"^rattle/(MODULE\.bazel(\.lock)?|\.bazelrc|\.bazelversion|REPO\.bazel|BUILD\.bazel|bazel/|third_party/|bootstrap(\.sh|/)|antt/)|\.bzl$")
# A file that Bazel itself loads is never unread, wherever it lies and whether it exists or not (a deleted BUILD file takes its package away).
BAZEL_FILE = re.compile(r"(?:^|/)(?:BUILD|BUILD\.bazel|MODULE\.bazel|MODULE\.bazel\.lock|REPO\.bazel|WORKSPACE|WORKSPACE\.bazel|\.bazelrc|\.bazelversion|[^/]*\.bzl)$")
README = re.compile(r"^rattle/bootstrap/(?:.*/)?README[^/]*\.md$")
LOAD = re.compile(r"^\s*load\s*\(", re.M)
GLOB = re.compile(r"\bglob\s*\(")
GLOB_LIST = re.compile(r"\bglob\s*\(\s*(?:include\s*=\s*)?\[")
STRING = re.compile(r"\"([^\"\n]*)\"|'([^'\n]*)'")


def _pattern(text):
    """A Bazel glob pattern as a regular expression: `*` stays inside a folder, `**` is whole folders."""
    out, i = "", 0
    while i < len(text):
        if text.startswith("**/", i):
            out += "(?:[^/]+/)*"
            i += 3
        elif text.startswith("**", i):
            out += ".*"
            i += 2
        elif text[i] == "*":
            out += "[^/]*"
            i += 1
        elif text[i] == "?":
            out += "[^/]"
            i += 1
        else:
            out += re.escape(text[i])
            i += 1
    return re.compile(out + r"\Z")


def root_reads(build_text, name):
    """True unless the root BUILD file (its text) provably does not read `name`, a path relative to its folder."""
    if build_text is None or LOAD.search(build_text) or len(GLOB.findall(build_text)) != len(GLOB_LIST.findall(build_text)):
        return True
    for a, b in STRING.findall(build_text):
        literal = re.sub(r"^(?://)?:", "", a or b)
        if literal and (literal == name or _pattern(literal.lstrip("/")).match(name)):
            return True
    return False


class Labels:
    """The files that BUILD and .bzl files below a folder name as `//:file` (also behind `@rattle`), read once, on the first
    question. Called with a name, it says whether one does; when the folder cannot be searched, every name counts as named."""

    def __init__(self, folder):
        self.folder, self.names = folder, None

    def __call__(self, name):
        if self.names is None:
            try:
                done = subprocess.run(["git", "grep", "--no-index", "-h", "-o", "-E", "//:[^]\"' \t,)]+", "--", "*.bazel", "*.bzl", "BUILD"],
                                      cwd=self.folder, capture_output=True, text=True, timeout=120)
                self.names = False if done.returncode > 1 else {line[3:] for line in done.stdout.splitlines()}
            except (OSError, subprocess.SubprocessError, UnicodeError):
                self.names = False
        return self.names is False or name in self.names


def _git(root, *args, check=True):
    done = subprocess.run(["git", *args], cwd=root, capture_output=True, timeout=300)
    if check and done.returncode:
        raise OSError(f"git {' '.join(args)} failed")
    return done.stdout


def _under(path, names):
    """True when `path` or a folder above it is in `names`."""
    while path:
        if path in names:
            return True
        path = path.rpartition("/")[0]
    return False


class Tree:
    """What git says about the change that decides whether a file is read by nothing.

    Links: a symbolic link of the tree (rattle/library/alloc/src/vec/buffer.rt points to rattle/library/third_party/...) makes
    Bazel read the file it points to, while git reports only that file as changed. `linked(path)` is true for a file that
    any link resolves to, also when the link points to a folder above it, also through a chain of links, whether the link
    is in the tree now or was at the base (a link that the change removes or moves is read from the base).

    Packages at the base: `root_at_base(path)` is true when the nearest BUILD file above `path` in the base was the root
    one, so that a file whose package the change deletes is not taken for a file of no package.

    Whenever git cannot answer (no repository, no base), both answer the careful way: linked, and not root at the base."""

    def __init__(self, root, base):
        self.root, self.base = root, base
        self.targets = self.builds = None
        self.ok = False

    def _load(self):
        if self.targets is not None:
            return
        self.targets, self.builds = set(), set()
        try:
            links = {}
            for line in _git(self.root, "ls-files", "-s", "-z").decode("utf-8", "replace").split("\0"):
                if line.startswith("120000 "):
                    meta, _, path = line.partition("\t")
                    links[path] = meta.split()[1]
            if self.base:
                raw = _git(self.root, "diff", "--raw", "--no-renames", "-z", self.base, "HEAD").decode("utf-8", "replace").split("\0")
                for meta, path in zip(raw[0::2], raw[1::2]):
                    fields = meta.lstrip(":").split()
                    if fields and fields[0] == "120000":
                        links.setdefault("\0old/" + path, fields[2])
                tree = _git(self.root, "ls-tree", "-r", "--name-only", "-z", self.base).decode("utf-8", "replace").split("\0")
                self.builds = {p.rpartition("/")[0] for p in tree if p.rpartition("/")[2] in ("BUILD", "BUILD.bazel")}
            target = {}
            for path, sha in links.items():
                text = _git(self.root, "cat-file", "blob", sha).decode("utf-8", "replace")
                real = path[5:] if path.startswith("\0old/") else path
                target[path] = posixpath.normpath(posixpath.join(posixpath.dirname(real), text))
            current = {p: t for p, t in target.items() if not p.startswith("\0old/")}
            for t in target.values():
                self.targets.add(t)
                self.targets.add(self._resolve(t, current))
            self.ok = bool(self.base)
        except (OSError, subprocess.SubprocessError, ValueError):
            self.targets = None

    @staticmethod
    def _resolve(path, links, rounds=60):
        """The path with every link in it (itself, or a folder above it) replaced by what it points to."""
        for _ in range(rounds):
            parts = path.split("/")
            for i in range(len(parts), 0, -1):
                head = "/".join(parts[:i])
                if head in links:
                    path = posixpath.normpath(posixpath.join(links[head], *parts[i:])) if parts[i:] else links[head]
                    break
            else:
                return path
        return path

    def linked(self, path):
        self._load()
        return self.targets is None or _under(path, self.targets)

    def root_at_base(self, path, workspace):
        """True when, in the base, no BUILD file lay between `path` and the workspace's own."""
        self._load()
        if not self.ok:
            return False
        d = path.rpartition("/")[0]
        while d and d != workspace:
            if d in self.builds:
                return False
            d = d.rpartition("/")[0]
        return True


def reason(path, build_text, package, labelled=None, tree=None):
    """Why no target reads `path` (a path from the root of the repository), or None.

    `package` is the folder of the nearest BUILD file above it, relative to the repository ("rattle" for the root
    package of the workspace). Only a file of a folder below the root package is judged here. `labelled(name)`, when
    given, says whether another BUILD or .bzl file names the file as `//:name`: such a file is not judged unread.
    `tree` (a Tree) is asked about links and about the base; without one nothing is judged unread, since nothing is known."""
    parts = path.split("/")
    if BAZEL_FILE.search(path):
        return None
    if parts[0] != "rattle" or len(parts) < 3 or package != "rattle":
        return None
    if tree is None or tree.linked(path) or not tree.root_at_base(path, "rattle"):
        return None
    if GLOBAL.search(path) and not README.match(path):
        return None
    name = "/".join(parts[1:])
    if not root_reads(build_text, name) and not (labelled is not None and labelled(name)):
        if README.match(path):
            return "a README of the bootstrap folder: no target reads it"
        return "in a folder with no BUILD file that rattle/BUILD.bazel does not name: no target reads it"
    return None
