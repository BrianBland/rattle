# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Tests for commands that write in a project's folder: a link in it, or a name in its manifest that is
a path, does not lead a write out of the folder, and `pack` takes nothing from outside of it.

Run: python3 -m unittest discover -s tests -v
"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_cargo_rattle import _cwd, cargo_rattle, run_cargo_rattle
from test_vendor import make_archive


@unittest.skipIf(os.name == "nt", "making a link needs a privilege on Windows")
class ProjectLinkTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.prog, self.away = self.dir / "prog", self.dir / "away"
        (self.prog / "src").mkdir(parents=True)
        self.away.mkdir()
        self.victim = self.away / "victim"
        self.victim.write_text('{"packages": {}}')
        (self.prog / "src/lib.rt").write_text("pub fn f() {}\n")
        self.archive, self.digest = make_archive(self.dir, "tiny", "0.1.0")
        self.manifest({"name": "app", "version": "0.1.0", "crates": {"app": {"path": "."}}})

    def manifest(self, data):
        (self.prog / "Rattle.json").write_text(json.dumps(data))

    def entry(self, url=None):
        return {"version": "0.1.0", "url": url or self.archive.as_uri(), "sha256": self.digest}

    def refused(self, *argv, says="link"):
        with _cwd(self.prog):
            code, out, err = run_cargo_rattle(*argv)
        self.assertEqual(self.victim.read_text(), '{"packages": {}}', argv)
        self.assertEqual([p.name for p in self.away.iterdir()], ["victim"], argv)
        self.assertNotEqual(code, 0, argv)
        self.assertIn(says, err + str(code))

    def accepted(self, *argv):
        with _cwd(self.prog):
            code, _, err = run_cargo_rattle(*argv)
        self.assertEqual(code, 0, err)

    def test_the_manifest_and_the_lock_are_not_written_through_a_link(self):
        (self.prog / "Rattle.lock.json").symlink_to(self.victim)
        self.refused("lock")
        (self.prog / "Rattle.lock.json").unlink()
        self.accepted("lock")
        (self.prog / "Rattle.json").unlink()
        (self.prog / "Rattle.json").symlink_to(self.victim)
        other = self.dir / "other"
        other.mkdir()
        (other / "Rattle.json").write_text(json.dumps(
            {"name": "other", "version": "0.1.0", "crates": {"other": {"path": "."}}}))
        self.refused("add", self.archive.as_uri())
        self.refused("add", "--path", str(other))

    def test_the_archive_that_pack_writes_is_not_a_link(self):
        (self.prog / "app-0.1.0.zip").symlink_to(self.victim)
        self.refused("pack")

    def test_a_link_with_the_archives_name_in_another_folder_is_refused(self):
        here = self.dir / "here"
        here.mkdir()
        (here / "app-0.1.0.zip").symlink_to(self.victim)
        with _cwd(here):
            code, _, err = run_cargo_rattle("pack", str(self.prog))
        self.assertNotEqual(code, 0)
        self.assertEqual(self.victim.read_text(), '{"packages": {}}')

    def test_pack_takes_nothing_from_outside_and_a_link_inside_is_read(self):
        (self.prog / "notes.txt").symlink_to(self.victim)
        self.refused("pack")
        (self.prog / "notes.txt").unlink()
        (self.prog / "more").symlink_to(self.away, target_is_directory=True)
        self.refused("pack")
        (self.prog / "more").unlink()
        (self.prog / "same.rt").symlink_to(self.prog / "src/lib.rt")
        self.accepted("pack")

    def test_the_vendor_folder_is_not_a_link(self):
        self.manifest({"packages": {"tiny": self.entry()}})
        (self.prog / "vendor").symlink_to(self.away, target_is_directory=True)
        self.refused("vendor")
        self.refused("vendor", "vendor/deeper")
        (self.prog / "vendor").unlink()
        self.accepted("vendor")

    def test_a_name_that_is_a_path_makes_no_file(self):
        data = self.archive.read_bytes()
        for name, version in ((str(self.away / "x"), "0.1.0"), ("../../away/x", "0.1.0"),
                              ("tiny", "0/../../../" + str(self.away / "x"))):
            self.manifest({"packages": {name: {"version": version, "sha256": self.digest,
                                               "url": "https://example.org/x.zip"}}})
            with mock.patch.object(cargo_rattle, "fetch", lambda *a, **k: data):
                self.refused("lock", says="lowercase letters and digits")

    def test_what_bench_and_fuzz_write_is_no_link(self):
        folder = self.prog / "target/rattle-fuzz/t"
        folder.mkdir(parents=True)
        (folder / "input").symlink_to(self.victim)
        os.mkfifo(folder / "pipe")
        cargo_rattle.drop_links_in(folder)
        self.assertEqual(list(folder.iterdir()), [])
        self.assertTrue(self.victim.exists())
        saved = folder / "name.json"
        saved.symlink_to(self.victim)
        with self.assertRaises(SystemExit):
            cargo_rattle.write_saved_samples(saved, "name", [1.0, 2.0])
        with self.assertRaises(SystemExit):
            cargo_rattle.write_plain(saved, b"x")
        self.assertEqual(self.victim.read_text(), '{"packages": {}}')

    def test_gh_is_not_taken_from_the_current_folder_on_windows(self):
        (self.prog / "gh.exe").write_text("")
        with _cwd(self.prog), mock.patch.object(cargo_rattle, "IS_WINDOWS", True), \
                mock.patch.dict(os.environ, {"PATH": "." + os.pathsep}), \
                mock.patch.object(cargo_rattle.subprocess, "run") as run:
            with self.assertRaises(cargo_rattle.Refusal) as caught:
                cargo_rattle.run_gh(["api", "user"])
        self.assertEqual(caught.exception.code, "gh-missing")
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
