# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
import shutil
import tempfile
import unittest
from pathlib import Path

import project_yaml as Y

C = Y.checker()


class Templates(unittest.TestCase):
    def test_the_repository_is_in_step(self):
        self.assertEqual(Y.main(["--check"]), 0)

    def test_there_are_at_least_fifty_templates_each_with_a_sample(self):
        names = sorted(p.name for p in Y.TEMPLATES.glob("*.yaml"))
        self.assertGreaterEqual(len(names), 50)
        self.assertEqual(names, sorted(p.name for p in Y.SAMPLES.glob("*.yaml")))

    def test_every_template_names_its_check(self):
        for path in Y.TEMPLATES.glob("*.yaml"):
            doc = C.load(path.read_text(encoding="utf-8"), path.name)
            self.assertTrue(doc.get("enforced_by"), path.name)
            self.assertEqual(doc.get("document"), path.stem, path.name)

    def test_a_template_change_makes_the_rust_table_stale(self):
        d = Path(tempfile.mkdtemp())
        for p in Y.TEMPLATES.glob("*.yaml"):
            shutil.copy(p, d)
        (d / "TODO.yaml").write_text((d / "TODO.yaml").read_text() + "# one more line\n")
        rs = Y.RUST.read_text(encoding="utf-8")
        self.assertNotEqual(Y.render(rs, d), rs)


class Checker(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        for p in Y.SAMPLES.iterdir():
            shutil.copy(p, self.root)

    def test_the_samples_pass(self):
        self.assertEqual(C.problems(Y.TEMPLATES, self.root), [])

    def test_a_missing_file_fails(self):
        (self.root / "DECISIONS.yaml").unlink()
        problems = C.problems(Y.TEMPLATES, self.root)
        self.assertTrue(any(p.startswith("DECISIONS.yaml: missing") for p in problems), problems)

    def test_a_row_without_a_required_field_fails(self):
        p = self.root / "DECISIONS.yaml"
        p.write_text(p.read_text().replace("    why: Backups and diffs stay simple\n", ""))
        self.assertEqual(C.problems(Y.TEMPLATES, self.root), ["DECISIONS.yaml: decisions row notes-as-files has no 'why'"])

    def test_a_wrong_schema_fails(self):
        p = self.root / "TODO.yaml"
        p.write_text(p.read_text().replace("schema: todo\n", "schema: tasks\n"))
        self.assertEqual(C.problems(Y.TEMPLATES, self.root), ["TODO.yaml: schema is 'tasks', the template's is 'todo'"])

    def test_a_dropped_top_level_key_fails(self):
        p = self.root / "CHANGELOG.yaml"
        p.write_text(p.read_text().replace("enforced_by:", "enforced:"))
        self.assertIn("CHANGELOG.yaml: the top-level key 'enforced_by' is missing", C.problems(Y.TEMPLATES, self.root))

    def test_an_unlisted_root_document_fails(self):
        (self.root / "EXTRA.yaml").write_text("schema: extra\n")
        self.assertEqual(C.problems(Y.TEMPLATES, self.root),
                         ["DOCUMENTATION.yaml: the root document EXTRA.yaml is not under body.ownership"])

    def test_a_line_outside_the_subset_is_reported_not_guessed(self):
        with self.assertRaises(C.Unreadable):
            C.load("a: 1\n  b: 2\n")


class YamlFiles(unittest.TestCase):
    """Every *.yaml of docs/project and docs/templates is YAML, not only what the project's own reader takes."""

    def planted(self, text):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, True)
        (root / "docs/project").mkdir(parents=True)
        (root / "docs/templates").mkdir(parents=True)
        (root / "docs/project/X.yaml").write_text(text, encoding="utf-8")
        return root

    def test_the_repository_has_none_that_is_not_yaml(self):
        self.assertEqual(Y.yaml_problems(), [])
        self.assertEqual(Y.yaml_problems(use_pyyaml=False), [])

    def test_a_value_in_no_quotes_with_a_colon_is_found_without_a_parser(self):
        root = self.planted("schema: x\nstack: a.py (checks: a bug each)\nok: 'a: b'\nblock: |\n  not: a problem\n")
        problems = Y.yaml_problems(root, use_pyyaml=False)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("docs/project/X.yaml:2", problems[0])

    def test_the_same_fault_is_found_by_a_real_parser(self):
        try:
            import yaml  # noqa: F401
        except ImportError:
            self.skipTest("PyYAML is not installed here")
        root = self.planted("schema: x\nstack: a.py (checks: a bug each)\n")
        problems = Y.yaml_problems(root)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("docs/project/X.yaml:2", problems[0])

    def test_quotes_make_it_pass(self):
        root = self.planted('schema: x\nstack: "a.py (checks: a bug each)"\n')
        self.assertEqual(Y.yaml_problems(root, use_pyyaml=False), [])
        self.assertEqual(Y.yaml_problems(root), [])



if __name__ == "__main__":
    unittest.main()
