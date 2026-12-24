# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""`prove --recheck` replays the recipe of the proof kit. A recipe is read first: each step is the one that its name says
and leaves nothing out, and each result that it takes was made by a step before it.

Run: python3 -m unittest discover -s tests -v
"""

import copy
import json
import os
import unittest
from pathlib import Path

import test_prove
from test_cargo_rattle import cargo_rattle

BIN = "bazel-out/k8-fastbuild/bin"
LOGIC = BIN + "/bazel/checked_logic"


def step(mnemonic, label, args, writes, copy_from=None):
    return {"mnemonic": mnemonic, "label": label, "args": args, "writes": writes, "copy_from": copy_from}


def recipe():
    """The steps of the logic and of two crates of the library, in the form that a kit has them."""
    steps = [step("RattleLogic", "//bazel:checked_logic", ["logic", "--output", LOGIC, "--logic", "std=antt/lib/src"], [LOGIC]),
             step("RattleLogic", "//bazel:checked_linux_logic", ["logic", "--output", BIN + "/bazel/checked_linux_logic"],
                  [BIN + "/bazel/checked_linux_logic"], LOGIC)]
    for name, below in (("core", None), ("alloc", "core")):
        def at(ext, crate=name):
            return "%s/library/%s/%s.%s" % (BIN, crate, crate, ext)
        label, root = "//library/%s:%s" % (name, name), "library/%s/src/lib.rt" % name
        faces = ["--interface", at("rti", below), "--codegen-interface", at("rtc", below)] if below else []
        under = ["--contracts", at("contracts", below)] if below else []
        steps += [
            step("RattleInterface", label, ["interface", "--output", at("rti"), "--codegen-output", at("rtc")] + faces + [root],
                 [at("rtc"), at("rti")]),
            step("RattleBodies", label, ["bodies", "--output", at("rtb"), "--export-output", at("rtg")] + faces + [root],
                 [at("rtb"), at("rtg")]),
            step("RattleContracts", label, ["contracts", "--output", at("contracts"), "--checked-logic", LOGIC] + faces + under + [root],
                 [at("contracts"), at("contracts.below"), at("contracts.cache")]),
            step("RattleTheorem", label, ["theorem", "--output", at("theorem"), "--checked-logic", LOGIC] + faces + under
                 + ["--contracts", at("contracts"), "--unproved-module", "mem-unproved", root], [at("theorem"), at("theorem.cache")]),
            step("RattleTyping", label, ["typing", "--output", at("typing"), "--checked-logic", LOGIC] + under
                 + [at("theorem"), "--sliced"], [at("typing"), at("typing.cache")])]
    return steps


class Recipe(unittest.TestCase):
    def changed(self, change):
        steps = copy.deepcopy(recipe())
        change(steps, {(s["mnemonic"], s["label"].rpartition(":")[2]): s for s in steps})
        return cargo_rattle.recipe_problem(steps)

    def test_a_whole_recipe_is_one_to_recheck_by(self):
        self.assertIsNone(cargo_rattle.recipe_problem(recipe()))

    def test_a_result_that_no_step_made_is_told(self):
        brought = "library/core/kept.contracts"
        self.assertIn(brought, self.changed(lambda steps, by: by["RattleTheorem", "alloc"]["args"].extend(["--contracts", brought])))
        self.assertIn("kept.theorem", self.changed(lambda steps, by: by["RattleTyping", "core"]["args"].append("library/core/kept.theorem")))
        self.assertIn("antt/kept", self.changed(lambda steps, by: by["RattleLogic", "checked_linux_logic"].update(copy_from="antt/kept")))
        self.assertIn("which no step before it made", self.changed(lambda steps, by: steps.remove(by["RattleContracts", "core"])))

    def test_a_step_that_is_another_or_checks_less_is_told(self):
        self.assertIn("runs `interface`", self.changed(lambda steps, by: by["RattleTheorem", "core"]["args"].__setitem__(0, "interface")))
        for option in ("--unproved", "--only", "--trial", "--axiom"):
            self.assertIn("`%s`" % option, self.changed(lambda steps, by: by["RattleTheorem", "core"]["args"].append(option)))

    def test_a_file_that_is_no_output_of_its_step_is_told(self):
        self.assertIn("is no output of the step", self.changed(
            lambda steps, by: by["RattleInterface", "core"]["writes"].append(BIN + "/library/core/core.theorem")))


class Command(test_prove.ProveBase):
    def test_recheck_reads_the_recipe_before_its_first_step(self):
        steps = json.loads((self.kit / "recipe.json").read_text(encoding="utf-8"))
        self.assertIsNotNone(cargo_rattle.recipe_problem(steps))  # the stand-in's recipe takes what no step made
        folder = self.package(self.work / "p", {"p": ("lib", ["std"], {})})
        status, _, err = self.prove(folder, "--recheck")
        self.assertEqual(status, 1, err)
        self.assertIn("is not one to recheck by", err)
        self.assertEqual(self.exec.steps(), [])
        self.assertEqual(self.prove(folder)[0], 0)


@test_prove.REAL
class RealRecipe(unittest.TestCase):
    def test_the_recipe_of_the_package_is_one_to_recheck_by(self):
        steps = json.loads((Path(os.environ["RATTLE_COMPILER"]) / "prove/recipe.json").read_text(encoding="utf-8"))
        self.assertIsNone(cargo_rattle.recipe_problem(steps))


if __name__ == "__main__":
    unittest.main()
