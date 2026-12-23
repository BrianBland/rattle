# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""unread.py: a file in a folder with no BUILD file reaches no target, unless the root BUILD file names it."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import plan as P  # noqa: E402
import unread as U  # noqa: E402

ROOT_BUILD = '''
genrule(name = "bootstrapped", srcs = ["build/rattle"], outs = ["rattle"], cmd = "cp $< $@")
filegroup(name = "checked", srcs = glob(["build/checked/*.tar"], allow_empty = True))
'''


class Free:
    """A tree with no links, and the root package at the base everywhere."""

    def linked(self, path):
        return False

    def root_at_base(self, path, workspace):
        return True


FREE = Free()
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false"]


def make_repo(base_files, head_files=None, links=(), base_links=()):
    """A repository with a base commit and a head commit on it. `links` and `base_links` are {path: target}, made as
    mode 120000 entries without an operating system link. Returns (TemporaryDirectory, root)."""
    tmp = tempfile.TemporaryDirectory()
    root = Path(tmp.name)
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)

    def commit(files, lnk, message):
        subprocess.run(GIT + ["rm", "-rq", "--cached", "--ignore-unmatch", "."], cwd=root, check=True)
        for p, text in files.items():
            (root / p).parent.mkdir(parents=True, exist_ok=True)
            (root / p).write_text(text, encoding="utf-8")
            subprocess.run(GIT + ["add", "-f", p], cwd=root, check=True)
        for p, target in lnk.items():
            sha = subprocess.run(GIT + ["hash-object", "-w", "--stdin"], cwd=root, input=target.encode(), capture_output=True, check=True).stdout.decode().strip()
            subprocess.run(GIT + ["update-index", "--add", "--cacheinfo", f"120000,{sha},{p}"], cwd=root, check=True)
        subprocess.run(GIT + ["commit", "-qm", message, "--allow-empty"], cwd=root, check=True)

    commit(base_files, dict(base_links), "base")
    commit(head_files if head_files is not None else base_files, dict(links), "head")
    return tmp, root


class Reads(unittest.TestCase):
    def test_a_file_the_root_build_does_not_name_is_read_by_nothing(self):
        self.assertFalse(U.root_reads(ROOT_BUILD, "benchmarks/rust/bench.py"))
        self.assertFalse(U.root_reads(ROOT_BUILD, "examples/hello/main.rt"))

    def test_a_file_it_names_or_globs_is_read(self):
        self.assertTrue(U.root_reads(ROOT_BUILD, "build/rattle"))
        self.assertTrue(U.root_reads(ROOT_BUILD, "build/checked/a.tar"))
        self.assertFalse(U.root_reads(ROOT_BUILD, "build/checked/deeper/a.tar"))
        self.assertTrue(U.root_reads('x = glob(["**/*.rt"])', "a/b/c.rt"))
        self.assertTrue(U.root_reads('x = glob(include = ["docs/*"], exclude = [])', "docs/a.md"))
        self.assertTrue(U.root_reads("x = ['data/one.txt']", "data/one.txt"))
        self.assertFalse(U.root_reads('x = glob(["data/*.txt"])', "data/deeper/one.txt"))

    def test_anything_in_doubt_is_read(self):
        for text in (None, 'load("//bazel:m.bzl", "m")\nm(name = "a")', 'x = glob(PATTERNS)', 'x = glob(["a/*"]) + glob(more())'):
            self.assertTrue(U.root_reads(text, "benchmarks/rust/bench.py"), text)


class Reason(unittest.TestCase):
    def test_a_new_folder_under_rattle_with_no_build_file_is_read_by_nothing(self):
        self.assertTrue(U.reason("rattle/benchmarks/rust/bench.py", ROOT_BUILD, "rattle", tree=FREE))
        self.assertTrue(U.reason("rattle/benchmarks/rust/Dockerfile", ROOT_BUILD, "rattle", tree=FREE))

    def test_a_file_of_a_package_is_never_judged_here(self):
        self.assertIsNone(U.reason("rattle/library/std/a.rt", ROOT_BUILD, "rattle/library/std", tree=FREE))
        self.assertIsNone(U.reason("rattle/library/std/a.rt", ROOT_BUILD, None, tree=FREE))

    def test_a_file_straight_in_the_workspace_is_never_judged_here(self):
        self.assertIsNone(U.reason("rattle/BUILD.bazel", ROOT_BUILD, "rattle", tree=FREE))
        self.assertIsNone(U.reason("rattle/Makefile", ROOT_BUILD, "rattle", tree=FREE))

    def test_what_every_rule_reads_stays_read_but_the_readmes_of_the_bootstrap_folder(self):
        for f in ("rattle/bootstrap/steps.sh", "rattle/bootstrap/release/pack.py", "rattle/bootstrap/release/hello-linux.rt",
                  "rattle/bazel/rules/x.bzl", "rattle/third_party/z/a.c", "rattle/antt/a.antt", "rattle/tests/m/x.bzl"):
            self.assertIsNone(U.reason(f, ROOT_BUILD, "rattle", tree=FREE), f)
        for f in ("rattle/bootstrap/release/README-linux.md", "rattle/bootstrap/README.md", "rattle/bootstrap/macos/README.md"):
            self.assertIn("README", U.reason(f, ROOT_BUILD, "rattle", tree=FREE), f)
        self.assertIsNone(U.reason("rattle/bootstrap/release/NOTES.md", ROOT_BUILD, "rattle", tree=FREE))

    def test_a_root_build_that_reads_the_folder_makes_it_read(self):
        self.assertIsNone(U.reason("rattle/benchmarks/rust/bench.py", 'x = glob(["benchmarks/**"])', "rattle", tree=FREE))

    def test_a_label_of_the_root_package_in_another_build_file_makes_the_file_read(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "rattle/library/std").mkdir(parents=True)
            (root / "rattle/library/std/BUILD.bazel").write_text('test(srcs = ["//:benchmarks/rust/bench.py"])\n', encoding="utf-8")
            labels = U.Labels(root)
            self.assertTrue(labels("benchmarks/rust/bench.py"))
            self.assertFalse(labels("benchmarks/rust/other.py"))
            self.assertIsNone(U.reason("rattle/benchmarks/rust/bench.py", ROOT_BUILD, "rattle", labels, FREE))
            self.assertTrue(U.reason("rattle/benchmarks/rust/other.py", ROOT_BUILD, "rattle", labels, FREE))
            # a label of a .bzl file of a stack workspace, written through @rattle
            (root / "rattle/bazel").mkdir()
            (root / "rattle/bazel/m.bzl").write_text('x = "@rattle//:benchmarks/rust/new.py"\n', encoding="utf-8")
            self.assertIsNone(U.reason("rattle/benchmarks/rust/new.py", ROOT_BUILD, "rattle", U.Labels(root), FREE))
            # a folder that cannot be searched counts every name as named
            self.assertTrue(U.Labels(root / "nowhere")("benchmarks/x"))

    def test_a_label_written_with_a_colon_in_the_root_build_file_reads_the_file(self):
        self.assertTrue(U.root_reads('x = [":benchmarks/rust/bench.py"]', "benchmarks/rust/bench.py"))
        self.assertTrue(U.root_reads('x = ["//:benchmarks/rust/bench.py"]', "benchmarks/rust/bench.py"))

    def test_the_list_of_what_every_rule_reads_is_the_one_of_the_plan(self):
        self.assertEqual(U.GLOBAL.pattern, P.BAZEL_BUILD.pattern)
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "proofs"))
        import reach
        # (reach.py reads the workspace files by name, one step before this pattern)
        for f in ("rattle/bazel/a", "rattle/third_party/a", "rattle/bootstrap/a", "rattle/bootstrap.sh",
                  "rattle/antt/a", "rattle/x.bzl", "rattle/library/a.rt", "rattle/benchmarks/a.py", "rattle/docs/a.md"):
            self.assertEqual(bool(U.GLOBAL.search(f)), bool(reach.RATTLE_GLOBAL.search(f)), f)


class Links(unittest.TestCase):
    """Bazel reads the target of a link, git reports the target as changed: the target is read."""
    FILES = {"rattle/BUILD.bazel": ROOT_BUILD, "rattle/library/alloc/BUILD.bazel": "",
             "rattle/library/third_party/rust/alloc/src/vec/buffer.rt": "1", "rattle/library/third_party/rust/alloc/src/vec/raw.rt": "1",
             "rattle/benchmarks/rust/bench.py": "1", "rattle/library/third_party/rust/alloc/src/other/x.rt": "1"}
    LINKS = {"rattle/library/alloc/src/vec/buffer.rt": "../../../third_party/rust/alloc/src/vec/buffer.rt"}

    def reason(self, path, links, base_links=(), files=None, head=None):
        tmp, root = make_repo(files or self.FILES, head, links=links, base_links=base_links)
        with tmp:
            tree = U.Tree(root, "HEAD^1")
            return U.reason(path, ROOT_BUILD, "rattle", None, tree), tree.linked(path)

    def test_without_the_link_the_file_is_read_by_nothing(self):
        self.assertTrue(self.reason("rattle/library/third_party/rust/alloc/src/vec/buffer.rt", {})[0])

    def test_the_target_of_a_link_is_read(self):
        why, linked = self.reason("rattle/library/third_party/rust/alloc/src/vec/buffer.rt", self.LINKS)
        self.assertEqual((why, linked), (None, True))
        self.assertTrue(self.reason("rattle/library/third_party/rust/alloc/src/vec/raw.rt", self.LINKS)[0])

    def test_a_file_below_a_linked_folder_is_read(self):
        links = {"rattle/library/alloc/src/other": "../../third_party/rust/alloc/src/other"}
        self.assertIsNone(self.reason("rattle/library/third_party/rust/alloc/src/other/x.rt", links)[0])
        self.assertTrue(self.reason("rattle/library/third_party/rust/alloc/src/vec/raw.rt", links)[0])

    def test_a_chain_of_links_is_followed_to_its_end(self):
        links = {"rattle/library/alloc/src/a": "b", "rattle/library/alloc/src/b": "../../third_party/rust/alloc/src/vec/buffer.rt"}
        self.assertIsNone(self.reason("rattle/library/third_party/rust/alloc/src/vec/buffer.rt", links)[0])
        # a link to a link of a linked folder
        links = {"rattle/library/alloc/src/dir": "../../third_party/rust/alloc/src/vec", "rattle/library/alloc/src/f": "dir/raw.rt"}
        self.assertIsNone(self.reason("rattle/library/third_party/rust/alloc/src/vec/raw.rt", links)[0])
        self.assertIsNone(self.reason("rattle/library/third_party/rust/alloc/src/vec/buffer.rt", links)[0])
        self.assertTrue(self.reason("rattle/library/third_party/rust/alloc/src/other/x.rt", links)[0])

    def test_a_link_that_the_change_removes_still_reads_its_target(self):
        why, _ = self.reason("rattle/library/third_party/rust/alloc/src/vec/buffer.rt", {}, base_links=self.LINKS)
        self.assertIsNone(why)

    def test_a_link_that_the_change_adds_reads_its_target(self):
        why, _ = self.reason("rattle/library/third_party/rust/alloc/src/vec/buffer.rt", self.LINKS, base_links={})
        self.assertIsNone(why)

    def test_nothing_is_judged_when_git_cannot_say(self):
        tree = U.Tree(Path(tempfile.gettempdir()) / "no-such-repository-folder", "HEAD^1")
        self.assertTrue(tree.linked("rattle/benchmarks/x.py"))
        self.assertIsNone(U.reason("rattle/benchmarks/rust/bench.py", ROOT_BUILD, "rattle", None, tree))
        self.assertIsNone(U.reason("rattle/benchmarks/rust/bench.py", ROOT_BUILD, "rattle", None, None))


class Packages(unittest.TestCase):
    def test_a_file_that_bazel_loads_is_never_unread(self):
        for f in ("rattle/x/BUILD.bazel", "rattle/x/y/BUILD", "rattle/x/MODULE.bazel", "rattle/x/REPO.bazel", "rattle/x/rules.bzl",
                  "rattle/deep/er/lock/MODULE.bazel.lock", "rattle/x/.bazelrc", "rattle/x/WORKSPACE"):
            self.assertIsNone(U.reason(f, ROOT_BUILD, "rattle", None, FREE), f)

    def test_a_file_of_a_package_that_the_change_deletes_is_not_unread(self):
        base = {"rattle/BUILD.bazel": ROOT_BUILD, "rattle/x/BUILD.bazel": "", "rattle/x/src/a.rt": "1", "rattle/y/z.txt": "1"}
        head = {"rattle/BUILD.bazel": ROOT_BUILD, "rattle/y/z.txt": "1"}
        tmp, root = make_repo(base, head)
        with tmp:
            tree = U.Tree(root, "HEAD^1")
            self.assertIsNone(U.reason("rattle/x/BUILD.bazel", ROOT_BUILD, "rattle", None, tree))
            self.assertIsNone(U.reason("rattle/x/src/a.rt", ROOT_BUILD, "rattle", None, tree))
            self.assertTrue(U.reason("rattle/y/z.txt", ROOT_BUILD, "rattle", None, tree))
            self.assertTrue(tree.root_at_base("rattle/y/z.txt", "rattle"))
            self.assertFalse(tree.root_at_base("rattle/x/src/a.rt", "rattle"))


class RealTree(unittest.TestCase):
    """Over this very repository, with git alone: no file that a link of the tree resolves to is judged unread, and no
    file that Bazel loads is."""

    @classmethod
    def setUpClass(cls):
        try:
            out = subprocess.run(["git", "ls-files", "-s", "-z"], cwd=ROOT, capture_output=True, check=True).stdout
        except (OSError, subprocess.SubprocessError):
            raise unittest.SkipTest("not a git checkout")
        cls.links = {}
        for line in out.decode("utf-8", "replace").split("\0"):
            if line.startswith("120000 "):
                meta, _, path = line.partition("\t")
                blob = subprocess.run(["git", "cat-file", "blob", meta.split()[1]], cwd=ROOT, capture_output=True, check=True).stdout
                cls.links[path] = blob.decode("utf-8", "replace")
        if not cls.links:
            raise unittest.SkipTest("the tree has no links")

    def targets(self):
        out = {}
        for path, text in self.links.items():
            import posixpath
            out[path] = posixpath.normpath(posixpath.join(posixpath.dirname(path), text))
        return out

    def test_the_tree_has_links_into_folders_without_a_build_file(self):
        into = [t for t in self.targets().values() if t.startswith("rattle/") and t.count("/") >= 2]
        self.assertGreater(len(into), 100)

    def test_no_target_of_a_link_is_judged_unread(self):
        try:
            build = (ROOT / "rattle/BUILD.bazel").read_text(encoding="utf-8")
        except OSError:
            self.skipTest("no rattle/BUILD.bazel")
        tree = U.Tree(ROOT, None)
        tree.targets, tree.ok = set(), True
        # Without the links in the set every target that no package owns would be judged unread: the control of this test.
        judged_without = [t for t in self.targets().values() if U.reason(t, build, "rattle", None, FREE)]
        self.assertTrue(judged_without, "the tree has no link into a folder with no BUILD file; the test would prove nothing")
        tree = U.Tree(ROOT, "HEAD")
        for target in self.targets().values():
            self.assertIsNone(U.reason(target, build, "rattle", None, tree), target)



if __name__ == "__main__":
    unittest.main()
