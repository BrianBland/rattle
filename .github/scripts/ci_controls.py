#!/usr/bin/env python3
"""Negative controls for the CI automation: plant a bug, require its one test to fail.

    python3 -B .github/scripts/ci_controls.py           # run every control
    python3 -B .github/scripts/ci_controls.py --list    # name them

Each control is (file under .github/, exact text, replacement, test module,
the one test that must fail, or a tuple of the tests that must all fail when
one bug breaks a rule several tests guard). The text must occur exactly once, so a control
whose context moved is an error, never a silent pass. The bug is planted in a
copy of .github/ in a temporary folder; the test module runs there, and the
control is caught only when exactly the named tests fail and nothing errors.
Any other result (no failure, another test failing, an import error, a crash)
fails this script. Each bug is a plausible regression, never a raise or a
deleted body.

This is the negative-control harness of the REDTEST-CHECKLIST.yaml check
`ci-queue`; the ci workflow runs it.
"""

import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from project_dir import PROJECT  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[2]


CONTROLS = [
    # Executables pass up to the huge-file limit, so a 56 MB build output slips in.
    ("scripts/tracked_binaries.py", "if what and size > EXECUTABLE:", "if what and size > LARGEST:",
     "test_tracked_binaries", ("test_a_large_executable_is_refused", "test_a_staged_build_output_fails_and_is_named",
                                "test_one_git_process_reads_every_large_file")),
    # Only direct dependents count, so a change two crates down skips controls it can break.
    ("scripts/stack_scope.py", "if folder not in reach and deps & reach:", "if folder not in reach and deps & changed:",
     "test_stack_scope", ("test_a_crate_change_reaches_every_crate_built_on_it", "test_parts_follow_the_number_of_controls")),
    # A cfg(windows) change no longer counts, so a pull request that can break Windows skips the lane.
    ("scripts/platform_lanes.py", "(windows|unix|target_os", "(unix|target_os",
     "test_platform_lanes", "test_a_changed_line_that_names_a_platform_builds"),
    # A rule with no check slips through: only refs that are listed get looked at.
    ("scripts/floor_docs.py", "        for k in sorted(body - set(enforcement)):\n", "        for k in sorted(set()):\n",
     "test_floor_docs", "test_a_rule_with_no_check_is_refused"),
    # A required document that is missing passes.
    ("scripts/floor_docs.py", "            problems.append(f\"{name}.yaml: missing, and every checkout holds it\")\n",
     "            pass\n",
     "test_floor_docs", "test_a_missing_required_document_is_refused"),
    # Any `document:` line passes, even one naming another document.
    ("scripts/floor_docs.py", 'rf"^document: {re.escape(name)}$"', 'r"^document: "',
     "test_floor_docs", "test_a_required_document_that_names_another_is_refused"),
    # A ref that names a missing file is taken on trust.
    ("scripts/floor_docs.py", "                p = resolve(r, root)\n", "                p = None if r else resolve(r, root)\n",
     "test_floor_docs", "test_a_ref_that_does_not_resolve_is_refused"),
    ("scripts/floor_docs.py", 'for n in sorted(real - listed)]', 'for n in sorted(set())]',
     "test_floor_docs", "test_a_check_script_missing_from_the_list_is_refused"),
    ("scripts/floor_docs.py", "for n in sorted(listed - real)]", "for n in sorted(set())]",
     "test_floor_docs", "test_a_listed_script_that_is_gone_is_refused"),
]


def apply(base, rel, old, new):
    path = base / ".github" / rel
    text = path.read_text()
    if text.count(old) != 1:
        raise SystemExit(f"ci-controls: the text of a control on {rel} occurs {text.count(old)} times, not once; repair the control")
    path.write_text(text.replace(old, new, 1))


RESULT = re.compile(r"^(FAIL|ERROR): (\w+) \(", re.M)


def run(control):
    rel, old, new, module, test = control
    with tempfile.TemporaryDirectory(prefix="ci-controls-") as tmp:
        base = pathlib.Path(tmp)
        shutil.copytree(ROOT / ".github", base / ".github",
                        ignore=shutil.ignore_patterns("__pycache__"))
        (base / PROJECT).mkdir(parents=True)
        (base / "stack").mkdir()
        for name in ("test.sh", "controls.py"):  # stack_scope.py reads both
            shutil.copy2(ROOT / "stack" / name, base / "stack" / name)
        apply(base, rel, old, new)
        out = subprocess.run(
            [sys.executable, "-B", "-m", "unittest", module],
            cwd=base / ".github" / "scripts", capture_output=True, text=True, timeout=600,
        )
    found = RESULT.findall(out.stderr)
    fails = {name for what, name in found if what == "FAIL"}
    errors = {name for what, name in found if what == "ERROR"}
    if out.returncode != 0 and not found:
        errors = {"(the module did not run: " + (out.stderr.strip().splitlines() or ["?"])[-1] + ")"}
    return fails, errors


def names(test):
    return "+".join(test) if isinstance(test, tuple) else test


def main(argv):
    if "--list" in argv:
        for rel, _, _, module, test in CONTROLS:
            print(f"{rel}: {module}.{names(test)}")
        return 0
    bad = 0
    for control in CONTROLS:
        rel, _, _, module, test = control
        fails, errors = run(control)
        want = set(test) if isinstance(test, tuple) else {test}
        if fails == want and not errors:
            print(f"caught  {module}.{names(test)}")
            continue
        bad += 1
        why = "no test failed" if not fails and not errors else \
            f"failed {sorted(fails)}, errored {sorted(errors)}"
        print(f"MISSED  {module}.{names(test)} ({rel}): {why}")
    print(f"ci-controls: {len(CONTROLS) - bad} of {len(CONTROLS)} caught")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
