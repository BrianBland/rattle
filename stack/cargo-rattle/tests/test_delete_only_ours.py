# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""`clean` and `prove` delete only what cargo rattle made. A folder that the person names with --target-dir is
theirs: if it holds anything of another kind, nothing is deleted and the command says which entry is not ours.

Run: python3 -m unittest discover -s tests -v
"""

import unittest

import test_prove
from test_build import write


class Only(test_prove.ProveBase):
    def setUp(self):
        super().setUp()
        self.folder = self.package(self.work / "p", {"p": ("bin", ["std"], {})}, name="p")
        self.mine = self.tmp / "mine"
        write(self.mine / "precious.txt", "mine")
        write(self.mine / "sub/p2.txt", "mine too")

    def untouched(self, err):
        self.assertEqual((self.mine / "precious.txt").read_text(), "mine", err)
        self.assertEqual((self.mine / "sub/p2.txt").read_text(), "mine too", err)

    def test_clean_of_a_named_folder_with_a_file_of_the_person_deletes_nothing(self):
        status, out, err = self.run_in(self.folder, "clean", "--target-dir", str(self.mine))
        self.assertEqual(status, 1, out + err)
        self.assertIn("precious.txt", err)
        self.assertNotIn("Traceback", err)
        self.untouched(err)

    def test_clean_of_a_named_folder_with_only_our_entries_still_cleans_it(self):
        (self.mine / "precious.txt").unlink()
        (self.mine / "sub/p2.txt").unlink()
        (self.mine / "sub").rmdir()
        write(self.mine / "debug/.fingerprint/x", "1")
        write(self.mine / "prove/record.json", "{}")
        write(self.mine / "prove.lock", "")
        (self.mine / "release").mkdir()  # an empty folder may go
        status, out, err = self.run_in(self.folder, "clean", "--target-dir", str(self.mine))
        self.assertEqual(status, 0, out + err)
        self.assertFalse((self.mine / "debug").exists())

    def test_a_debug_folder_of_the_person_without_our_sign_is_not_deleted(self):
        for name in ("(only)", "(beside ours)"):
            with self.subTest(name):
                (self.mine / "precious.txt").unlink(missing_ok=True)
                write(self.mine / "debug/mine.txt", "mine")
                if name == "(beside ours)":
                    write(self.mine / "release/.fingerprint/x", "1")
                status, out, err = self.run_in(self.folder, "clean", "--target-dir", str(self.mine))
                self.assertEqual(status, 1, out + err)
                self.assertIn("debug", err)
                self.assertEqual((self.mine / "debug/mine.txt").read_text(), "mine", err)
                self.assertTrue((self.mine / "release/.fingerprint/x").exists() or name == "(only)", err)

    def test_what_every_release_writes_has_the_sign(self):
        """preview 1 to 3 write `.fingerprint` in check, debug and release, and record.json in prove."""
        for name in ("check", "debug", "release"):
            write(self.mine / name / ".fingerprint/a", "1")
            write(self.mine / name / "a", "1")
        write(self.mine / "prove/in/a/x", "1")
        write(self.mine / "prove/crates/a/x", "1")
        (self.mine / "precious.txt").unlink()
        (self.mine / "sub/p2.txt").unlink()
        (self.mine / "sub").rmdir()
        status, out, err = self.run_in(self.folder, "clean", "--target-dir", str(self.mine))
        self.assertEqual(status, 0, out + err)

    def test_clean_release_of_a_named_folder_with_a_release_folder_of_the_person_deletes_nothing(self):
        write(self.mine / "release/precious.txt", "mine")
        status, out, err = self.run_in(self.folder, "clean", "--release", "--target-dir", str(self.mine))
        self.assertEqual(status, 1, out + err)
        self.assertEqual((self.mine / "release/precious.txt").read_text(), "mine", err)

    def test_prove_with_a_prove_folder_of_the_person_deletes_nothing(self):
        write(self.mine / "prove/precious.txt", "mine")
        status, out, err = self.run_in(self.folder, "prove", "--compiler", str(self.compiler),
                                       "--target-dir", str(self.mine))
        self.assertEqual(status, 1, out + err)
        self.assertIn("precious.txt", err)
        self.assertEqual((self.mine / "prove/precious.txt").read_text(), "mine", err)
        self.assertEqual(self.exec.calls, [])


if __name__ == "__main__":
    unittest.main()
