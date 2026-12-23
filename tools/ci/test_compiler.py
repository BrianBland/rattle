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


class Stamp(unittest.TestCase):
    """A compiler of main is found by the hash of the trees it was built from: the same tree finds it, any other tree does not."""

    def setUp(self):
        import subprocess
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.run_git = lambda *a: subprocess.run(["git", *a], cwd=self.root, check=True, capture_output=True, text=True,
                                                 env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                                                      "GIT_COMMITTER_EMAIL": "t@t"})
        self.run_git("init", "-q")
        self.write("rattle/compiler/a.rs", "one")
        self.write("rattle/library/b.rs", "two")
        self.write("docs/x.md", "doc")
        self.commit("first")
        self.seed = pin(b"seed")
        self.seed["binary_sha256"] = hashlib.sha256(b"seed").hexdigest()

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, path, text):
        f = Path(self.root) / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8")

    def commit(self, msg):
        self.run_git("add", "-A")
        self.run_git("commit", "-q", "-m", msg)

    def key(self):
        return C.cache_key(self.seed, "HEAD", self.root)

    def test_fresh_the_same_trees_have_the_same_key_whatever_else_changed(self):
        before = self.key()
        self.write("docs/x.md", "another doc")
        for path in ("antt/docs/a.md", "antt/fixtures/f.antt", "antt/crates/antt-elab/tests/t.rs", "antt/tools/words/w.py", "antt/mathlib/M.antt",
                     "antt/kernels/judge/examples/e.rs", "rattle/tests/x/a.rt", "rattle/docs/a.md"):
            self.write(path, "other")
        self.commit("docs and the rest")
        self.assertEqual(self.key(), before)

    def test_stale_a_change_to_any_tree_of_the_compiler_changes_the_key(self):
        before = self.key()
        for path in ("rattle/compiler/a.rs", "rattle/library/b.rs", "rattle/bazel/new.bzl", "rattle/bootstrap.sh", "rattle/reference/r.antt",
                     "rattle/logic/l.antt", "rattle/antt/BUILD.bazel", "antt/crates/antt-elab/src/lib.rs", "antt/crates/antt-elab/build.rs",
                     "antt/Cargo.lock", "antt/lib/std/s.antt", "antt/port/seplogic/p.antt", "antt/kernels/proved/kernel/src/lib.rs",
                     "antt/tools/cfg/recheck.toml", "x86-model/X86/a.lean"):
            self.write(path, "changed " + path)
            self.commit(path)
            after = self.key()
            self.assertNotEqual(after, before, path)
            before = after

    def test_seed_only_another_seed_is_another_key_and_the_key_names_it(self):
        mine = self.key()
        self.seed["binary_sha256"] = hashlib.sha256(b"newer seed").hexdigest()
        self.assertNotEqual(self.key(), mine)
        self.assertTrue(mine.startswith("rattle-compiler-" + hashlib.sha256(b"seed").hexdigest() + "-"))

    def test_a_key_is_never_empty_and_an_unpinned_seed_has_none(self):
        self.assertRegex(self.key(), r"^rattle-compiler-[0-9a-f]{64}-[0-9a-f]{64}$")
        with self.assertRaises(SystemExit):
            C.cache_key({"url": "", "sha256": ""}, "HEAD", self.root)

    def test_every_folder_that_the_bootstrap_scripts_read_is_in_the_stamp(self):
        """A list by hand was wrong twice. The folders that bootstrap.sh and bootstrap/steps.sh name (inside rattle/, or beside it
        as ../NAME) must be inputs, so that a script that starts to read one more makes this fail."""
        import re
        repo = Path(__file__).resolve().parents[2]
        scripts = [repo / "rattle/bootstrap.sh", repo / "rattle/bootstrap/steps.sh"]
        if not all(s.is_file() for s in scripts):
            self.skipTest("this tree has no bootstrap scripts")
        text = "\n".join(line for s in scripts for line in s.read_text(encoding="utf-8").splitlines() if not line.lstrip().startswith("#"))
        # `x86-model` is named through `${X86_MODEL:-../x86-model}`; build/ is what the script writes
        beside = set(re.findall(r"(?<![\w./])\.\./([A-Za-z][\w-]*)", text))
        inside = set(re.findall(r"(?<![\w./-])([a-z][\w-]*)/", text)) - {"build", "release"}
        self.assertIn("antt", beside)
        self.assertIn("x86-model", beside)
        for name in sorted(beside):
            self.assertTrue(C.is_input(f"{name}/src/probe.rs"), f"../{name} is read by the bootstrap scripts")
        # the folders of rattle/ (a copy of the scripts alone, as the planted bugs run in, has none: then the known ones)
        folders = {d.name for d in (repo / "rattle").iterdir() if d.is_dir()} if (repo / "rattle/compiler").is_dir() else \
            {"compiler", "library", "bazel", "bootstrap", "reference", "logic", "antt", "docs", "tests", "examples", "third_party", "tools"}
        for name in sorted(inside & folders):
            self.assertTrue(C.is_input(f"rattle/{name}/probe"), f"{name}/ is read by the bootstrap scripts")

    def test_the_stamp_and_the_plan_use_one_rule(self):
        import plan
        for path, built in (("antt/crates/antt-elab/src/lib.rs", True), ("rattle/logic/a.antt", True), ("antt/docs/a.md", False)):
            self.assertEqual(plan.build([path], "pull_request", {}, root=Path(__file__).resolve().parents[2], timings={}, pinned=True)["bazel"]["compiler"],
                             C.is_input(path), path)

    def test_no_source_of_a_linked_crate_includes_a_folder_that_the_stamp_leaves_out(self):
        """The rule says that no Cargo target compiles those folders. A non-test source that include_str!s or #[path]s one would
        break it; this reads every such file of the crates for the names of the excluded folders."""
        import re
        repo = Path(__file__).resolve().parents[2]
        antt = repo / "antt"
        if not (antt / "crates").is_dir():
            self.skipTest("this tree has no antt")
        left_out = re.compile(r"(fixtures|mathlib|third_party|(?<![\w])docs|editors|bench|tools)/")
        call = re.compile(r'(?:include_(?:str|bytes)!|include!|#\[path\s*=)\s*\(?\s*"([^"]*)"')
        bad = []
        for root in ("crates", "kernels"):
            for f in (antt / root).rglob("*.rs"):
                rel = f.relative_to(antt).as_posix()
                if {"tests", "examples", "benches"} & set(rel.split("/")):    # test targets, and the test modules `src/**/tests/`
                    continue
                for target in call.findall(f.read_text(encoding="utf-8", errors="replace")):
                    if target.count("../") >= 2 and left_out.search(target):
                        bad.append(f"{rel}: {target}")
        self.assertEqual(bad, [])

    def test_a_path_is_an_input_only_by_the_rule(self):
        for path in ("rattle/compiler/x", "rattle/bootstrap.sh", "antt/crates/antt-elab/src/lib.rs", "antt/crates/antt-elab/src/tests/mod.rs",
                     "antt/Cargo.toml", "x86-model/a", "rattle/logic/a"):
            self.assertTrue(C.is_input(path), path)
        for path in ("docs/a.md", "rattle/docs/a.md", "rattle/tests/a.rt", "antt/README.md", "antt/docs/x.md", "stack/http/a.rt", ".github/a.yml",
                     "antt/crates/antt-elab/tests/a.rs", "antt/fixtures/a", "tools/ci/a.py"):
            self.assertFalse(C.is_input(path), path)

    def test_a_tree_at_another_revision_is_read_from_git_not_from_the_files(self):
        before = self.key()
        self.write("rattle/compiler/a.rs", "uncommitted")
        self.assertEqual(self.key(), before)
        self.commit("changed")
        self.assertNotEqual(self.key(), before)
        self.assertEqual(C.cache_key(self.seed, "HEAD~1", self.root), before)


if __name__ == "__main__":
    unittest.main()
