#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Tests of the pure parts of check.py: python3 -B tools/partners/test_check.py"""
import contextlib
import io
import json
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check  # noqa: E402

GOOD = {"projects": [{"name": "bob", "address": "https://example.org/b.git", "commit": "a" * 40,
                      "layout": "third_party", "targets": [["//:bob"], ["//:bob_proved"]]}]}


def run(rc=0, sec=10.0, peak=1, size=5, total="x"):
    return {"rc": rc, "seconds": sec, "peak": peak, "size": size, "sum": total, "log": ""}


class Tests(unittest.TestCase):
    def test_the_list_that_ships_is_valid(self):
        with open(check.HERE / "projects.json", encoding="utf-8") as f:
            projects = check.validate(json.load(f))
        self.assertEqual(projects[0]["name"], "bob")

    def test_a_branch_instead_of_a_commit_is_refused(self):
        bad = json.loads(json.dumps(GOOD))
        bad["projects"][0]["commit"] = "main"
        with self.assertRaisesRegex(ValueError, "40 hex"):
            check.validate(bad)

    def test_a_label_with_a_space_is_refused(self):
        bad = json.loads(json.dumps(GOOD))
        bad["projects"][0]["targets"] = [["//:bob --config=evil"]]
        with self.assertRaisesRegex(ValueError, "labels"):
            check.validate(bad)

    def test_duplicate_names_are_refused(self):
        bad = {"projects": GOOD["projects"] * 2}
        with self.assertRaisesRegex(ValueError, "unique"):
            check.validate(bad)

    def test_the_commit_of_a_package(self):
        self.assertEqual(check.build_info_commit("| Source | commit `%s` of x |" % ("b" * 40)), "b" * 40)
        with self.assertRaises(ValueError):
            check.build_info_commit("no commit here")

    def test_a_run_line(self):
        out = "noise\n@@RUN@@ rc=0 t0=100.5 t1=112.0 peak=2048\n"
        r = check.run_line(out)
        self.assertEqual((r["rc"], r["seconds"], r["peak"]), (0, 11.5, 2048 * 1024))

    def test_the_hashes_come_from_their_own_lines(self):
        files, bazel = check.hashes("@@FILE@@ bob-1 1171536 ab12\nnoise\n@@BAZEL@@ cd34\n")
        self.assertEqual(files, {"bob-1": (1171536, "ab12")})
        self.assertEqual(bazel, "cd34")

    def test_a_failed_run_keeps_the_log_tail(self):
        r = check.run_line("@@RUN@@ rc=1 t0=1 t1=2 peak=0\n@@LOG@@\nerror: no\n")
        self.assertEqual(r["rc"], 1)
        self.assertIn("error: no", r["log"])

    def test_a_container_that_printed_nothing_is_a_failure(self):
        self.assertEqual(check.run_line("")["rc"], 125)

    def test_identical_products(self):
        line = check.result_line("bob", "c", ["//:bob"], "comp", "pkg", [run(), run()])
        self.assertTrue(line["identical"])
        self.assertEqual(line["sha256"], "x")

    def test_different_products_list_both_hashes(self):
        line = check.result_line("bob", "c", ["//:bob"], "comp", "pkg", [run(total="x"), run(total="y")], 12)
        self.assertFalse(line["identical"])
        self.assertEqual(line["sha256"], ["x", "y"])
        self.assertEqual(line["differing_bytes"], 12)

    def test_no_product_is_not_called_identical(self):
        line = check.result_line("bob", "c", ["//:bob"], "comp", "pkg", [run(rc=1, total=None), run(rc=1, total=None)])
        self.assertIsNone(line["identical"])

    def test_the_table(self):
        line = check.result_line("bob", "c", ["//:bob"], "c" * 64, "pkg", [run(sec=44.5), run(sec=45.0, peak=2**30)])
        text = check.table([line])
        self.assertIn("| bob | `//:bob` | 0, 0 | 44, 45 | 1.0 GiB |", text)
        self.assertIn("yes", text)


class Command(unittest.TestCase):
    def test_a_docker_command_that_starts_with_ssh_is_refused(self):
        for bad in ("ssh host docker", "/usr/bin/ssh -p 22 host docker", "C:/Windows/System32/ssh.exe host docker", ""):
            with self.assertRaisesRegex(ValueError, "ssh"):
                check.Docker(bad, "img", 1, "1g")

    def test_docker_can_speak_ssh_itself(self):
        d = check.Docker("docker -H ssh://host", "img", 1, "1g")
        self.assertEqual(d.command, ["docker", "-H", "ssh://host"])

    def test_the_bazelisk_wrapper_is_off_in_every_bazel_step(self):
        self.assertEqual(check.BAZEL_ENV["BAZELISK_SKIP_WRAPPER"], "1")

    def test_an_unknown_project_name_is_refused(self):
        with self.assertRaises(SystemExit) as e, contextlib.redirect_stderr(io.StringIO()):
            check.main(["--package", "x", "--only", "bbo"])
        self.assertEqual(e.exception.code, 2)

    def test_empty_targets_are_refused(self):
        bad = json.loads(json.dumps(GOOD))
        bad["projects"][0]["targets"] = []
        with self.assertRaisesRegex(ValueError, "empty"):
            check.validate(bad)

    def test_an_address_with_shell_syntax_is_refused(self):
        for address in ("https://e.org/$(id)", "https://e.org/a b", "https://e.org/a;b", "http://e.org/a", "https://e.org/"):
            bad = json.loads(json.dumps(GOOD))
            bad["projects"][0]["address"] = address
            with self.assertRaises(ValueError, msg=address):
                check.validate(bad)
        good = json.loads(json.dumps(GOOD))
        good["projects"][0]["address"] = "https://github.com/Bndrwe/bob.git"
        check.validate(good)

    def test_memory_is_checked_at_the_start(self):
        for bad in ("12", "g", "12 g", "1.2.3g", "12m"):
            with self.assertRaises(SystemExit, msg=bad), contextlib.redirect_stderr(io.StringIO()):
                check.main(["--package", "x", "--memory", bad])
        self.assertTrue(check.MEMORY.fullmatch("12g"))


class Differences(unittest.TestCase):
    def test_five_thousand_different_bytes_are_five_thousand(self):
        output = "@@COUNT@@ 5000\n@@FIRST@@\n" + "\n".join(f"{i} 1 2" for i in range(1, 11)) + "\n"
        count, first = check.parse_cmp(output)
        self.assertEqual(check.differing_bytes(count, 100000, 100000), 5000)
        self.assertEqual(len(first), 10)

    def test_extra_bytes_at_the_end_count_and_the_eof_message_does_not(self):
        count, first = check.parse_cmp("@@COUNT@@ 0\n@@FIRST@@\n")
        self.assertEqual(first, [])
        self.assertEqual(check.differing_bytes(count, 101000, 100000), 1000)

    def test_both_together(self):
        self.assertEqual(check.differing_bytes(7, 10, 13), 10)


def archive(mode, members):
    """A small package in memory: members are (name, kind, data-or-target)."""
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode=mode) as t:
        for name, kind, data in members:
            m = tarfile.TarInfo(name)
            if kind == "file":
                m.size = len(data)
                t.addfile(m, io.BytesIO(data))
            elif kind == "dir":
                m.type = tarfile.DIRTYPE
                t.addfile(m)
            else:
                m.type = tarfile.SYMTYPE if kind == "sym" else tarfile.LNKTYPE
                m.linkname = data
                t.addfile(m)
    return raw.getvalue()


GOOD_MEMBERS = [("rattle-x86_64-linux", "dir", None), ("rattle-x86_64-linux/rattle", "file", b"binary"),
                ("rattle-x86_64-linux/std/link", "sym", "rattle")]


def repacked(mode, members):
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "p"
        path.write_bytes(archive(mode, members))
        out = io.BytesIO()
        check.repack(str(path), out)
    return tarfile.open(fileobj=io.BytesIO(out.getvalue()))


class Packages(unittest.TestCase):
    def test_both_formats_are_read(self):
        for mode in ("w:gz", "w:xz"):
            names = repacked(mode, GOOD_MEMBERS).getnames()
            self.assertEqual(names, ["rattle-x86_64-linux", "rattle-x86_64-linux/rattle", "rattle-x86_64-linux/std/link"], mode)

    def test_the_content_survives_and_the_owner_is_the_user_of_the_container(self):
        t = repacked("w:xz", GOOD_MEMBERS)
        self.assertEqual(t.extractfile("rattle-x86_64-linux/rattle").read(), b"binary")
        self.assertEqual(t.getmember("rattle-x86_64-linux/rattle").uid, 1000)

    def test_unsafe_members_are_refused(self):
        for bad in (("/etc/passwd", "file", b"x"), ("rattle-x86_64-linux/../evil", "file", b"x"), ("other/rattle", "file", b"x"),
                    ("rattle-x86_64-linux/a", "sym", "/etc/passwd"), ("rattle-x86_64-linux/a", "sym", "../../x"),
                    ("rattle-x86_64-linux/a", "lnk", "../x"), ("rattle-x86_64-linux/a", "lnk", "/etc/shadow")):
            for mode in ("w:gz", "w:xz"):
                with self.assertRaises(ValueError, msg=(bad, mode)):
                    repacked(mode, GOOD_MEMBERS[:1] + [bad])

    def test_a_link_inside_the_folder_is_fine(self):
        repacked("w:gz", GOOD_MEMBERS[:1] + [("rattle-x86_64-linux/std/a.rts", "sym", "a.rto"), ("rattle-x86_64-linux/s", "sym", ".")])

    def test_a_chain_of_links_cannot_lead_out(self):
        chain = [("rattle-x86_64-linux/s", "sym", "."), ("rattle-x86_64-linux/l", "sym", "s/s/s/../../etc")]
        with self.assertRaises(ValueError):
            repacked("w:gz", GOOD_MEMBERS[:1] + chain)


if __name__ == "__main__":
    unittest.main()
