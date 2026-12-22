"""The folder of the project notes is named in project_dir.py and nowhere else in the check scripts (tests may)."""
import unittest
from pathlib import Path

import project_dir

HERE = Path(__file__).resolve().parent


class ProjectDir(unittest.TestCase):
    def test_the_folder_is_where_the_notes_are(self):
        root = HERE.parents[1]
        if not (root / project_dir.PROJECT).is_dir():
            self.skipTest("a copy of .github alone (ci_controls); the folder is checked on the checkout in CI")
        self.assertTrue((root / project_dir.PROJECT / "DOCUMENTATION.yaml").is_file())

    def test_no_check_script_spells_the_folder_out(self):
        for path in sorted(HERE.glob("*.py")):
            if path.name == "project_dir.py" or path.name.startswith("test_"):
                continue
            self.assertNotIn(project_dir.PROJECT, path.read_text(encoding="utf-8"), f"{path.name}: use project_dir.PROJECT")


if __name__ == "__main__":
    unittest.main()
