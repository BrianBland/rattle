# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Tests of contract_survey.py: python3 -B .github/scripts/test_contract_survey.py"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import contract_survey as survey  # noqa: E402

SAMPLE = """
// pub fn commented() {}
pub trait Tr { fn a(&self) -> u8; }
impl Tr for u8 { fn a(&self) -> u8 { 1 } }
impl<T> Vec<T> {
    pub fn push(&mut self, v: T)
        requires { 0 < 1 }
        ensures { self.new ≡ self.old ++ [v] }
    { let _s = "pub fn in_string() {}"; fn inner() {} }
    pub fn len(&self) -> usize ensures { length self.now ≤ 3 } { 3 }
    pub fn first(&self) -> usize ensures { length self.now ≤ 3 } { 3 }
    pub fn last(&self) -> usize ensures { result ≡ 3 } { 3 }
    pub fn bare(&self) -> usize { 3 }
    pub fn model(&self) -> usize ghost m: { specs.Model } ensures* { result-model ≡ m } { 3 }
    pub fn log(&self) -> usize
        requires io { 0 < 1 }
        always io { specs.Follows io.log }
        spec { λ run. limited_to run }
        ensures io { specs.Opens result }
    { 3 }
    pub(crate) fn hidden(&self) -> usize { 3 }
}
pub fn declared(x: usize) -> usize;
macro_rules! m { ($x:ty) => { impl $x { pub fn q(&self) -> u8 { 1 } } } }
pub fn free(x: &mut u8) -> () ensures { x.new ≡ x.old } { }
"""


def by_name(fns):
    return {f.name: f for f in fns}


class SurveyTests(unittest.TestCase):
    def setUp(self):
        self.fns = by_name(survey.parse(SAMPLE, "x.rt"))

    def test_groups(self):
        g = {n: f.group for n, f in self.fns.items()}
        self.assertEqual(g["a"], "trait")
        self.assertEqual(g["push"], "method")
        self.assertEqual(g["hidden"], "private")
        self.assertEqual(g["inner"], "private")
        self.assertEqual(g["q"], "macro")
        self.assertEqual(g["declared"], "foreign")
        self.assertEqual(g["free"], "free")

    def test_comments_and_strings_are_skipped(self):
        self.assertNotIn("commented", self.fns)
        self.assertNotIn("in_string", self.fns)

    def test_states(self):
        s = {n: f.state for n, f in self.fns.items()}
        self.assertEqual(s["push"], "stated")
        self.assertEqual(s["len"], "silent")  # it speaks of `self`, not of `result`
        self.assertEqual(s["first"], "silent")
        self.assertEqual(s["last"], "stated")
        self.assertEqual(s["log"], "stated")  # clauses `always` and `spec` come first
        self.assertEqual(s["bare"], "none")
        self.assertEqual(s["model"], "stated")  # `result-model` counts
        self.assertEqual(s["free"], "stated")  # returns (): no result to state

    def test_calls_count_names(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "a.rs"), "w", encoding="utf-8") as f:
                f.write("fn main() { v.push(1); Vec::push(&mut v, 2); // v.push(3)\n let s = \"x.push(4)\"; }")
            calls = survey.count_calls([d])
            self.assertEqual(calls.dot.get("push"), 1)
            self.assertEqual(calls.qual.get(("Vec", "push")), 1)

    def test_owner_of_an_impl(self):
        self.assertEqual(self.fns["push"].owner, "Vec")
        self.assertEqual(self.fns["a"].owner, "u8")
        self.assertEqual(survey.owner_of("impl<'a, T> Tr for &'a mut Foo<T> where T: Copy"), "Foo")
        self.assertEqual(survey.owner_of("impl<T> [T]"), "slice")

    def test_the_library_is_read_once_through_links(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "core", "src"))
            os.makedirs(os.path.join(d, "other"))
            with open(os.path.join(d, "other", "a.rt"), "w", encoding="utf-8") as f:
                f.write("pub fn one() {}")
            try:
                os.symlink(os.path.join(d, "other", "a.rt"), os.path.join(d, "core", "src", "a.rt"))
            except (OSError, NotImplementedError):
                self.skipTest("no symlinks here")
            with open(os.path.join(d, "core", "src", "b.rt"), "w", encoding="utf-8") as f:
                f.write("pub fn two() {}")
            names = sorted(f.name for f in survey.survey(d))
            self.assertEqual(names, ["one", "two"])


if __name__ == "__main__":
    unittest.main()
