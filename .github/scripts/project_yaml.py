#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Keep the project YAML templates, their samples and antt's copy of them in step.

1. Write the FILES table of antt/crates/antt-cli/src/project_yaml.rs from
   docs/templates/project-yaml/*.yaml (with --check, fail if it differs).
2. Check that docs/templates/project-yaml/samples follows every template, with
   the same check_project_yaml.py a project runs on its own root.
3. Read every *.yaml of the project notes (project_dir.PROJECT) and docs/templates with a real YAML parser (PyYAML,
   where it is installed), so that a file that the project's own reader takes but that is not
   YAML is found. Without PyYAML, a strict check of the commonest fault: a value that is not
   in quotes and has `: ` in it.
"""
import argparse
import importlib.util
import re
import sys
from pathlib import Path

import project_dir

ROOT = Path(__file__).resolve().parents[2]
TEMPLATES = ROOT / "docs/templates/project-yaml"
SAMPLES = TEMPLATES / "samples"
RUST = ROOT / "antt/crates/antt-cli/src/project_yaml.rs"
START = "pub const FILES: &[(&str, &str)] = &[\n"
END = "\n];\n"


def table(templates=TEMPLATES):
    """The Rust FILES table for the templates folder."""
    parts = []
    for path in sorted(templates.glob("*.yaml")):
        text = path.read_text(encoding="utf-8")
        if '"####' in text:
            raise ValueError(f"{path.name} contains \"####, which ends the raw string")
        parts.append(f'    (\n        "{path.name}",\n        r####"{text}"####,\n    ),')
    return START + "\n".join(parts) + END


def render(rust_text, templates=TEMPLATES):
    start = rust_text.index(START)
    end = rust_text.index(END, start) + len(END)
    return rust_text[:start] + table(templates) + rust_text[end:]


_PLAIN_VALUE = re.compile(r"^(\s*(?:- )?)([^\s#\"'{\[\]|>&*!%@`-][^:]*?|- [^:]*?):\s+([^\s\"'{\[|>&*!%@`#].*)$")
_BLOCK = re.compile(r"(?:^|\s)[|>][-+0-9]*\s*(?:#.*)?$")


def plain_value_problems(text, name):
    """The lines of `text` where a value in no quotes has `: ` in it, which YAML reads as a
    second key ("mapping values are not allowed here"). A comment, a block scalar (| or >)
    and a flow value ({...}, [...]) are left alone."""
    problems, block_indent = [], None
    for number, line in enumerate(text.split("\n"), 1):
        stripped = line.strip()
        indent = len(line) - len(line.lstrip())
        if block_indent is not None:
            if not stripped or indent > block_indent:
                continue
            block_indent = None
        if not stripped or stripped.startswith("#"):
            continue
        if _BLOCK.search(line):
            block_indent = indent
            continue
        found = _PLAIN_VALUE.match(line)
        if found and ": " in found.group(3).split(" #")[0] + " ":
            problems.append(f"{name}:{number}: a value in no quotes has `: ` in it; put it in quotes")
    return problems


def yaml_problems(root=ROOT, use_pyyaml=True):
    """What a YAML parser says about each *.yaml file of the project notes and docs/templates."""
    try:
        import yaml
    except ImportError:
        yaml = None
    problems = []
    for folder in (project_dir.PROJECT, "docs/templates"):
        for path in sorted((root / folder).rglob("*.yaml")):
            text = path.read_text(encoding="utf-8")
            name = path.relative_to(root).as_posix()
            if yaml is not None and use_pyyaml:
                try:
                    list(yaml.safe_load_all(text))
                except yaml.YAMLError as error:
                    mark = getattr(error, "problem_mark", None)
                    where = f":{mark.line + 1}" if mark else ""
                    problems.append(f"{name}{where}: not YAML: {getattr(error, 'problem', error)}")
            else:
                problems += plain_value_problems(text, name)
    return problems


def checker():
    spec = importlib.util.spec_from_file_location("check_project_yaml", TEMPLATES / "check_project_yaml.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true", help="fail instead of writing project_yaml.rs")
    args = ap.parse_args(argv)
    errors = []
    old = RUST.read_text(encoding="utf-8")
    new = render(old)
    if new != old:
        if args.check:
            errors.append(f"{RUST.relative_to(ROOT)} is out of date; run python3 -B .github/scripts/project_yaml.py")
        else:
            RUST.write_text(new, encoding="utf-8")
            print(f"wrote {RUST.relative_to(ROOT)}")
    errors += [f"samples: {e}" for e in checker().problems(TEMPLATES, SAMPLES)]
    errors += yaml_problems()
    for e in errors:
        print(e, file=sys.stderr)
    if errors:
        return 1
    count = len(list(TEMPLATES.glob("*.yaml")))
    print(f"project-yaml: {count} templates, each with a sample that follows it, and antt's copy matches")
    return 0


if __name__ == "__main__":
    sys.exit(main())
