# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""`prove` gives a crate the crates that `build` gives it, not only its `deps`: else a method call can find another impl
in the one than in the other, and a crate that is `Proved` is built as another program.

Run: python3 -m unittest test_prove_neighbors -v
"""

import unittest
from pathlib import Path

from test_prove import ProveBase


class Neighbors(ProveBase):
    def neighbors(self, crate, step):
        """The crates whose interface each run of the step `step` of CRATE is given, in order: one list for each run."""
        found = []
        for command, _ in self.exec.calls:
            if command[1] == step and command[command.index("--crate-name") + 1] == crate:
                found.append([Path(command[i + 1]).stem for i, word in enumerate(command) if word == "--interface"])
        return found

    def same(self, crate, step, want):
        """Every run of the step has WANT, and there is one."""
        runs = self.neighbors(crate, step)
        self.assertNotEqual(runs, [], "no %s step of %s" % (step, crate))
        for seen in runs:
            self.assertEqual(seen, want)

    def proved(self, deps_of_lib, deps_of_app):
        pkg = self.package(self.work / "p", {"sift": ("lib", deps_of_lib, {}), "app": ("bin", deps_of_app, {})})
        status, _, err = self.prove(pkg)
        self.assertEqual(status, 0, err)

    def test_a_library_that_names_only_core_sees_core_std_and_alloc_as_in_a_build(self):
        self.proved(["core"], ["sift"])
        for step in ("interface", "theorem"):
            with self.subTest(step=step):
                self.same("sift", step, ["core", "std", "alloc"])

    def test_a_program_sees_core_and_std_and_what_it_names(self):
        self.proved(["core"], ["sift"])
        self.same("app", "interface", ["core", "std", "sift"])

    def test_a_crate_that_names_them_sees_each_once_and_in_the_same_order(self):
        self.proved(["alloc", "std", "core"], ["sift", "std"])
        self.same("sift", "interface", ["core", "std", "alloc"])
        self.same("app", "interface", ["core", "std", "sift"])

    def test_a_crate_that_names_a_crate_of_the_kit_beyond_them_sees_it_after_them(self):
        self.proved(["heap"], ["sift"])
        self.same("sift", "interface", ["core", "std", "alloc", "heap"])


if __name__ == "__main__":
    unittest.main()
