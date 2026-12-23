# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""bazel_select.py: a change reaches the targets it can break, they are cut into even shards, and what does not fit is said."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bazel_select as B  # noqa: E402

GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
FILES = {
    "rattle/MODULE.bazel": "", "rattle/BUILD.bazel": "", "rattle/library/core/BUILD.bazel": "", "rattle/library/core/a.rt": "1",
    "rattle/library/std/BUILD.bazel": "", "rattle/library/std/b.rt": "1", "rattle/compiler/BUILD.bazel": "", "rattle/compiler/c.rt": "1",
    "rattle/tests/x/BUILD.bazel": "", "rattle/tests/x/t.rt": "1",
}
# what each package holds, and which packages depend on it
TESTS = {"library/core": ["//library/core:core_test"], "library/std": ["//library/std:std_test"],
         "tests/x": ["//tests/x:one_test", "//tests/x:two_test"], "compiler": ["//compiler:lemmas_test", "//compiler/syntax:syntax_test"]}
USERS = {"library/core": ["library/std", "tests/x"], "library/std": ["tests/x"]}
PROVED = {"//compiler:lemmas_test"}


def fake_query(expr, cwd, bazel="bazel"):
    if expr.startswith("tests(//compiler:proved)"):
        return set(PROVED), []
    every = {l for ls in TESTS.values() for l in ls}
    if "rdeps" not in expr:
        return every, []
    named = {p for p in TESTS if f"//{p}:*" in expr}
    todo = list(named)
    while todo:
        for u in USERS.get(todo.pop(), []):
            if u not in named:
                named.add(u)
                todo.append(u)
    return {l for p in named for l in TESTS[p]}, []


def repo(changed):
    tmp = tempfile.TemporaryDirectory()
    root = Path(tmp.name)
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    for f, t in FILES.items():
        (root / f).parent.mkdir(parents=True, exist_ok=True)
        (root / f).write_text(t)
    subprocess.run(GIT + ["add", "-A"], cwd=root, check=True)
    subprocess.run(GIT + ["commit", "-qm", "base"], cwd=root, check=True)
    for f in changed:
        (root / f).write_text("2")
    subprocess.run(GIT + ["commit", "-qam", "change", "--allow-empty"], cwd=root, check=True)
    return tmp, root


def selection(changed, **kw):
    tmp, root = repo(changed)
    with tmp:
        return B.select(root, "HEAD~1", "HEAD", query=fake_query, timings={}, **kw)


class Selection(unittest.TestCase):
    def test_a_change_reaches_its_tests_and_those_of_the_packages_built_on_it(self):
        sel = selection(["rattle/library/core/a.rt"])
        self.assertEqual(sorted(l for _, l in sel["tests"]), ["//library/core:core_test", "//library/std:std_test", "//tests/x:one_test", "//tests/x:two_test"])

    def test_a_change_to_a_leaf_reaches_only_its_own_tests(self):
        sel = selection(["rattle/tests/x/t.rt"])
        self.assertEqual(sorted(l for _, l in sel["tests"]), ["//tests/x:one_test", "//tests/x:two_test"])

    def test_the_members_of_the_proved_set_are_proofs_not_tests(self):
        sel = selection(["rattle/compiler/c.rt"])
        self.assertIn(("rattle", "//compiler:lemmas_test"), sel["proofs"])
        self.assertNotIn(("rattle", "//compiler:lemmas_test"), sel["tests"])

    def test_a_change_to_the_compiler_also_builds_the_verdicts(self):
        self.assertIn(("rattle", B.VERDICTS), selection(["rattle/compiler/c.rt"])["proofs"])
        self.assertNotIn(("rattle", B.VERDICTS), selection(["rattle/tests/x/t.rt"])["proofs"])

    def test_a_change_to_a_build_input_selects_everything(self):
        sel = selection(["rattle/MODULE.bazel"])
        self.assertEqual(len(sel["tests"]) + len(sel["proofs"]), 7)

    def test_a_full_run_selects_everything_and_says_why(self):
        tmp, root = repo(["rattle/tests/x/t.rt"])
        with tmp:
            sel = B.select(root, None, "HEAD", everything=True, query=fake_query, timings={})
        self.assertEqual(len(sel["tests"]) + len(sel["proofs"]), 7)
        self.assertIn("full run", sel["reason"])

    def test_a_change_that_no_proof_reads_selects_nothing_and_says_so(self):
        tmp, root = repo([])
        with tmp:
            (root / "docs").mkdir()
            (root / "docs/a.md").write_text("x")
            subprocess.run(GIT + ["add", "-A"], cwd=root, check=True)
            subprocess.run(GIT + ["commit", "-qm", "docs"], cwd=root, check=True)
            sel = B.select(root, "HEAD~1", "HEAD", query=fake_query, timings={})
        self.assertEqual((sel["tests"], sel["proofs"]), ([], []))
        self.assertTrue(any("docs/a.md" in n for n in sel["notes"]))

    def test_a_package_that_does_not_load_is_an_error_not_an_empty_answer(self):
        def broken(expr, cwd, bazel="bazel"):
            raise RuntimeError("bazel query failed: package contains errors")
        tmp, root = repo(["rattle/tests/x/t.rt"])
        with tmp:
            sel = B.select(root, "HEAD~1", "HEAD", query=broken, timings={})
        self.assertTrue(sel["errors"])


class Shards(unittest.TestCase):
    def labels(self, n, ws="rattle"):
        return [(ws, f"//p{i:03}:t") for i in range(n)]

    def test_every_target_lands_in_exactly_one_shard_or_in_the_left_out_list(self):
        items = self.labels(60)
        out, left = B.shard(items, "tests", {"defaults": {"tests": 100.0}}, budget=1000)
        got = [l for s in out for l in s["labels"]] + [l for _, l in left]
        self.assertEqual(sorted(got), sorted(l for _, l in items))
        self.assertEqual(len(got), len(set(got)))

    def test_shards_have_nearly_even_time(self):
        w = {"packages": {"a": 900.0, "b": 100.0}, "defaults": {"tests": 100.0}}
        items = [("rattle", f"//a/{i}:t") for i in range(4)] + [("rattle", f"//b/{i}:t") for i in range(36)]
        out, left = B.shard(items, "tests", w, budget=1000, cap=6)
        self.assertEqual(left, [])
        secs = [s["seconds"] for s in out]
        self.assertLessEqual(max(secs) - min(secs), 900)
        self.assertLessEqual(max(secs), 1000 * 4 / 3)

    def test_what_does_not_fit_is_left_out_and_never_dropped_silently(self):
        items = self.labels(100)
        out, left = B.shard(items, "tests", {"defaults": {"tests": 100.0}}, budget=1000, cap=2)
        self.assertTrue(left)
        self.assertLessEqual(len(out), 2)
        self.assertEqual(len([l for s in out for l in s["labels"]]) + len(left), 100)

    def test_a_target_that_was_never_timed_is_not_free(self):
        self.assertGreater(B.weight("//new/pkg:t", "tests", {}), 0)
        self.assertGreater(B.weight("//new/pkg:t", "proofs", {}), B.weight("//new/pkg:t", "tests", {}))

    def test_the_longest_measured_prefix_wins(self):
        t = {"packages": {"library": 10.0, "library/core": 99.0}}
        self.assertEqual(B.weight("//library/core/inner:t", "tests", t), 99.0)
        self.assertEqual(B.weight("//library/std:t", "tests", t), 10.0)
        self.assertEqual(B.weight("//librarian:t", "tests", t), B.DEFAULT_SECONDS["tests"])

    def test_a_workspace_never_shares_a_shard_with_another(self):
        items = self.labels(3) + self.labels(3, "stack/http")
        out, _ = B.shard(items, "proofs", {}, budget=10**6)
        self.assertEqual(sorted({s["ws"] for s in out}), ["rattle", "stack/http"])

    def test_the_matrix_has_at_least_one_entry_per_kind(self):
        sh = B.split({"tests": [], "proofs": [], "notes": [], "errors": [], "reason": "", "full": {}}, {})
        for kind in ("tests", "proofs"):
            self.assertEqual(B.matrix(sh, kind), {"include": [{"index": 1, "of": 1}]})

    def test_the_summary_names_what_was_left_out(self):
        sh = B.split({"tests": self.labels(40), "proofs": [], "notes": [], "errors": [], "reason": "", "full": {}},
                     {"defaults": {"tests": 3600.0}})
        self.assertIn("NOT RUN here", B.render(sh))


class Timings(unittest.TestCase):
    def test_the_timings_file_in_the_repository_is_valid_and_has_no_free_target(self):
        t = B.load_timings()
        self.assertGreater(t["defaults"]["tests"], 0)
        self.assertGreater(t["defaults"]["proofs"], 0)
        for prefix, sec in t["packages"].items():
            self.assertFalse(prefix.startswith("/") or prefix.startswith("//"), prefix)
            self.assertGreater(sec, 0, prefix)


class Run(unittest.TestCase):
    def test_a_shard_runs_its_targets_in_its_workspace_with_bazel_test(self):
        calls = []
        sh = {"tests": [{"ws": "rattle", "labels": ["//a:b"], "seconds": 5}], "proofs": []}
        with tempfile.TemporaryDirectory() as t:
            (Path(t) / "rattle").mkdir()
            (Path(t) / "rattle" / "MODULE.bazel.lock").write_text("{}", encoding="utf-8")
            rc = B.run_shard(sh, "tests", 1, t, runner=lambda cmd, cwd: calls.append((cmd, cwd)) or 0)
        self.assertEqual(rc, 0)
        cmd, cwd = calls[0]
        self.assertEqual(cmd[:2], ["bazel", "test"])
        self.assertTrue(str(cwd).endswith("rattle"))
        self.assertIn("--lockfile_mode=error", cmd)

    def test_a_workspace_without_tests_is_built_not_tested(self):
        calls = []
        sh = {"proofs": [{"ws": "stack/http", "labels": ["//a:b"], "seconds": 5}], "tests": []}
        with tempfile.TemporaryDirectory() as t:
            B.run_shard(sh, "proofs", 1, t, runner=lambda cmd, cwd: calls.append(cmd) or 0)
        self.assertEqual(calls[0][:2], ["bazel", "build"])
        self.assertNotIn("--test_output=errors", calls[0])

    def test_the_build_of_a_library_workspace_really_builds(self):
        """`--nobuild` would load and analyze and prove nothing, and stay green."""
        calls = []
        sh = {"proofs": [{"ws": "stack/crypto", "labels": ["//a:b"], "seconds": 5}], "tests": []}
        with tempfile.TemporaryDirectory() as t:
            B.run_shard(sh, "proofs", 1, t, runner=lambda cmd, cwd: calls.append(cmd) or 0)
        for flag in ("--nobuild", "--nobuild_runfile_links", "--check_up_to_date"):
            self.assertNotIn(flag, calls[0])
        for flag in B.BUILD_FLAGS + B.BAZEL_FLAGS + B.TEST_FLAGS:
            self.assertNotIn("nobuild", flag)

    def test_a_status_that_is_not_zero_is_the_shards_status_in_every_workspace(self):
        sh = {"proofs": [{"ws": "stack/http", "labels": ["//a:b"], "seconds": 5}], "tests": []}
        with tempfile.TemporaryDirectory() as t:
            self.assertEqual(B.run_shard(sh, "proofs", 1, t, runner=lambda cmd, cwd: 4), 4)

    def test_a_workspace_without_a_lock_file_updates_it_instead_of_stopping(self):
        with tempfile.TemporaryDirectory() as t:
            self.assertEqual(B.lockfile_flag(t), "--lockfile_mode=update")
            (Path(t) / "MODULE.bazel.lock").write_text("{}", encoding="utf-8")
            self.assertEqual(B.lockfile_flag(t), "--lockfile_mode=error")

    def test_bazels_failure_is_the_shards_failure(self):
        sh = {"tests": [{"ws": "rattle", "labels": ["//a:b"], "seconds": 5}], "proofs": []}
        with tempfile.TemporaryDirectory() as t:
            self.assertEqual(B.run_shard(sh, "tests", 1, t, runner=lambda cmd, cwd: 3), 3)

    def test_a_package_at_a_time_and_a_clean_when_the_disk_runs_low(self):
        calls = []
        sh = {"proofs": [{"ws": "rattle", "labels": ["//a:x", "//a:y", "//b:z"], "seconds": 5}], "tests": []}
        with tempfile.TemporaryDirectory() as t:
            rc = B.run_shard(sh, "proofs", 1, t, runner=lambda cmd, cwd: calls.append(cmd[1]) or 0, free=lambda p: 2.0)
        self.assertEqual(rc, 0)
        self.assertEqual(calls, ["test", "clean", "test", "clean"])

    def test_no_clean_while_the_disk_is_roomy_and_a_failure_does_not_stop_the_next_package(self):
        calls = []
        sh = {"proofs": [{"ws": "rattle", "labels": ["//a:x", "//b:z"], "seconds": 5}], "tests": []}
        with tempfile.TemporaryDirectory() as t:
            rc = B.run_shard(sh, "proofs", 1, t, runner=lambda cmd, cwd: calls.append(cmd[1]) or (3 if len(calls) == 1 else 0), free=lambda p: 20.0)
        self.assertEqual(rc, 3)
        self.assertEqual(calls, ["test", "test"])

    def test_with_plenty_of_disk_a_shard_is_one_call(self):
        calls = []
        sh = {"proofs": [{"ws": "rattle", "labels": ["//a:x", "//b:z"], "seconds": 5}], "tests": []}
        with tempfile.TemporaryDirectory() as t:
            B.run_shard(sh, "proofs", 1, t, runner=lambda cmd, cwd: calls.append(cmd[1]) or 0, free=lambda p: 100.0)
        self.assertEqual(calls, ["test"])

    def test_an_empty_shard_says_so_and_succeeds_without_calling_bazel(self):
        def never(cmd, cwd):
            raise AssertionError("bazel was called")
        self.assertEqual(B.run_shard({"tests": [], "proofs": []}, "tests", 1, ".", runner=never), 0)

    def test_a_change_that_reaches_only_proofs_or_only_tests_still_gives_both_jobs_an_answer(self):
        """Both jobs always start (the matrix has one entry): the kind without targets passes by saying so, the other runs."""
        for have, empty in (("proofs", "tests"), ("tests", "proofs")):
            sel = {"tests": [], "proofs": [], "notes": [], "errors": [], "reason": "", "full": {}}
            sel[have] = [("rattle", f"//p{i}:t") for i in range(3)]
            sh = B.split(sel, {})
            for kind in ("tests", "proofs"):
                self.assertEqual(B.matrix(sh, kind), {"include": [{"index": 1, "of": 1}]}, kind)
            calls = []
            with tempfile.TemporaryDirectory() as t:
                self.assertEqual(B.run_shard(sh, empty, 1, t, runner=lambda c, cwd: calls.append(c) or 1, free=lambda p: 100.0), 0)
                self.assertEqual(calls, [], f"no {empty} target: bazel must not be called")
                B.run_shard(sh, have, 1, t, runner=lambda c, cwd: calls.append(c) or 0, free=lambda p: 100.0)
                self.assertTrue(calls, f"the {have} must run")

    def test_a_shard_that_the_file_does_not_have_is_a_failure(self):
        sh = {"tests": [{"ws": "rattle", "labels": ["//a:b"], "seconds": 5}], "proofs": []}
        self.assertEqual(B.run_shard(sh, "tests", 2, ".", runner=lambda c, cwd: 0), 1)


if __name__ == "__main__":
    unittest.main()
