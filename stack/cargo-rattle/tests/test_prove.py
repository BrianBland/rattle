# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Tests for `prove`: the steps that it runs, in what order and with which arguments, and above all
when it refuses. The compiler is a stand-in (`_prove_exec`, the one place where `prove` starts it),
so no proof kit of a real compiler is needed. A last layer runs the real compiler, and only when
$RATTLE_COMPILER names a compiler package that has a `prove/` folder.

The rule that these tests keep: a missing or changed file of the kit, a step that fails, and a step
that leaves no output are each a refusal, and the word `Proved` is printed only after every step
has run. `Controls` plants each fault in the check itself and shows that its test would then fail.

Run: python3 -m unittest discover -s tests -v
"""

import hashlib
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from test_build import Base, make_compiler, write
from test_cargo_rattle import cargo_rattle

LIBRARY = ["core", "os", "access", "global", "alloc", "heap", "std"]
LIB_DEPS = {"core": [], "os": ["core"], "global": ["core"], "access": ["core", "os"],
            "alloc": ["core", "global"], "heap": ["core", "access", "os"],
            "std": ["core", "access", "alloc", "global", "heap", "os"]}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def make_kit(compiler):
    """prove/ beside the stand-in compiler: the files that a kit has, each as KIT.json lists it."""
    kit = Path(compiler) / "prove"
    recipe = []
    for name in LIBRARY:
        args = ["interface", "--crate-name", name]
        for dep in LIB_DEPS[name]:
            args += ["--interface", "bazel-out/k8-fastbuild/bin/library/%s/%s.rti" % (dep, dep)]
        recipe.append({"label": "//library/%s:%s" % (name, name), "mnemonic": "RattleInterface",
                       "args": args, "copy_from": None, "writes": []})
    for label, hashes in (("//bazel:checked_logic", "logic.hashes"), ("//bazel:checked_linux_logic", "linux_logic.hashes")):
        logic = ["logic", "--logic-hashes", hashes, "--logic", "std=antt/lib/src", "--logic", "native=antt/lib/native/src"]
        if "linux" in label:
            logic += ["--logic", "RattleLinuxHost=logic/linux/host/src"]
        recipe.append({"label": label, "mnemonic": "RattleLogic", "args": logic, "copy_from": None, "writes": []})
    write(kit / "recipe.json", json.dumps(recipe))
    write(kit / "logic.hashes", "std x\n")
    write(kit / "linux_logic.hashes", "std x\n")
    write(kit / "source/antt/lib/src/Lib.antt", "-- logic\n")
    write(kit / "source/antt/lib/native/src/Lib.antt", "-- native\n")
    write(kit / "source/logic/linux/host/src/Lib.antt", "-- host\n")
    write(kit / "prebuilt/checked_logic/libraries", "x")
    write(kit / "prebuilt/checked_linux_logic/libraries", "x")
    for name in LIBRARY:
        for ext in ("rti", "rtc", "rtb", "contracts", "contracts.below", "contracts.layouts",
                    "contracts.records", "theorem", "typing"):
            write(kit / "prebuilt/library" / name / ("%s.%s" % (name, ext)), "%s %s" % (name, ext))
    seal(compiler)
    return kit


def seal(compiler):
    """Writes KIT.json for what prove/ holds now, for the stand-in compiler."""
    kit = Path(compiler) / "prove"
    files = {}
    for base, _, names in os.walk(kit):
        for n in names:
            p = Path(base) / n
            rel = p.relative_to(kit).as_posix()
            if rel != "KIT.json":
                files[rel] = [p.stat().st_size, sha(p.read_bytes())]
    exe = Path(compiler) / cargo_rattle.compiler_names()[0]
    data = {"format": 1, "compiler_sha256": sha(exe.read_bytes()), "library": LIBRARY, "files": files}
    write(kit / "KIT.json", json.dumps(data))


class Exec:
    """The stand-in for `_prove_exec`: records each command and writes what that step writes."""

    def __init__(self):
        self.calls = []
        self.fail_on = None  # a step name, like `theorem`
        self.fail_at = None  # the number of the call that fails
        self.silent_on = None  # a step that ends with status 0 and writes nothing

    def __call__(self, command, cwd, env, what):
        self.calls.append((list(command), Path(cwd)))
        step = command[1]
        if step == self.fail_on or self.fail_at == len(self.calls):
            return 1, "", "error: `small` has goals that its tactic doesn't prove\n"
        if step == self.silent_on:
            return 0, "", ""
        for flag in ("--output", "--codegen-output", "--export-output"):
            if flag in command:
                path = Path(command[command.index(flag) + 1])
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"out")
                if step == "contracts" and flag == "--output":
                    for suffix in (".below", ".layouts", ".records"):
                        Path(str(path) + suffix).write_bytes(b"out")
        return 0, "", ""

    def steps(self):
        return [c[1] for c, _ in self.calls]

    def words(self, i, flag):
        c = self.calls[i][0]
        return [c[j + 1] for j, w in enumerate(c) if w == flag]


class ProveBase(Base):
    def setUp(self):
        super().setUp()
        self.kit = make_kit(self.compiler)
        self.exec = Exec()
        patcher = mock.patch.object(cargo_rattle, "_prove_exec", self.exec)
        patcher.start()
        self.addCleanup(patcher.stop)

    def package(self, folder, crates, name="app"):
        """A package: `crates` is {name: (kind, deps, {file: text})}."""
        folder = Path(folder)
        entries = {}
        for crate, (kind, deps, files) in crates.items():
            entries[crate] = {"path": "crates/" + crate, "deps": deps}
            root = "main.rt" if kind == "bin" else "lib.rt"
            write(folder / "crates" / crate / "src" / root, "fn f() {}\n")
            for rel, text in files.items():
                write(folder / "crates" / crate / rel, text)
        write(folder / "Rattle.json", json.dumps({"name": name, "version": "0.1.0", "crates": entries}))
        return folder

    def prove(self, folder, *extra):
        return self.run_in(folder, "prove", "--compiler", str(self.compiler), *extra)


class Steps(ProveBase):
    def test_a_library_runs_the_steps_of_the_rules_in_order(self):
        pkg = self.package(self.work / "p", {"sift": ("lib", ["std"], {
            "specs/Lib.antt": "-- s\n", "proofs/Lib.antt": "-- p\n", "proofs/Invariants.antt": "-- i\n"})})
        status, out, err = self.prove(pkg)
        self.assertEqual(status, 0, err)
        self.assertEqual(self.exec.steps(), ["interface", "theorem", "contracts", "theorem", "typing"])
        self.assertIn("Proved `sift`", err)
        # the tests' theorem has the proofs, the specs and --tests; the crate's own has --contracts of its own
        tests = self.exec.calls[1][0]
        self.assertIn("--tests", tests)
        self.assertEqual(self.exec.words(1, "--spec")[0].split("=")[0], "Lib.antt")
        self.assertEqual([w.split("=")[0] for w in self.exec.words(1, "--antt")], ["Invariants.antt", "Lib.antt"])
        self.assertEqual(self.exec.words(2, "--library-crates"), [",".join(LIBRARY)])
        contracts = [Path(c).name for c in self.exec.words(2, "--contracts")]
        self.assertEqual(contracts, ["%s.contracts" % n for n in LIBRARY])
        own = [Path(c).name for c in self.exec.words(3, "--contracts")]
        self.assertEqual(own[-1], "sift.contracts")
        typing = [Path(c).name for c in self.exec.words(4, "--contracts")]
        self.assertEqual(typing, ["%s.contracts" % n for n in LIBRARY])
        self.assertIn("--untracked", self.exec.calls[3][0])

    def test_every_step_gets_the_logic_of_the_kit_and_a_checked_logic(self):
        pkg = self.package(self.work / "p", {"sift": ("lib", ["std"], {})})
        self.assertEqual(self.prove(pkg)[0], 0)
        for i in (1, 2, 3, 4):
            self.assertEqual(Path(self.exec.words(i, "--logic-hashes")[0]).name, "logic.hashes")
            self.assertEqual(Path(self.exec.words(i, "--checked-logic")[0]).name, "checked_logic")
            logic = self.exec.words(i, "--logic")
            self.assertTrue(all(str(self.kit / "source") in w for w in logic), logic)

    def test_a_crate_that_names_another_gets_its_contracts_and_comes_after_it(self):
        pkg = self.package(self.work / "p", {
            "app_b": ("lib", ["std", "app_a"], {}), "app_a": ("lib", ["std"], {})})
        self.assertEqual(self.prove(pkg)[0], 0)
        names = [Path(c[c.index("--output") + 1]).name for c, _ in self.exec.calls if c[1] == "interface"]
        self.assertEqual(names, ["app_a.rti", "app_b.rti"])
        b_contracts = [c for c, _ in self.exec.calls if c[1] == "contracts" and "app_b" in c]
        self.assertIn("app_a.contracts", [Path(w).name for w in b_contracts[0]])
        typing = [c for c, _ in self.exec.calls if c[1] == "typing" and "app_b" in c][0]
        order = [Path(w).name for w in typing if w.endswith(".contracts")]
        self.assertEqual(order, ["%s.contracts" % n for n in LIBRARY] + ["app_a.contracts"])

    def test_a_program_gets_a_verdict_over_the_theorems_in_postorder(self):
        pkg = self.package(self.work / "p", {"app": ("bin", ["std"], {})})
        status, out, err = self.prove(pkg)
        self.assertEqual(status, 0, err)
        self.assertEqual(self.exec.steps(), ["interface", "bodies", "theorem", "theorem", "verdict"])
        verdict = self.exec.calls[-1][0]
        self.assertEqual(Path(self.exec.words(4, "--logic-hashes")[0]).name, "linux_logic.hashes")
        theorems = [Path(w).name for w in verdict if w.endswith(".theorem")]
        self.assertEqual(theorems, ["%s.theorem" % n for n in LIBRARY] + ["app.theorem"])
        self.assertEqual(len(self.exec.words(4, "--bodies")), len(LIBRARY) + 1)
        self.assertTrue((pkg / "target" / "prove" / "bin" / "app").is_file())


class Refusals(ProveBase):
    def prove_refused(self, pkg, text, status=1):
        got, out, err = self.prove(pkg)
        self.assertEqual(got, status, err)
        self.assertIn(text, err)
        self.assertNotIn("Proved", err)
        return err

    def lib(self, **settings):
        pkg = self.package(self.work / "p", {"sift": ("lib", ["std"], {})})
        if settings:
            data = json.loads((pkg / "Rattle.json").read_text())
            data["crates"]["sift"].update(settings)
            (pkg / "Rattle.json").write_text(json.dumps(data))
        return pkg

    def test_a_compiler_package_with_no_kit_cannot_prove(self):
        (self.kit / "KIT.json").unlink()
        self.prove_refused(self.lib(), "no proof kit")
        self.assertEqual(self.exec.calls, [])

    def test_a_file_that_differs_from_the_kit_is_refused(self):
        (self.kit / "prebuilt/library/core/core.contracts").write_bytes(b"changed")
        self.prove_refused(self.lib(), "core.contracts has another size")
        self.assertEqual(self.exec.calls, [])

    def test_a_file_with_the_same_size_and_other_bytes_is_refused(self):
        file = self.kit / "prebuilt/library/std/std.theorem"
        size = file.stat().st_size
        file.write_bytes(b"x" * size)
        self.prove_refused(self.lib(), "std.theorem differs from the proof kit's hash")
        self.assertEqual(self.exec.calls, [])

    def test_a_missing_file_is_refused(self):
        (self.kit / "prebuilt/library/heap/heap.typing").unlink()
        self.prove_refused(self.lib(), "heap.typing is missing")

    def test_a_file_that_the_kit_does_not_list_is_refused(self):
        write(self.kit / "source/antt/lib/src/Extra.antt", "-- planted\n")
        self.prove_refused(self.lib(), "does not list")

    def test_a_kit_of_another_compiler_is_refused(self):
        (self.compiler / cargo_rattle.compiler_names()[0]).write_bytes(b"another compiler")
        self.prove_refused(self.lib(), "for another compiler")

    def test_a_failing_step_stops_the_proof_and_says_nothing_of_proved(self):
        self.exec.fail_on = "contracts"
        err = self.prove_refused(self.lib(), "nothing is proved", status=101)
        self.assertIn("has goals that its tactic doesn't prove", err)
        self.assertEqual(self.exec.steps(), ["interface", "theorem", "contracts"])

    def test_the_theorem_of_the_tests_counts(self):
        self.exec.fail_at = 2
        self.prove_refused(self.lib(), "theorem of the tests of `sift` failed", status=101)

    def test_a_step_with_status_0_and_no_output_is_not_a_yes(self):
        self.exec.silent_on = "typing"
        self.prove_refused(self.lib(), "made no sift.typing", status=101)

    def test_a_setting_that_prove_does_not_know_is_refused_before_any_step(self):
        for key, value in (("unproved", ["m"]), ("axioms", ["Prim.Axiom.lem"]), ("sliced", True),
                           ("const_eval", True), ("test_deps", []), ("unproved_tests", [])):
            with self.subTest(key):
                self.exec.calls.clear()
                self.prove_refused(self.lib(**{key: value}), "does not support yet")
                self.assertEqual(self.exec.calls, [])

    def test_settings_that_change_only_time_are_allowed(self):
        self.assertEqual(self.prove(self.lib(large=True, threads=4, proof_megabytes=9000))[0], 0)

    def test_a_crate_that_needs_a_library_crate_the_kit_lacks_is_refused(self):
        pkg = self.package(self.work / "p", {"sift": ("lib", ["std", "arena"], {})})
        # `arena` is neither a crate of the package nor of the kit
        got, out, err = self.prove(pkg)
        self.assertNotEqual(got, 0)
        self.assertNotIn("Proved", err)

    def test_a_link_in_a_crate_is_refused(self):
        pkg = self.lib()
        link = pkg / "crates/sift/proofs"
        link.mkdir(parents=True)
        try:
            os.symlink(pkg / "Rattle.json", link / "Lib.antt")
        except (OSError, NotImplementedError, AttributeError):
            self.skipTest("no symbolic links here")
        self.prove_refused(pkg, "symbolic link")

    def test_a_file_that_is_not_antt_in_proofs_is_refused(self):
        pkg = self.lib()
        write(pkg / "crates/sift/proofs/notes.txt", "x")
        self.prove_refused(pkg, "may have only .antt files")

    def test_windows_has_nothing_to_prove_with(self):
        with mock.patch.object(cargo_rattle, "IS_WINDOWS", True):
            got, out, err = self.run_in(self.lib(), "prove", "--compiler", str(self.compiler))
        self.assertNotEqual(got, 0)
        self.assertNotIn("Proved", err)

    def test_check_kit_alone_says_only_that_the_files_are_whole(self):
        got, out, err = self.run_in(self.work, "prove", "--check-kit", "--compiler", str(self.compiler))
        self.assertEqual(got, 0, err)
        self.assertIn("Checked", err)
        self.assertNotIn("Proved", err)


class Controls(ProveBase):
    """Each plants a fault in `prove` itself, and shows that the test above it would then fail."""

    def test_without_the_hash_check_a_changed_file_would_get_a_yes(self):
        (self.kit / "prebuilt/library/core/core.contracts").write_bytes(b"changed")
        with mock.patch.object(cargo_rattle.Kit, "verify", lambda self, say_to=None: None):
            got, out, err = self.run_in(self.work, "prove", "--compiler", str(self.compiler))
        # no package here: the point is that verify() is what stands between the file and the steps
        self.assertTrue(got != 0 or "Proved" not in err)
        pkg = self.package(self.work / "q", {"sift": ("lib", ["std"], {})})
        with mock.patch.object(cargo_rattle.Kit, "verify", lambda self, say_to=None: None):
            got, out, err = self.prove(pkg)
        self.assertEqual(got, 0)
        self.assertIn("Proved", err)  # the planted fault is a yes: so the real tests above need the check

    def test_without_the_output_check_a_silent_step_would_get_a_yes(self):
        self.exec.silent_on = "typing"
        pkg = self.package(self.work / "q", {"sift": ("lib", ["std"], {})})
        real = cargo_rattle.Prove.run_step

        def no_check(self, argv, cwd, what, outputs):
            return real(self, argv, cwd, what, [])

        with mock.patch.object(cargo_rattle.Prove, "run_step", no_check):
            got, out, err = self.prove(pkg)
        self.assertEqual(got, 0)
        self.assertIn("Proved", err)


@unittest.skipUnless(os.environ.get("RATTLE_COMPILER") and
                     (Path(os.environ.get("RATTLE_COMPILER", ".")) / "prove" / "KIT.json").is_file(),
                     "needs $RATTLE_COMPILER, a compiler package with a prove/ folder")
class Real(unittest.TestCase):
    def test_the_proof_kit_of_the_package_is_whole(self):
        compiler = cargo_rattle._named_compiler(os.environ["RATTLE_COMPILER"], "$RATTLE_COMPILER")
        cargo_rattle.Kit.load(compiler)


if __name__ == "__main__":
    unittest.main()
