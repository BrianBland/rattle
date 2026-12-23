# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""compiler.py: a download is used only when its sum is the pinned one, and only its one member is unpacked."""
import hashlib
import io
import json
import os
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compiler as C  # noqa: E402

URL = "https://github.com/rattle-foundation/rattle/releases/download/v1/rattle-x86_64-linux.tar.gz"


def targz(files, links=(), mode="w:gz"):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode=mode) as t:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
        for name, target in links:
            info = tarfile.TarInfo(name)
            info.type, info.linkname = tarfile.SYMTYPE, target
            t.addfile(info)
    return buf.getvalue()


def pin(blob, binary=None, url=URL):
    """`binary`: the bytes of the compiler inside the archive (the archive itself when it is a bare executable)."""
    inner = blob if binary is None else binary
    return {"url": url, "sha256": hashlib.sha256(blob).hexdigest(), "binary_sha256": hashlib.sha256(inner).hexdigest(), "member": "rattle"}


def serve(blob):
    def fetcher(url, dest):
        Path(dest).write_bytes(blob)
    return fetcher


class Pin(unittest.TestCase):
    def test_the_file_in_the_repository_is_valid_and_pins_a_release_of_this_organization(self):
        seed = C.load()
        self.assertEqual(C.problems(seed), [])
        self.assertTrue(C.pinned(seed))
        self.assertTrue(seed["url"].startswith("https://github.com/rattle-foundation/rattle/releases/download/"))

    def test_a_complete_pin_is_pinned(self):
        self.assertTrue(C.pinned(pin(b"x")))

    def test_half_a_pin_is_wrong_not_unpinned(self):
        self.assertTrue(C.problems({"url": URL, "sha256": ""}))
        self.assertTrue(C.problems({"url": "", "sha256": "a" * 64}))
        self.assertFalse(C.pinned({"url": URL, "sha256": ""}))

    def test_an_address_that_is_not_a_github_release_is_refused(self):
        for url in ("http://github.com/a/b/releases/download/v1/x", "https://example.com/rattle", "https://github.com/a/b/archive/main.tar.gz"):
            self.assertTrue(C.problems(pin(b"x", url=url)), url)

    def test_an_unreadable_pin_file_is_a_problem(self):
        self.assertTrue(C.problems(C.load("/no/such/file")))

    def test_a_sum_in_capitals_or_too_short_is_refused(self):
        self.assertTrue(C.problems({"url": URL, "sha256": "A" * 64}))
        self.assertTrue(C.problems({"url": URL, "sha256": "a" * 63}))


class Fetch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name) / "build" / "rattle"

    def tearDown(self):
        self.tmp.cleanup()

    def test_the_compiler_in_an_archive_is_unpacked_and_made_executable(self):
        blob = targz({"rattle-1/rattle": b"binary", "rattle-1/LICENSE": b"text"})
        digest = C.fetch(pin(blob, b"binary"), self.out, serve(blob))
        self.assertEqual(self.out.read_bytes(), b"binary")
        self.assertEqual(digest, hashlib.sha256(b"binary").hexdigest())
        if os.name != "nt":  # Windows has no execute bit
            self.assertTrue(self.out.stat().st_mode & 0o100)

    def test_a_download_with_another_sum_is_refused_and_nothing_is_written(self):
        blob = targz({"rattle": b"binary"})
        with self.assertRaises(SystemExit) as e:
            C.fetch(pin(blob, b"binary"), self.out, serve(blob + b"x"))
        self.assertIn("refused", str(e.exception))
        self.assertFalse(self.out.exists())

    def test_a_compiler_in_the_archive_that_is_not_the_pinned_one_is_refused_and_removed(self):
        blob = targz({"rattle-1/rattle": b"other"})
        with self.assertRaises(SystemExit) as e:
            C.fetch(pin(blob, b"binary"), self.out, serve(blob))
        self.assertIn("refused", str(e.exception))
        self.assertFalse(self.out.exists())

    def test_a_pin_without_the_sum_of_the_compiler_is_not_usable(self):
        blob = targz({"rattle": b"binary"})
        seed = pin(blob, b"binary")
        del seed["binary_sha256"]
        self.assertTrue(C.problems(seed))
        self.assertFalse(C.pinned(seed))

    def test_the_kept_compiler_is_used_without_a_download(self):
        blob = targz({"rattle-1/rattle": b"binary"})
        kept = Path(self.tmp.name) / "kept"
        kept.mkdir()
        (kept / "rattle").write_bytes(b"binary")
        def never(url, dest):
            raise AssertionError("downloaded")
        digest = C.fetch(pin(blob, b"binary"), self.out, never, cache=kept)
        self.assertEqual(self.out.read_bytes(), b"binary")
        self.assertEqual(digest, hashlib.sha256(b"binary").hexdigest())

    def test_a_kept_file_with_another_sum_is_not_trusted(self):
        blob = targz({"rattle-1/rattle": b"binary"})
        kept = Path(self.tmp.name) / "kept"
        kept.mkdir()
        (kept / "rattle").write_bytes(b"poisoned")
        C.fetch(pin(blob, b"binary"), self.out, serve(blob), cache=kept)
        self.assertEqual(self.out.read_bytes(), b"binary")
        self.assertEqual((kept / "rattle").read_bytes(), b"binary")

    def test_a_download_is_kept_for_the_next_run(self):
        blob = targz({"rattle-1/rattle": b"binary"})
        kept = Path(self.tmp.name) / "kept"
        C.fetch(pin(blob, b"binary"), self.out, serve(blob), cache=kept)
        self.assertEqual((kept / "rattle").read_bytes(), b"binary")

    def test_an_empty_pin_is_refused_before_any_download(self):
        def never(url, dest):
            raise AssertionError("downloaded")
        with self.assertRaises(SystemExit):
            C.fetch({"url": "", "sha256": ""}, self.out, never)

    def test_an_archive_with_two_candidates_is_refused(self):
        blob = targz({"a/rattle": b"1", "b/rattle": b"2"})
        with self.assertRaises(SystemExit):
            C.fetch(pin(blob, b"1"), self.out, serve(blob))

    def test_a_link_named_like_the_compiler_is_not_taken(self):
        blob = targz({"x/other": b"1"}, links=[("rattle", "/etc/passwd")])
        with self.assertRaises(SystemExit):
            C.fetch(pin(blob), self.out, serve(blob))

    def test_an_xz_archive_is_unpacked_like_a_gzip_one(self):
        blob = targz({"rattle-x86_64-linux/rattle": b"binary", "rattle-x86_64-linux/LICENSE": b"text"}, mode="w:xz")
        C.fetch(pin(blob, b"binary", url=URL.replace(".tar.gz", ".tar.xz")), self.out, serve(blob))
        self.assertEqual(self.out.read_bytes(), b"binary")

    def test_a_bare_executable_is_accepted(self):
        blob = b"\x7fELF not an archive"
        C.fetch(pin(blob), self.out, serve(blob))
        self.assertEqual(self.out.read_bytes(), blob)

    def test_the_command_line_says_not_pinned_with_status_one(self):
        f = Path(self.tmp.name) / "pin.json"
        f.write_text(json.dumps({"seed": {"url": "", "sha256": ""}}))
        self.assertEqual(C.main(["status", "--pin", str(f)]), 1)
        f.write_text(json.dumps({"seed": pin(b"x")}))
        self.assertEqual(C.main(["status", "--pin", str(f)]), 0)
        self.assertEqual(C.main(["sha256", "--pin", str(f)]), 0)
        f.write_text(json.dumps({"seed": {"url": "", "sha256": ""}}))
        self.assertEqual(C.main(["sha256", "--pin", str(f)]), 1)
        f.write_text(json.dumps({"seed": {"url": "ftp://x", "sha256": "1"}}))
        self.assertEqual(C.main(["status", "--pin", str(f)]), 2)


if __name__ == "__main__":
    unittest.main()
