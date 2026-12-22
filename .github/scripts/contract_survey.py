#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Lists the public functions of core, alloc and std by what their contract says.

    python3 -B .github/scripts/contract_survey.py [--root rattle/library] [--calls DIR ...]
                                      [--list] [--top N] [--json FILE]

Each function the library defines falls in one group:

  free          a function of a module
  method        a method of an inherent `impl`
  trait         a method of a `trait` or of an `impl Trait for T`
  macro         a function written inside a `macro_rules!` (one entry, many copies)
  foreign       a public function with no body: an intrinsic or a system call
  private       no `pub`, or `pub(crate)`, `pub(super)`, `pub(in ..)`

and one state, from its own `requires` and `ensures` clauses:

  none     no `requires` and no `ensures`
  silent   it returns a value, and no `ensures` clause mentions `result`
  stated   anything else

The count is text only: it does not resolve names, so a `pub fn` in a private module is
listed as public, and a call is counted by its name (`.len(`, `Vec::len(`, `len(`), so a
name that several types define is counted for all of them (`shared` says how many).
`--calls` takes folders of `.rt` and `.rs` programs whose calls are counted.
"""

import argparse
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CRATES = ("core", "alloc", "std")
QUALIFIERS = {"const", "unsafe", "async", "extern", "default", "pub", "safe"}
# A clause with these words in its text says something about the return value.
RESULT = re.compile(r"(?<![\w-])result(?![\w])")
WORD = re.compile(r"[A-Za-z_][\w]*")


def strip(text):
    """Comments, strings and chars become spaces, so that braces in them do not count."""
    out = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        two = text[i : i + 2]
        if two == "//":
            j = text.find("\n", i)
            j = n if j < 0 else j
            out.append(" " * (j - i))
            i = j
        elif two == "/*":
            depth, j = 1, i + 2
            while j < n and depth:
                if text.startswith("/*", j):
                    depth, j = depth + 1, j + 2
                elif text.startswith("*/", j):
                    depth, j = depth - 1, j + 2
                else:
                    j += 1
            out.append(re.sub(r"[^\n]", " ", text[i:j]))
            i = j
        elif c == "r" and re.match(r'r#*"', text[i:]) and (i == 0 or not text[i - 1].isalnum()):
            m = re.match(r'r(#*)"', text[i:])
            end = text.find('"' + m.group(1), i + m.end())
            j = n if end < 0 else end + 1 + len(m.group(1))
            out.append(re.sub(r"[^\n]", " ", text[i:j]))
            i = j
        elif c == '"':
            j = i + 1
            while j < n and text[j] != '"':
                j += 2 if text[j] == "\\" else 1
            j = min(j + 1, n)
            out.append(re.sub(r"[^\n]", " ", text[i:j]))
            i = j
        elif c == "'":
            m = re.match(r"'(\\.[^']*|[^\\'])'", text[i:])
            if m:
                out.append(" " * m.end())
                i += m.end()
            else:
                out.append(c)  # a lifetime
                i += 1
        else:
            out.append(c)
            i += 1
    return "".join(out)


def matching(text, i, open_c, close_c):
    """The index after the bracket that closes the one at `i`."""
    depth = 0
    for j in range(i, len(text)):
        if text[j] == open_c:
            depth += 1
        elif text[j] == close_c:
            depth -= 1
            if depth == 0:
                return j + 1
    return len(text)


def block_kind(header):
    """What a `{` that is not a function body opens, from the text since the last boundary."""
    h = re.sub(r"#!?\[[^\]]*\]", " ", header).strip()
    if re.search(r"\bmacro_rules\s*!", h):
        return "macro"
    if re.search(r"(^|\s)trait\s", h):
        return "trait"
    if re.search(r"(^|\s)impl\b", h):
        return "traitimpl" if re.search(r"\sfor\s", h) else "impl"
    return "other"


def owner_of(header):
    """The type an `impl` is for: `Vec` for `impl<T> Vec<T>` and for `impl<T> Tr for Vec<T>`."""
    h = re.sub(r"#!?\[[^\]]*\]", " ", header)
    m = re.search(r"\bimpl\b\s*(?:<(?:[^<>]|<[^<>]*>)*>)?\s*(.*)", h, re.S)
    if not m:
        return ""
    rest = m.group(1)
    if re.search(r"\sfor\s", " " + rest):
        rest = re.split(r"\sfor\s", " " + rest, maxsplit=1)[1]
    rest = re.sub(r"^[\s&*]*(?:'\w+\s*)?(?:const\s|mut\s|dyn\s)*", "", rest)
    if rest.startswith("["):
        return "slice"
    m = re.match(r"[\w:]+", rest)
    return m.group(0).split("::")[-1] if m else ""


class Fn:
    def __init__(self, **kw):
        self.__dict__.update(kw)

    def as_dict(self):
        return dict(self.__dict__)


def parse(text, path):
    """Every `fn` of one file, with its group and its clauses."""
    text = strip(text)
    fns = []
    stack = []  # kinds of the open blocks
    owners = []  # the type of each, for an `impl`
    i, n = 0, len(text)
    start = 0  # where the text since the last boundary begins
    while i < n:
        c = text[i]
        if c in ";":
            start = i + 1
            i += 1
        elif c == "{":
            kind = block_kind(text[start:i])
            stack.append(kind)
            owners.append(owner_of(text[start:i]) if kind in ("impl", "traitimpl") else "")
            start = i + 1
            i += 1
        elif c == "}":
            if stack:
                stack.pop()
                owners.pop()
            start = i + 1
            i += 1
        elif text.startswith("fn", i) and re.match(r"fn\s+[A-Za-z_]", text[i:]) and (i == 0 or not (text[i - 1].isalnum() or text[i - 1] in "_$")):
            head = text[start:i]
            m = re.match(r"fn\s+([A-Za-z_]\w*)", text[i:])
            name = m.group(1)
            j = i + m.end()
            while j < n and text[j] != "(":
                j = matching(text, j, "<", ">") if text[j] == "<" else j + 1
            params_end = matching(text, j, "(", ")")
            params = text[j:params_end]
            j = params_end
            clauses, returns, body = [], "", None
            ret_start = None
            while j < n:
                if text[j].isspace():
                    j += 1
                    continue
                if text[j] == ";":
                    if ret_start is not None and not returns:
                        returns = text[ret_start:j].strip()
                    j += 1
                    break
                if text[j] == "{":
                    k = matching(text, j, "{", "}")
                    body = (j, k)
                    break
                m = re.match(r"(ensures|requires|total_if|panics_only_if|always|spec)\*?(?![\w-])", text[j:])
                if m and not (text[j - 1].isalnum() or text[j - 1] == "_"):
                    if ret_start is not None and not returns:
                        returns = text[ret_start:j].strip()
                    k = text.find("{", j)
                    close = matching(text, k, "{", "}")
                    clauses.append((m.group(0), text[k + 1 : close - 1]))
                    j = close
                    continue
                m = re.match(r"ghost\s+[\w-]+\s*:?\s*\{", text[j:])
                if m:
                    j = matching(text, j + m.end() - 1, "{", "}")
                    continue
                if text.startswith("->", j) and ret_start is None:
                    ret_start = j + 2
                j += 1
            if ret_start is not None and not returns and body is not None:
                returns = text[ret_start:body[0]].strip()
            returns = re.split(r"\bwhere\b", returns)[0].strip()
            kind = stack[-1] if stack else "file"
            words = set(WORD.findall(re.sub(r"pub\s*\([^)]*\)", "pub_restricted", head.split("]")[-1])))
            if "pub_restricted" in words:
                vis = "restricted"
            elif "pub" in words:
                vis = "pub"
            else:
                vis = "private"
            if kind in ("trait", "traitimpl"):
                group = "trait"
            elif "macro" in stack:
                group = "macro"
            elif vis != "pub":
                group = "private"
            elif kind == "impl":
                group = "method"
            else:
                group = "free"
            if body is None and group in ("free", "method"):
                group = "foreign"
            returns_value = bool(returns) and returns not in ("()", "!")
            names = [k for k, _ in clauses]
            has = any(k.rstrip("*") in ("requires", "ensures") for k in names)
            says_result = any(k.startswith("ensures") and RESULT.search(t) for k, t in clauses)
            if not has:
                state = "none"
            elif returns_value and not says_result:
                state = "silent"
            else:
                state = "stated"
            line = text.count("\n", 0, i) + 1
            takes_mut = "&mut" in params.split(",")[0] if params else False
            owner = next((o for k, o in zip(reversed(stack), reversed(owners)) if k in ("impl", "traitimpl")), "")
            fns.append(Fn(path=path, line=line, name=name, owner=owner, group=group, state=state, returns=returns,
                          has_body=body is not None, takes_mut=takes_mut, impl_kind=kind))
            # the body may hold nested fns, so go on from its start
            if body is not None:
                stack.append("body")
                owners.append("")
                start = body[0] + 1
                i = body[0] + 1
                continue
            start = j
            i = j
        else:
            i += 1
    return fns


def library_files(root):
    seen, files = set(), []
    for crate in CRATES:
        base = os.path.join(root, crate, "src")
        for d, _, names in os.walk(base):
            for f in sorted(names):
                if f.endswith(".rt"):
                    p = os.path.join(d, f)
                    real = os.path.realpath(p)
                    if real not in seen and os.path.isfile(real):
                        seen.add(real)
                        files.append((crate, os.path.relpath(p, root).replace(os.sep, "/"), real))
    return sorted(files)


def survey(root):
    out = []
    for crate, rel, real in library_files(root):
        with open(real, encoding="utf-8") as f:
            text = f.read()
        for fn in parse(text, rel):
            fn.crate = crate
            out.append(fn)
    return out


CALL = re.compile(
    r"(?:(?P<dot>\.\s*)|(?<![\w$])(?:(?P<q>[A-Za-z_]\w*)\s*::\s*)?)(?P<n>[A-Za-z_]\w*)\s*(?:::\s*<[^>()]*>\s*)?\("
)


class Calls:
    """Calls by name: after a dot, after `Type::`, or bare."""

    def __init__(self):
        self.dot, self.qual, self.bare = {}, {}, {}

    def add(self, text):
        for m in CALL.finditer(text):
            before = text[max(0, m.start() - 3) : m.start()].rstrip()
            if before.endswith("fn") or before.endswith("macro_rules!"):
                continue
            n = m.group("n")
            if m.group("dot"):
                self.dot[n] = self.dot.get(n, 0) + 1
            elif m.group("q"):
                k = (m.group("q"), n)
                self.qual[k] = self.qual.get(k, 0) + 1
            else:
                self.bare[n] = self.bare.get(n, 0) + 1

    def of(self, fn, shared):
        """An estimate for one function. A method: its `Owner::name(` calls plus its share of the
        `.name(` calls. A free function: its `module::name(` calls, where the module is a folder
        or file of its path, since a bare `name(` could be anything."""
        if fn.group == "method":
            return self.qual.get((fn.owner, fn.name), 0) + self.dot.get(fn.name, 0) // shared
        parts = {re.sub(r"\..*", "", x) for x in fn.path.split("/")[2:]}
        return sum(v for (q, n), v in self.qual.items() if n == fn.name and q in parts) // shared


def count_calls(folders):
    calls = Calls()
    for folder in folders:
        for d, dirs, names in os.walk(folder):
            dirs[:] = [x for x in dirs if x not in (".git", "target", "node_modules")]
            for f in names:
                if not f.endswith((".rs", ".rt")):
                    continue
                try:
                    with open(os.path.join(d, f), encoding="utf-8") as fh:
                        calls.add(strip(fh.read()))
                except (OSError, UnicodeDecodeError):
                    continue
    return calls


def report(fns, calls, top, listing):
    groups = ("free", "method", "foreign", "trait", "macro", "private")
    lines = []
    lines.append("group     none  silent  stated   total")
    for g in groups:
        c = {s: sum(1 for f in fns if f.group == g and f.state == s) for s in ("none", "silent", "stated")}
        lines.append(f"{g:<8} {c['none']:>5} {c['silent']:>7} {c['stated']:>7} {sum(c.values()):>7}")
    # One row per name and owner: a platform copy (`x.windows.rt`) and a macro copy are the same function.
    rows = {}
    for f in fns:
        if f.group in ("free", "method"):
            key = (f.group, f.owner, f.name)
            if key not in rows or f.state == "stated":
                rows[key] = f
    owners = {}
    for g, o, n in rows:
        owners.setdefault((g, n), set()).add(o)
    weak = [f for f in rows.values() if f.state != "stated"]
    for f in weak:
        f.shared = len(owners[(f.group, f.name)])
        f.calls = calls.of(f, f.shared) if calls else 0
    weak.sort(key=lambda f: (-f.calls, f.path, f.line))
    lines.append("")
    lines.append(f"public free functions and methods that are not stated (one per owner and name): {len(weak)}")
    for crate in CRATES:
        w = [f for f in weak if f.crate == crate]
        lines.append(f"  {crate}: {len(w)} (none {sum(f.state == 'none' for f in w)}, silent {sum(f.state == 'silent' for f in w)})")
    if calls:
        lines.append("")
        lines.append("most called of them, by `Owner::name(` calls (exact text) and `.name(` calls (any type: an upper")
        lines.append("bound, shared by the owners that define the name). est = qual + dot / shared, which sorts them.")
        lines.append("A text count, not a resolution of types.")
        for f in weak[:top]:
            q = calls.qual.get((f.owner, f.name), 0) if f.group == "method" else 0
            d = calls.dot.get(f.name, 0) if f.group == "method" else 0
            lines.append(
                f"  est {f.calls:>6}  qual {q:>5}  dot {d:>6}  shared {f.shared:<3} "
                f"{(f.owner + '::' if f.owner else '') + f.name:<28} {f.state:<6} {f.path}:{f.line}"
            )
    if listing:
        lines.append("")
        for f in weak:
            lines.append(f"{f.path}:{f.line}\t{f.group}\t{f.state}\t{f.owner}\t{f.name}\t{f.calls}")
    return "\n".join(lines), weak


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", default=os.path.join(ROOT, "rattle", "library"), help="the folder with core, alloc and std")
    ap.add_argument("--calls", nargs="*", default=[], help="folders of programs whose calls are counted")
    ap.add_argument("--top", type=int, default=30)
    ap.add_argument("--list", action="store_true", help="list every function that is not stated")
    ap.add_argument("--json", help="write every function to this file")
    args = ap.parse_args(argv)
    fns = survey(args.root)
    calls = count_calls(args.calls) if args.calls else None
    text, weak = report(fns, calls, args.top, args.list)
    print(text)
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump([x.as_dict() for x in fns], f, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
