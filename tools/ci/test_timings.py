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


if __name__ == "__main__":
    unittest.main()
