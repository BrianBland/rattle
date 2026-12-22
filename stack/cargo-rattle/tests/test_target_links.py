# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""A link on the path of the target folder: `target` of a cloned project can lead to a folder of yours, and a
command that writes or deletes below it must not do that there. `build`, `check`, `run`, `prove`, `bench` and
`fuzz` refuse; `clean` removes the link and never what it leads to. `test` and `install` have no target folder:
they build with Bazel in the folder you name (`install` copies one file into ROOT/bin).

A symbolic link on Linux (and wherever the system allows one), a junction on Windows.

Run: python3 -m unittest discover -s tests -v
"""

import os
import subprocess
import unittest
from pathlib import Path
from unittest import mock

import test_bench
import test_fuzz
import test_prove
from test_build import write
from test_cargo_rattle import cargo_rattle


def make_link(link, to):
    """A link at `link` that leads to the folder `to`, or None when this system does not allow it."""
    if os.name == "nt":  # a junction needs no right
        done = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(to)], capture_output=True)
        return done.returncode == 0
    try:
        os.symlink(to, link, target_is_directory=True)
    except OSError:
        return False
    return True


class Links(test_prove.ProveBase):
    def setUp(self):
        super().setUp()
        self.folder = self.package(self.work / "p", {"p": ("bin", ["std"], {})}, name="p")
        self.victim = self.tmp / "victim"
        write(self.victim / "keep.txt", "mine")
        write(self.victim / "prove/keep.txt", "mine too")

    def link_target(self):
        if not make_link(self.folder / "target", self.victim):
            self.skipTest("this system does not allow a link here")

    def untouched(self, err):
        self.assertEqual((self.victim / "keep.txt").read_text(), "mine", err)
        self.assertEqual((self.victim / "prove/keep.txt").read_text(), "mine too", err)
        self.assertEqual(sorted(p.name for p in self.victim.iterdir()), ["keep.txt", "prove"], err)

    def refused(self, *argv):
        self.link_target()
        status, out, err = self.run_in(self.folder, *argv, "--compiler", str(self.compiler))
        self.assertEqual(status, 1, out + err)
        self.assertIn("is a link", err)
        self.assertIn("--target-dir", err)
        self.assertNotIn("Traceback", err)
        self.assertEqual(self.fake.calls, [])
        self.assertEqual(self.exec.calls, [])
        self.untouched(err)

    def test_build_refuses_a_target_that_is_a_link(self):
        self.refused("build")

    def test_check_refuses_a_target_that_is_a_link(self):
        self.refused("check")

    def test_prove_refuses_a_target_that_is_a_link_and_deletes_nothing_behind_it(self):
        self.refused("prove")

    def test_a_folder_named_with_target_dir_is_the_persons_choice(self):
        self.link_target()
        status, _, err = self.run_in(self.folder, "build", "--compiler", str(self.compiler),
                                     "--target-dir", str(self.tmp / "own"))
        self.assertEqual(status, 0, err)  # a folder that the person names is their choice
        self.untouched(err)

    def test_clean_removes_the_link_and_never_what_it_leads_to(self):
        self.link_target()
        status, _, err = self.run_in(self.folder, "clean")
        self.assertEqual(status, 0, err)
        self.assertFalse((self.folder / "target").exists())
        self.untouched(err)

    def test_clean_of_release_removes_the_link_below_target(self):
        (self.folder / "target").mkdir()
        if not make_link(self.folder / "target" / "release", self.victim):
            self.skipTest("this system does not allow a link here")
        status, _, err = self.run_in(self.folder, "clean", "--release")
        self.assertEqual(status, 0, err)
        self.assertFalse((self.folder / "target" / "release").exists())
        self.untouched(err)

    def test_test_and_install_have_no_target_folder(self):
        """Neither goes through `target_dir`, and Bazel keeps what they write outside `target`."""
        self.link_target()
        with mock.patch.object(cargo_rattle, "target_dir", side_effect=AssertionError("it used target")):
            status, _, err = self.run_in(self.folder, "install", "--list", "--root", str(self.tmp / "root"))
            self.assertEqual(status, 0, err)
            status, _, err = self.run_in(self.folder, "test")  # stops at the missing MODULE.bazel
            self.assertNotIn("it used target", err)
        self.untouched(err)

    def test_a_link_deeper_than_target_is_refused_by_the_check_itself(self):
        (self.folder / "target").mkdir()
        if not make_link(self.folder / "target" / "deeper", self.victim):
            self.skipTest("this system does not allow a link here")
        with self.assertRaises(SystemExit):
            cargo_rattle.refuse_links(self.folder, self.folder / "target" / "deeper" / "x")
        cargo_rattle.refuse_links(self.folder, self.folder / "target")  # what is above it is fine

    def test_a_link_above_the_project_is_the_users_own_and_is_not_refused(self):
        cargo_rattle.refuse_links(self.folder, self.folder / "target")


class _Written:
    """`bench` and `fuzz` write below target/ too."""

    def victim_link(self):
        self.victim = self.package.parent / "victim"
        write(self.victim / "keep.txt", "mine")
        if not make_link(self.package / "target", self.victim):
            self.skipTest("this system does not allow a link here")

    def check(self, result):
        status, out, err = result
        self.assertEqual(status, 1, out + err)
        self.assertIn("is a link", err)
        self.assertEqual([p.name for p in self.victim.iterdir()], ["keep.txt"])


@unittest.skipIf(os.name == "nt", "the stand-in for the compiler is a shell script")
class BenchLinks(_Written, unittest.TestCase):
    setUp = test_bench.Running.setUp
    benches = test_bench.Running.benches
    bench = test_bench.Running.bench

    def test_bench_refuses_a_target_that_is_a_link(self):
        self.benches(fib="fn main() {}\n")
        self.victim_link()
        self.check(self.bench("--sample-size", "10"))


@unittest.skipIf(os.name == "nt", "the stand-in for the compiler is a shell script")
class FuzzLinks(_Written, unittest.TestCase):
    setUp = test_fuzz.Running.setUp
    targets = test_fuzz.Running.targets
    fuzz = test_fuzz.Running.fuzz

    def test_fuzz_refuses_a_target_that_is_a_link(self):
        self.targets(magic="")
        self.victim_link()
        self.check(self.fuzz("run", "magic", "--runs", "3"))


if __name__ == "__main__":
    unittest.main()
