# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""stack_scope.py: a pull request runs the stack controls its change can break, and no fewer."""
import sys
import unittest
from pathlib import Path

import stack_scope as S

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
TEST_SH = '''CRATES=(
  "log:rattle_log:"
  "http:rattle_http:rattle_log"
  "ws:rattle_ws:rattle_http"
  "server:rattle_server:rattle_ws,rattle_log"
  "tls:rattle_tls:"
  "docs:rattle_docs:"
)
'''
GRAPH = S.crates(TEST_SH)
PER = {"log": 10, "http": 20, "ws": 10, "server": 40, "tls": 20}
EACH = 20  # controls a part takes in these tests


class Graph(unittest.TestCase):
    def test_crates_maps_folders_to_dependency_folders(self):
        self.assertEqual(GRAPH, {"log": set(), "http": {"log"}, "ws": {"http"},
                                 "server": {"ws", "log"}, "tls": set(), "docs": set()})

    def test_the_real_test_sh_holds_every_crate_with_controls(self):
        graph = S.crates((ROOT / "stack/test.sh").read_text(encoding="utf-8"))
        self.assertGreater(len(graph), 20)
        for folder, deps in graph.items():
            self.assertLessEqual(deps, set(graph), folder)
        self.assertLessEqual(set(S.counts(S.load_controls(ROOT / "stack/controls.py"))), set(graph))


class Scope(unittest.TestCase):
    def test_a_crate_change_reaches_every_crate_built_on_it(self):
        self.assertEqual(S.scope(["stack/log/src/lib.rs"], GRAPH), {"log", "http", "ws", "server"})
        self.assertEqual(S.scope(["stack/http/src/lib.rs"], GRAPH), {"http", "ws", "server"})

    def test_a_leaf_change_stays_in_its_crate(self):
        self.assertEqual(S.scope(["stack/server/src/a.rs", "stack/tls/tests/t.rs"], GRAPH), {"server", "tls"})

    def test_files_outside_stack_reach_nothing(self):
        self.assertEqual(S.scope(["antt/src/lib.rs", "README.md"], GRAPH), set())

    def test_shared_files_and_the_runner_run_everything(self):
        for f in ("stack/test.sh", "stack/controls.py", "stack/README.md", "stack/assets/x.css",
                  ".github/workflows/ci.yml", "tools/ci/stack_scope.py"):
            self.assertIsNone(S.scope(["stack/log/src/lib.rs", f], GRAPH), f)

    def test_every_real_control_is_in_scope_when_its_planted_file_changes(self):
        # A control may plant its bug in a crate its tests' crate depends on;
        # the dependents rule must still pick it.
        graph = S.crates((ROOT / "stack/test.sh").read_text(encoding="utf-8"))
        for control in S.load_controls(ROOT / "stack/controls.py"):
            self.assertIn(control[0], S.scope(["stack/" + control[1]], graph), control[:2])


class Plan(unittest.TestCase):
    def test_everything_runs_all_parts_with_no_crate_filter(self):
        self.assertEqual(S.plan([], GRAPH, PER, everything=True, per_part=EACH), ([], True, [1, 2, 3, 4, 5]))
        self.assertEqual(S.plan(["stack/test.sh"], GRAPH, PER, per_part=EACH), ([], True, [1, 2, 3, 4, 5]))

    def test_parts_follow_the_number_of_controls(self):
        # log reaches 80 controls: 4 parts of 20.
        self.assertEqual(S.plan(["stack/log/a.rs"], GRAPH, PER, per_part=EACH),
                         (["http", "log", "server", "ws"], True, [1, 2, 3, 4]))
        # server alone is 40: 2 parts; 41 would need 3.
        self.assertEqual(S.plan(["stack/server/a.rs"], GRAPH, PER, per_part=EACH), (["server"], True, [1, 2]))
        self.assertEqual(S.plan(["stack/server/a.rs"], GRAPH, {**PER, "server": 41}, per_part=EACH)[2], [1, 2, 3])
        # a few controls still get one part.
        self.assertEqual(S.plan(["stack/ws/a.rs"], GRAPH, {**PER, "ws": 1, "server": 0}, per_part=EACH),
                         (["ws"], True, [1]))

    def test_no_control_in_scope_runs_the_tests_on_one_part(self):
        self.assertEqual(S.plan(["stack/docs/a.md"], GRAPH, PER, per_part=EACH), ([], False, [1]))
        self.assertEqual(S.plan(["antt/x.rs"], GRAPH, PER, per_part=EACH), ([], False, [1]))


class Reading(unittest.TestCase):
    def test_controls_are_read_as_data_and_never_run(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / "ran"
            path = Path(tmp) / "controls.py"
            path.write_text(f"open({str(marker)!r}, 'w').write('x')\nCONTROLS = [('http', 'a', 'b', 'c', 't')]\n", encoding="utf-8")
            self.assertEqual(S.load_controls(path), [("http", "a", "b", "c", "t")])
            self.assertFalse(marker.exists(), "controls.py was executed")

    def test_a_control_list_that_is_not_plain_data_is_refused(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "controls.py"
            path.write_text("CONTROLS = [('http', make())]\n", encoding="utf-8")
            with self.assertRaises(Exception):   # never a result: the file is not run to find out
                S.load_controls(path)

    def test_the_real_controls_are_plain_data(self):
        self.assertGreater(len(S.load_controls(ROOT / "stack/controls.py")), 2000)


if __name__ == "__main__":
    unittest.main()
