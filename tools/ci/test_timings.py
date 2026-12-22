# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import timings as T

LOG = """\
     Running unittests src/lib.rs (/w/target/debug/build/antt-core/0123456789abcdef/out/antt_core-0123456789abcdef)
running 2 tests
test result: ok. 2 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 1.50s
     Running tests/a_test.rs (/w/target/debug/build/antt/0123456789abcdef/out/a_test-0123456789abcdef)
test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 12.25s
     Running unittests src/main.rs (/w/target/debug/build/agda2antt/0123456789abcdef/out/agda2antt-0123456789abcdef)
test result: ok. 3 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.50s
   Doc-tests antt_core
test result: ok. 0 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.20s
"""


class Timings(unittest.TestCase):
    def test_each_program_gets_the_seconds_printed_after_it(self):
        self.assertEqual(T.parse(LOG), {"antt-core::lib": 1.5, "antt::test/a_test": 12.25,
                                        "agda2antt::bin/agda2antt": 0.5, "antt-core::doc": 0.2})

    def test_a_program_that_never_finished_is_not_given_the_next_ones_time(self):
        log = LOG.replace("finished in 1.50s", "FAILED")
        got = T.parse(log)
        self.assertNotIn("antt-core::lib", got)
        self.assertEqual(got["antt::test/a_test"], 12.25)

    def test_the_file_feeds_the_shards(self):
        import shards
        with tempfile.TemporaryDirectory() as tmp:
            log, out = Path(tmp) / "log", Path(tmp) / "t.json"
            log.write_text(LOG, encoding="utf-8")
            T.main([str(log), "--out", str(out)])
            self.assertEqual(shards.load_timings(out)["antt"]["antt-core"], 1.7)
            self.assertEqual(json.loads(out.read_text())["units"]["antt::test/a_test"], 12.25)

    def test_a_merge_keeps_the_units_the_new_log_lacks(self):
        with tempfile.TemporaryDirectory() as tmp:
            old, log, out = (Path(tmp) / n for n in ("old.json", "log", "out.json"))
            old.write_text(json.dumps({"units": {"x::lib": 9.0, "antt::test/a_test": 1.0}}), encoding="utf-8")
            log.write_text(LOG, encoding="utf-8")
            T.main([str(log), "--merge", str(old), "--out", str(out)])
            units = json.loads(out.read_text())["units"]
            self.assertEqual((units["x::lib"], units["antt::test/a_test"]), (9.0, 12.25))

    def test_the_tests_of_each_program_are_counted_for_the_cutting_of_long_ones(self):
        counted = LOG.replace("test result: ok. 3 passed", "running 3 tests\ntest result: ok. 3 passed")
        tests = {}
        T.parse(counted, tests)
        self.assertEqual(tests, {"antt-core::lib": 2, "agda2antt::bin/agda2antt": 3})
        with tempfile.TemporaryDirectory() as tmp:
            log, out = Path(tmp) / "log", Path(tmp) / "t.json"
            log.write_text(counted, encoding="utf-8")
            T.main([str(log), "--out", str(out)])
            self.assertEqual(json.loads(out.read_text())["tests"]["antt-core::lib"], 2)

    def test_the_slow_tests_of_a_program_are_kept_by_name_and_the_quick_ones_are_not(self):
        log = LOG.replace("test result: ok. 2 passed", "test m::quick ... ok <0.020s>\ntest m::slow_one ... ok <12.500s>\ntest m::edge ... ok <2.000s>\ntest m::nearly ... ok <1.990s>\n"
                          "test result: ok. 2 passed")
        slow = {}
        T.parse(log, None, slow)
        self.assertEqual(slow, {"antt-core::lib": {"m::slow_one": 12.5, "m::edge": 2.0}})
        # a test line before any program, and one after its result, belong to no program
        T.parse("test x ... ok <5.000s>\n" + log, None, slow)
        self.assertEqual(list(slow), ["antt-core::lib"])


if __name__ == "__main__":
    unittest.main()
