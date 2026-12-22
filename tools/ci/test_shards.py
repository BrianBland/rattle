# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""shards.py: every test program runs in exactly one shard, and the shards are even."""
import re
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
        m = S.shard_matrix(["a"], {"antt": {"a": 2.5 * S.SHARD_SECONDS}})
        self.assertEqual([e["shard"] for e in m["include"]], [1, 2, 3])
        self.assertTrue(all(e["of"] == 3 for e in m["include"]))


BIG = {"units": {"a::lib": 1500, "a::test/t1": 40, "a::test/t2": 40, "b::lib": 30}, "tests": {"a::lib": 6000, "a::test/t1": 3}}


class Pieces(unittest.TestCase):
    """A program of thousands of tests is cut by test name, and the pieces together are the program."""

    def test_a_long_program_with_many_tests_is_cut_and_nothing_else_is(self):
        self.assertEqual(S.pieces_of("a::lib", BIG), 5)   # 1500 s in pieces of about 300
        self.assertEqual(S.pieces_of("b::lib", BIG), 1)                      # short
        self.assertEqual(S.pieces_of("a::doc", {"units": {"a::doc": 900}, "tests": {"a::doc": 900}}), 1)
        self.assertEqual(S.pieces_of("c::lib", BIG), 1)                      # never timed
        long_one = {"units": {"a::test/t1": 5000}, "tests": {"a::test/t1": 3}}
        self.assertEqual(S.pieces_of("a::test/t1", long_one), 1)            # three tests cannot be cut: it stays one program
        self.assertEqual(S.pieces_of("a::lib", {"units": {"a::lib": 5000}, "tests": {"a::lib": 10 ** 6}}), S.MAX_PIECES)

    def test_a_program_that_can_be_cut_is_no_longer_left_to_the_merge_queue(self):
        self.assertNotIn("a::lib", S.queue_only(BIG))
        self.assertIn("a::test/t1", S.queue_only({"units": {"a::test/t1": 900}, "tests": {"a::test/t1": 3}}))

    def test_the_pieces_weigh_what_the_program_weighs(self):
        units = S.with_pieces(S.unit_names(META, {"a"}) , BIG)
        pieces = [u for u in units if u.startswith("a::lib@")]
        self.assertEqual(len(pieces), 5)
        w = S.weights_for(pieces, BIG)
        self.assertAlmostEqual(sum(w.values()), 1500)

    def test_the_big_program_runs_once_over_all_shards_whole_or_as_each_piece(self):
        times = {**BIG, "units": {**BIG["units"], "a::doc": 2, "a::test/t3": 10, "a::test/t4": 10, "a::test/t5": 10}}
        for n in (1, 2, 3, 4, 6, 9):
            lines = [line for i in range(1, n + 1) for line in S.commands(META, ["a"], times, i, n)]
            pieces = sorted(int(k) for k, of in re.findall(r"--unit a::lib --shard (\d+)/(\d+)", " ".join(lines)))
            ofs = {of for _, of in re.findall(r"--unit a::lib --shard (\d+)/(\d+)", " ".join(lines))}
            # whole: a cargo call that names the crate alone, or its --lib
            whole_runs = sum(1 for l in lines if re.search(r"-p a( --lib|$)", l) or re.search(r"-p a .*--lib", l))
            if pieces:
                self.assertEqual(pieces, [1, 2, 3, 4, 5], n)
                self.assertEqual(ofs, {"5"}, n)
                self.assertEqual(whole_runs, 0, n)
            else:
                self.assertEqual(whole_runs, 1, n)

    def test_a_shard_that_holds_all_pieces_of_a_program_runs_it_whole(self):
        lines = S.commands(META, ["a"], BIG, 1, 1)
        self.assertEqual(lines, ["cargo test --locked --no-fail-fast -p a"])

    def test_the_pieces_cover_every_test_name_once(self):
        for count in (0, 1, 7, 100, 6312):
            names = sorted(f"m{n % 13}::t{n}" for n in range(count))
            for n in (1, 2, 5, 8):
                got = [name for k in range(1, n + 1) for name in S.cut_of(names, k, n)]
                self.assertEqual(sorted(got), names, (count, n))
                self.assertEqual(len(got), len(set(got)))

    def test_the_pieces_are_of_even_size(self):
        names = [f"t{n:05d}" for n in range(6312)]
        sizes = [len(S.cut_of(names, k, 5)) for k in range(1, 6)]
        self.assertLessEqual(max(sizes) - min(sizes), 1)

    def test_names_are_batched_to_fit_a_command_line_and_none_is_lost(self):
        names = [f"module::{n:04d}_" + "x" * 50 for n in range(2000)]
        batches = list(S.name_batches(names, 5000))
        self.assertEqual([x for b in batches for x in b], names)
        self.assertTrue(all(sum(len(x) + 1 for x in b) <= 5000 for b in batches))
        self.assertGreater(len(batches), 10)
        self.assertEqual(list(S.name_batches([])), [])

    def test_a_piece_runs_its_names_with_exact_and_fails_when_a_test_fails(self):
        names = [f"t{n:03d}" for n in range(50)]
        calls = []

        def fake_run(line, cwd=None):
            calls.append(line)
            return type("R", (), {"returncode": 1 if "t003" in line else 0})()
        old = (S.test_names, S.subprocess.run)
        S.test_names = lambda *a: names
        S.subprocess.run = fake_run
        try:
            ran, bad = [], []
            for k in (1, 2, 3):
                calls.clear()
                bad.append(S.run_piece("antt", "a::lib", k, 3))
                for line in calls:
                    self.assertIn("--exact", line)
                    self.assertEqual(line[line.index("--") + 1], "--exact")
                    ran += line[line.index("--exact") + 1:]
        finally:
            S.test_names, S.subprocess.run = old
        self.assertEqual(sorted(ran), names)
        self.assertEqual(bad, [1, 0, 0] if "t003" in S.cut_of(names, 1, 3) else bad)
        self.assertEqual(sum(bad), 1)

    def test_a_piece_of_a_program_that_cannot_be_listed_fails_and_never_passes_empty(self):
        old = S.test_names
        S.test_names = lambda *a: []
        try:
            self.assertEqual(S.run_piece("antt", "a::lib", 1, 3), 1)
        finally:
            S.test_names = old

    def test_the_list_is_read_from_the_harnesss_terse_format(self):
        out = "a::one: test\nb::two: test\nsome bench: benchmark\n\n3 tests, 1 benchmarks\n"
        old = S.subprocess.run
        S.subprocess.run = lambda *a, **k: type("R", (), {"returncode": 0, "stdout": out, "stderr": ""})()
        try:
            self.assertEqual(S.test_names("antt", "a", ["--lib"]), ["a::one", "b::two"])
        finally:
            S.subprocess.run = old

    def test_the_slow_tests_are_spread_over_the_pieces_and_every_test_is_still_run_once(self):
        names = sorted(f"m::t{n:04d}" for n in range(500))
        slow = {f"m::t{n:04d}": 600.0 - n for n in range(0, 500, 25)}   # twenty slow ones
        slow["m::gone"] = 999.0                                           # a test that no longer exists is ignored
        for n in (1, 2, 3, 5, 8):
            got = [name for k in range(1, n + 1) for name in S.cut_of(names, k, n, slow)]
            self.assertEqual(sorted(got), names, n)
            if n > 1:
                load = [sum(slow.get(x, 0) for x in S.cut_of(names, k, n, slow)) for k in range(1, n + 1)]
                self.assertLessEqual(max(load), sum(load) / n + 150, (n, load))   # no piece is a whole slow test above the mean
        # without the list of slow tests the same tests would pile up: every 25th name lands on the same piece
        plain = [sum(slow.get(x, 0) for x in S.cut_of(names, k, 5)) for k in range(1, 6)]
        self.assertGreater(max(plain) - min(plain), 500)


if __name__ == "__main__":
    unittest.main()
