# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""workflow_rules.py: one planted fault for each rule, and the real workflows pass."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import workflow_rules as W  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
SHA = "3d3c42e5aac5ba805825da76410c181273ba90b1"
GOOD = f"""name: t
on:
  pull_request:
permissions: {{}}
concurrency:
  group: t
  cancel-in-progress: true
jobs:
  a:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@{SHA} # v7.0.1
        with:
          persist-credentials: false
      - run: echo hi
"""


def problems(text, name="t.yml"):
    return W.problems(name, text)


class Rules(unittest.TestCase):
    def test_a_clean_workflow_passes(self):
        self.assertEqual(problems(GOOD), [])

    def test_an_action_pinned_to_a_tag_is_refused(self):
        bad = GOOD.replace(f"@{SHA} # v7.0.1", "@v4")
        self.assertTrue(any("not pinned" in p for p in problems(bad)))

    def test_an_action_pinned_to_a_short_commit_is_refused(self):
        self.assertTrue(any("not pinned" in p for p in problems(GOOD.replace(SHA, SHA[:7]))))

    def test_a_pin_with_no_version_comment_is_refused(self):
        self.assertTrue(any("no version comment" in p for p in problems(GOOD.replace(" # v7.0.1", ""))))

    def test_a_local_action_needs_no_pin(self):
        self.assertEqual(problems(GOOD.replace("      - run: echo hi", "      - uses: ./.github/actions/x")), [])

    def test_a_missing_top_level_permissions_is_refused(self):
        self.assertTrue(any("permissions: {}" in p for p in problems(GOOD.replace("permissions: {}\n", ""))))

    def test_read_all_at_the_top_is_refused(self):
        self.assertTrue(any("permissions: {}" in p for p in problems(GOOD.replace("permissions: {}", "permissions: read-all"))))

    def test_a_write_permission_outside_the_allowed_list_is_refused(self):
        bad = GOOD.replace("      contents: read", "      contents: write")
        self.assertTrue(any("write permission contents" in p for p in problems(bad)))
        ok = GOOD.replace("      contents: read", "      security-events: write").replace("pull_request:", "push:")
        self.assertEqual([p for p in problems(ok, "codeql.yml") if "write" in p], [])
        # a workflow that does not exist yet has no write permission to spare; it is added with the workflow
        self.assertTrue(any("write" in p for p in problems(ok, "provenance.yml")))

    def test_pull_request_target_is_refused(self):
        self.assertTrue(any("pull_request_target" in p for p in problems(GOOD.replace("pull_request:", "pull_request_target:"))))

    def test_workflow_run_is_refused(self):
        self.assertTrue(any("workflow_run" in p for p in problems(GOOD.replace("pull_request:", "workflow_run:\n    workflows: [x]"))))

    def test_a_trigger_named_in_a_flow_list_is_seen(self):
        self.assertTrue(any("pull_request_target" in p for p in problems(GOOD.replace("on:\n  pull_request:", "on: [pull_request_target]"))))

    def test_a_secret_in_a_pull_request_workflow_is_refused(self):
        bad = GOOD.replace("      - run: echo hi", "      - run: echo\n        env:\n          K: ${{ secrets.KEY }}")
        self.assertTrue(any("secret" in p for p in problems(bad)))
        self.assertEqual([p for p in problems(bad.replace("pull_request:", "push:")) if "secret" in p], [])

    def test_the_github_token_is_not_a_secret_for_this_rule(self):
        self.assertEqual(problems(GOOD.replace("      - run: echo hi", "      - run: echo ${{ secrets.GITHUB_TOKEN }}")), [])

    def test_a_self_hosted_runner_in_a_pull_request_workflow_is_refused(self):
        self.assertTrue(any("self-hosted" in p for p in problems(GOOD.replace("ubuntu-latest", "self-hosted"))))

    def test_a_job_without_a_time_limit_is_refused(self):
        self.assertTrue(any("no timeout-minutes" in p for p in problems(GOOD.replace("    timeout-minutes: 5\n", ""))))

    def test_a_workflow_without_a_concurrency_group_is_refused(self):
        self.assertTrue(any("concurrency" in p for p in problems(GOOD.replace("concurrency:\n  group: t\n  cancel-in-progress: true\n", ""))))

    def test_a_checkout_that_keeps_the_token_is_refused(self):
        bad = GOOD.replace("        with:\n          persist-credentials: false\n", "")
        self.assertTrue(any("persist-credentials" in p for p in problems(bad)))

    def test_text_a_pull_request_author_chose_must_not_sit_in_a_script(self):
        for expr in ("github.event.pull_request.title", "github.head_ref", "github.event.issue.body"):
            bad = GOOD.replace("echo hi", "echo ${{ " + expr + " }}")
            self.assertTrue(any("env:" in p for p in problems(bad)), expr)

    def test_the_same_text_through_env_is_fine(self):
        ok = GOOD.replace("      - run: echo hi", "      - env:\n          T: ${{ github.event.pull_request.title }}\n        run: echo \"$T\"")
        self.assertEqual(problems(ok), [])

    def test_a_multiline_script_is_read_to_its_end(self):
        bad = GOOD.replace("      - run: echo hi", "      - run: |\n          echo a\n          echo ${{ github.head_ref }}")
        self.assertTrue(any("env:" in p for p in problems(bad)))

    def test_the_real_workflows_pass(self):
        files = sorted((ROOT / ".github/workflows").glob("*.yml"))
        self.assertTrue(files)
        for f in files:
            self.assertEqual(W.problems(f.name, f.read_text(encoding="utf-8")), [], f.name)


if __name__ == "__main__":
    unittest.main()
