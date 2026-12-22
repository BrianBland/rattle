# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""lanes.py: a lane runs when something changed, and a red lane has exactly one issue."""
import json
import sys
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lanes as L  # noqa: E402

SHA = "a" * 40
OTHER = "b" * 40


class Fake:
    """A stand-in for subprocess.run that answers like `gh` and records what it was asked."""

    def __init__(self, green=OTHER, issues=(), fail=()):
        self.green, self.issues, self.fail, self.calls = green, list(issues), set(fail), []

    def __call__(self, cmd, **kw):
        self.calls.append(cmd[1:])
        a = cmd[1:]
        key = a[0] if a[0] != "issue" else "issue " + a[1]
        if key in self.fail:
            return types.SimpleNamespace(returncode=1, stdout="", stderr="boom")
        if a[0] == "api":
            return types.SimpleNamespace(returncode=0, stdout=(self.green or "") + "\n", stderr="")
        if key == "issue list":
            return types.SimpleNamespace(returncode=0, stdout=json.dumps(self.issues), stderr="")
        if key == "issue create":
            return types.SimpleNamespace(returncode=0, stdout="https://github.com/o/r/issues/9\n", stderr="")
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    def verbs(self):
        return [" ".join(c[:2]) if c[0] == "issue" else c[0] for c in self.calls]


class Changed(unittest.TestCase):
    def test_the_commit_of_the_last_green_run_is_not_a_change(self):
        self.assertFalse(L.changed("o/r", "p.yml", SHA, Fake(green=SHA)))

    def test_another_commit_is_a_change(self):
        self.assertTrue(L.changed("o/r", "p.yml", SHA, Fake(green=OTHER)))

    def test_a_lane_that_was_never_green_runs(self):
        self.assertTrue(L.changed("o/r", "p.yml", SHA, Fake(green="")))

    def test_an_answer_that_is_not_a_commit_runs_the_lane(self):
        self.assertTrue(L.changed("o/r", "p.yml", SHA, Fake(green="null")))

    def test_a_failing_question_runs_the_lane(self):
        self.assertTrue(L.changed("o/r", "p.yml", SHA, Fake(green=SHA, fail=["api"])))

    def test_only_runs_on_main_are_asked_for(self):
        f = Fake()
        L.changed("o/r", "p.yml", SHA, f)
        self.assertIn("branch=main", f.calls[0][1])
        self.assertIn("status=success", f.calls[0][1])


class Report(unittest.TestCase):
    def test_red_with_no_issue_opens_exactly_one(self):
        f = Fake()
        self.assertIn("opened", L.report("o/r", "lane is red", "red", "u", SHA, f))
        self.assertEqual(f.verbs().count("issue create"), 1)

    def test_red_with_an_open_issue_comments_and_opens_nothing(self):
        f = Fake(issues=[{"number": 4, "title": "lane is red"}])
        L.report("o/r", "lane is red", "red", "u", SHA, f)
        self.assertEqual(f.verbs().count("issue create"), 0)
        self.assertEqual(f.verbs().count("issue comment"), 1)

    def test_an_issue_with_another_title_is_not_ours(self):
        f = Fake(issues=[{"number": 4, "title": "lane is red, a bit"}])
        L.report("o/r", "lane is red", "red", "u", SHA, f)
        self.assertEqual(f.verbs().count("issue create"), 1)

    def test_green_closes_the_open_issue_and_says_so(self):
        f = Fake(issues=[{"number": 4, "title": "lane is red"}])
        self.assertIn("closed", L.report("o/r", "lane is red", "green", "u", SHA, f))
        self.assertEqual(f.verbs().count("issue close"), 1)

    def test_green_with_no_issue_writes_nothing(self):
        f = Fake()
        L.report("o/r", "lane is red", "green", "u", SHA, f)
        self.assertEqual(f.verbs(), ["issue list"])

    def test_a_failed_listing_is_an_error_not_a_second_issue(self):
        with self.assertRaises(RuntimeError):
            L.report("o/r", "t", "red", "u", SHA, Fake(fail=["issue list"]))

    def test_a_failed_creation_is_an_error(self):
        with self.assertRaises(RuntimeError):
            L.report("o/r", "t", "red", "u", SHA, Fake(fail=["issue create"]))

    def test_the_issue_is_found_by_its_label(self):
        f = Fake()
        L.find_issue("o/r", "t", f)
        self.assertIn(L.LABEL, f.calls[0])


if __name__ == "__main__":
    unittest.main()
