# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""shards.py: every test program runs in exactly one shard, and the shards are even."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import shards as S  # noqa: E402


def pkg(name, tests=(), lib=True, doc=True, bins=()):
    targets = []
    if lib:
        targets.append({"name": name, "kind": ["lib"], "test": True, "doctest": doc})
    targets += [{"name": t, "kind": ["test"], "test": True} for t in tests]
    targets += [{"name": b, "kind": ["bin"], "test": True} for b in bins]
    return {"name": name, "targets": targets}


META = {"packages": [pkg("a", ["t1", "t2", "t3", "t4", "t5"]), pkg("b", ["u1"], bins=["tool"]), pkg("c", lib=False, tests=["x"])]}
TIMES = {"units": {"a::test/t1": 100, "a::test/t2": 90, "a::test/t3": 60, "a::test/t4": 50, "a::test/t5": 10, "a::lib": 30,
                   "a::doc": 5, "b::lib": 1, "b::doc": 1, "b::test/u1": 20, "b::bin/tool": 2, "c::test/x": 70}}


class Shards(unittest.TestCase):
    def test_the_units_of_a_crate_are_its_programs(self):
        self.assertEqual(S.unit_names(META, {"b"}), ["b::bin/tool", "b::doc", "b::lib", "b::test/u1"])
        self.assertEqual(S.unit_names(META, {"c"}), ["c::test/x"])

    def test_every_unit_lands_in_exactly_one_shard(self):
        units = S.unit_names(META, {"a", "b", "c"})
        for n in (1, 2, 3, 5, 9):
            placed = S.lpt(S.weights_for(units, TIMES), n)
            flat = [u for shard in placed for u in shard]
            self.assertEqual(sorted(flat), units, n)

    def test_the_split_is_even_by_time(self):
        units = S.unit_names(META, {"a", "b", "c"})
        w = S.weights_for(units, TIMES)
        loads = [sum(w[u] for u in shard) for shard in S.lpt(w, 3)]
        self.assertLessEqual(max(loads) - min(loads), 100)   # the longest unit
        self.assertLess(max(loads), 1.34 * sum(w.values()) / 3 + 1)

    def test_a_unit_without_a_time_gets_the_median_never_zero(self):
        units = S.unit_names(META, {"a"}) + ["a::test/new"]
        w = S.weights_for(units, TIMES)
        self.assertGreater(w["a::test/new"], 0)
        self.assertEqual(w["a::test/new"], S.statistics.median([TIMES["units"][u] for u in units if u in TIMES["units"]]))

    def test_with_no_timings_at_all_every_unit_still_runs(self):
        units = S.unit_names(META, {"a", "b", "c"})
        placed = S.lpt(S.weights_for(units, {}), 4)
        self.assertEqual(sorted(u for s in placed for u in s), units)

    def test_the_commands_of_all_shards_together_run_every_program(self):
        crates = ["a", "b", "c"]
        seen = []
        for i in (1, 2, 3):
            seen += S.commands(META, crates, TIMES, i, 3)
        text = " ".join(seen)
        for flag in ("--test t1", "--test t2", "--test t3", "--test t4", "--test t5", "--test u1", "--bin tool"):
            self.assertIn(flag, text)
        self.assertIn("-p c", text)   # c has one program and is run whole
        self.assertEqual(text.count("--lib"), 2)   # a and b
        self.assertEqual(text.count("--doc"), 2)

    def test_the_doc_tests_never_share_a_cargo_call_with_other_targets(self):
        # the first real run failed with: error: can't mix --doc with other target selecting options
        for n in (1, 2, 3, 5):
            for i in range(1, n + 1):
                for line in S.commands(META, ["a", "b", "c"], TIMES, i, n):
                    if "--doc" in line:
                        self.assertNotRegex(line, r"--(test|lib|bin)\b", line)

    def test_a_program_too_long_for_a_pull_request_is_left_to_the_merge_queue(self):
        times = {"units": {"a::test/t1": 30, "a::lib": 900, "b::lib": 10}}
        self.assertEqual(S.queue_only(times), {"a::lib"})
        # and it does not make the shards more numerous
        self.assertEqual(S.shard_matrix(["a"], {**times, "antt": {"a": 930}}), S.shard_matrix(["a"], {"antt": {"a": 30}}))

    def test_a_crate_that_fits_one_shard_is_run_whole(self):
        self.assertEqual(S.commands(META, ["b"], TIMES, 1, 1), ["cargo test --locked --no-fail-fast -p b"])

    def test_a_skipped_program_is_left_out_and_the_crate_is_then_named_by_its_programs(self):
        lines = S.commands(META, ["b"], TIMES, 1, 1, skip={"b::test/u1"})
        self.assertEqual(len(lines), 2)   # the targets, and the doc tests on a call of their own
        self.assertNotIn("u1", " ".join(lines))
        self.assertIn("--bin tool", lines[0])

    def test_landing_skip_is_read_from_devloop(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "devloop.sh").write_text("X=1\nLANDING_SKIP=(antt:schedule_oracle antt:incremental_oracle\n  antt-elab:beneath)\nY=2\n")
            self.assertEqual(S.landing_skip(tmp), {"antt::test/schedule_oracle", "antt::test/incremental_oracle", "antt-elab::test/beneath"})
            self.assertEqual(S.landing_skip(Path(tmp, "none")), set())

    def test_the_real_devloop_has_a_skip_list(self):
        root = Path(__file__).resolve().parents[2] / "antt"
        if (root / "devloop.sh").is_file():
            self.assertIn("antt::test/schedule_oracle", S.landing_skip(root))

    def test_the_number_of_shards_follows_the_time_and_is_bounded(self):
        self.assertEqual(S.shard_count(10), 1)
        self.assertEqual(S.shard_count(S.SHARD_SECONDS * 2.5), 3)
        self.assertEqual(S.shard_count(10 ** 6), S.MAX_SHARDS)

    def test_the_matrix_always_has_one_entry(self):
        self.assertEqual(S.shard_matrix([], {}), {"include": [{"shard": 1, "of": 1}]})
        m = S.shard_matrix(["a"], {"antt": {"a": 1000}})
        self.assertEqual([e["shard"] for e in m["include"]], [1, 2, 3])
        self.assertTrue(all(e["of"] == 3 for e in m["include"]))


if __name__ == "__main__":
    unittest.main()
