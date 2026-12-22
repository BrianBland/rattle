# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Checks a library of AnTT as core text, module by module, with a kernel and with antt-core, and compares.

    python3 tools/library.py KERNEL [--texts FOLDER] [--print-only] [ROOT]

ROOT is a folder of projects, `antt/lib` if it is left out. Each module is printed by `antt print` into FOLDER, with nothing of what it rests on.
antt-core has the names under `Prim` built in, and this kernel does not: it gets them as one more file, which holds the declarations that
`antt print --standalone` prints for them. Then each of the two reads all modules in one run, the ones that others rest on first.
"""

import argparse
import collections
import json
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import fixtures as f

NATIVES = "nat,char,string"
AXIOMS = "Prim.Axiom.lem,Prim.Axiom.ac"
QUOTED = re.compile(r'"([^"\\\n ]+)"')
START = re.compile(r'(?m)^(?=[^\s-])')
REFUSED = ("reject", "unsupported", "limit")


def antt(*arguments):
    done = subprocess.run([str(f.TOOLS / "antt"), "print", "--allow-native-ext", NATIVES, *arguments], capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, (arguments, done.stderr[-400:])
    return done.stdout


def modules_of(root):
    """The file of each module, by its name."""
    out = {}
    for path in sorted(root.rglob("*.antt")):
        project = next(p for p in path.parents if (p / "antt-project.json").exists())
        parts = path.relative_to(project).with_suffix("").parts
        parts = parts[1:] if parts[0] == "src" else parts
        out[".".join([json.loads((project / "antt-project.json").read_text())["name"], *parts])] = path
    return out


def blocks_of(text):
    """The declarations of a core text by name, a signature with its definition."""
    out = {}
    for block in START.split(text):
        found = QUOTED.search(block.split("\n", 1)[0])
        if found:
            out[found[1]] = out.get(found[1], "") + block
    return out


def prelude(modules, texts):
    """The declarations under `Prim` that the texts name, with those that they rest on. A few modules' prints have all."""
    have = {}
    given = {"Prim.Fiber", "Prim.IsContr", "Prim.Equiv"}
    for module, path in modules.items():
        # (a constructor's name is found in its declaration)
        known = " ".join(have.values())
        missing = {x for x in QUOTED.findall(texts[module]) if x.startswith("Prim.") and x not in given and f'"{x}"' not in known}
        if missing:
            for x, block in blocks_of(antt("--standalone", str(path))).items():
                if x.startswith("Prim."):
                    have.setdefault(x, block)
    return "".join(have.values())


def in_order(modules, texts):
    out, seen = [], set()

    def visit(module):
        if module in seen:
            return
        seen.add(module)
        for x in sorted(set(QUOTED.findall(texts[module]))):
            while "." in x:
                x = x.rsplit(".", 1)[0]
                if x in modules:
                    visit(x)
                    break
        out.append(module)

    sys.setrecursionlimit(100000)
    for module in modules:
        visit(module)
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("kernel")
    parser.add_argument("root", nargs="?", default=str(f.ANTT_ROOT / "lib"))
    parser.add_argument("--texts", metavar="FOLDER")
    parser.add_argument("--print-only", action="store_true")
    args = parser.parse_args()
    folder = Path(args.texts or tempfile.mkdtemp(prefix="library-", dir=f.SCRATCH))
    folder.mkdir(exist_ok=True)

    modules = modules_of(Path(args.root))
    with ThreadPoolExecutor(f.JOBS) as pool:
        texts = dict(zip(modules, pool.map(lambda path: antt(str(path)), modules.values())))
    (folder / "Prim.core.antt").write_text(prelude(modules, texts), encoding="utf-8")
    files = []
    for module in in_order(modules, texts):
        files.append(folder / f"{module}.core.antt")
        files[-1].write_text(texts[module], encoding="utf-8")
    (folder / "order").write_text("\n".join(str(p) for p in files) + "\n")
    print(f"{len(files)} modules, {sum(p.stat().st_size for p in files) >> 20} MB")
    if args.print_only:
        return 0

    flags = ["--allow-axioms", AXIOMS, "--allow-native-ext"]
    start = time.monotonic()
    core = subprocess.run([str(f.TOOLS / "antt-core"), "--kernel", "new", *flags, "nat,list,char,string", *map(str, files)], capture_output=True, text=True)
    items = re.search(r"^checked: (\d+) items", core.stdout, re.M)
    print(f"antt-core: status {core.returncode}, {items[1] if items else 'no'} items, {time.monotonic() - start:.1f} s")
    start = time.monotonic()
    ours = subprocess.run([args.kernel, *flags, NATIVES, "--library", str(folder / "Prim.core.antt"), *map(str, files)], capture_output=True, text=True)
    causes, accepted = collections.Counter(), 0
    for line in ours.stdout.splitlines():
        if line.startswith("accept /"):
            pass
        elif line.startswith("  "):
            causes[" ".join(line.split()[:2])] += 1
            print(line)
        accepted += line.startswith("accept ") and ": " in line
    print(ours.stdout.splitlines()[-1] if ours.stdout else ours.stderr[-300:])
    print(f"kernel: status {ours.returncode}, modules accepted {accepted - 1} of {len(files)}, {time.monotonic() - start:.1f} s")
    for cause, n in causes.most_common():
        print(f"  {n:6} {cause}")
    # antt-core accepts all, so a `reject` is a wrong no; where it refuses one, nothing here says which
    return 1 if core.returncode != 0 or any(c.startswith("reject") for c in causes) else 0


if __name__ == "__main__":
    sys.exit(main())
