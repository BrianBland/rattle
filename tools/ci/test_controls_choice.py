# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""A word on the command line of controls.py that picks no row is an error, never "0 of 0 caught"."""
import contextlib
import io
import unittest

import controls


class Choice(unittest.TestCase):
    def test_a_word_that_picks_no_row_is_an_error(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = controls.main(["no_such_module_anywhere"])
        self.assertEqual(code, 2)
        self.assertIn("no control matches", err.getvalue())

    def test_a_word_that_picks_rows_lists_them(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = controls.main(["--list", "test_plan"])
        self.assertEqual(code, 0)
        self.assertIn("test_plan", out.getvalue())


if __name__ == "__main__":
    unittest.main()
