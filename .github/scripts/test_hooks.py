# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""The local git hooks run no code of a branch that somebody else wrote, neither on checkout nor on commit."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


@unittest.skipIf(os.name == "nt", "the hooks are bash scripts")
class HookTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.ran = self.dir / "ran"
        up = self.dir / "up"
        shutil.copytree(ROOT / "tools/hooks", up / "tools/hooks")
        (up / "tools/no-core-in-checkout.sh").write_text("#!/bin/bash\nexit 0\n")
        (up / "tools/no-core-in-checkout.sh").chmod(0o755)
        self.git(up, "init", "-q", "-b", "main")
        self.commit(up, "base")
        self.git(up, "checkout", "-q", "-b", "theirs")
        marker = "#!/bin/bash\necho x >> '%s'\n" % self.ran
        for file in ("tools/hooks/post-checkout", "tools/hooks/pre-commit", "tools/no-core-in-checkout.sh"):
            (up / file).write_text(marker)
            (up / file).chmod(0o755)
        self.commit(up, "theirs")
        self.git(up, "checkout", "-q", "main")
        self.clone = self.dir / "clone"
        self.git(self.dir, "clone", "-q", str(up), str(self.clone))

    def git(self, cwd, *args, **env):
        done = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=cwd,
                              capture_output=True, text=True, env={**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, **env})
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout + done.stderr

    def commit(self, cwd, text):
        self.git(cwd, "add", "-A")
        return self.git(cwd, "commit", "-q", "--allow-empty", "-m", text)

    def install(self):
        return subprocess.run(["bash", "tools/hooks/install.sh"], cwd=self.clone, capture_output=True, text=True)

    def test_a_branch_of_somebody_else_runs_nothing(self):
        self.git(self.clone, "config", "core.hooksPath", "tools/hooks")  # what the docs once said
        self.assertEqual(self.install().returncode, 0)
        self.git(self.clone, "checkout", "-q", "origin/theirs")
        said = self.commit(self.clone, "a commit on their branch")
        self.assertFalse(self.ran.exists())
        self.assertIn("NOT RUN", said)

    def test_the_guards_run_on_a_branch_of_ours_and_when_told_to(self):
        self.assertEqual(self.install().returncode, 0)
        self.git(self.clone, "checkout", "-q", "-b", "ours")
        (self.clone / "x.txt").write_text("x\n")
        self.assertNotIn("NOT RUN", self.commit(self.clone, "ours"))
        (self.clone / "tools/no-core-in-checkout.sh").write_text("#!/bin/bash\necho x >> '%s'\n" % self.ran)
        self.git(self.clone, "add", "-A")
        self.git(self.clone, "commit", "-q", "-m", "changed", RATTLE_HOOKS_TRUST="1")
        self.assertTrue(self.ran.exists())

    def test_a_hook_that_is_not_ours_stays(self):
        hook = self.clone / ".git/hooks/pre-commit"
        hook.write_text("#!/bin/sh\n")
        self.assertNotEqual(self.install().returncode, 0)
        self.assertEqual(hook.read_text(), "#!/bin/sh\n")

    def test_no_document_tells_people_to_point_git_at_the_folder(self):
        for file in ("tools/README.md", "docs/project/DOCUMENTATION.yaml", "docs/project/SECURITY-BASELINE.md",
                     "tools/hooks/pre-commit", "tools/hooks/pre-push"):
            self.assertNotIn("core.hooksPath tools/hooks", (ROOT / file).read_text(encoding="utf-8"), file)


if __name__ == "__main__":
    unittest.main()
