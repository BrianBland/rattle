#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""What check_programs.py decides without a compiler."""
import unittest

import check_programs


class Exceptions(unittest.TestCase):
    LARGE = ("//tests/arrays/large:large_test", "//tests/arrays/large:large.baseline_test")

    def test_the_large_image_is_excepted_before_macos_27_only(self):
        for name in self.LARGE:
            self.assertIn("0x180000000", check_programs.reason_against(name, "15.8.3"))
            self.assertIsNone(check_programs.reason_against(name, "27.0.1"))
            self.assertIsNone(check_programs.reason_against(name, ""))

    def test_a_plain_entry_holds_on_every_version(self):
        name = "//library/std/tests/system/signals:signals_test"
        for version in ("15.8.3", "27.0.1", ""):
            self.assertEqual(check_programs.reason_against(name, version), "macOS has no signalfd")


class Verdicts(unittest.TestCase):
    def test_a_limit_that_an_option_sets_ends_with_3(self):
        limit = b"error: this needs more than `--max-macro-depth` allows\n"
        search = b"error: an associated type is too large for `--search-depth`\n"
        for message in (limit, search, b"error: x\n" + limit):
            self.assertEqual(check_programs.errors_status(message), 3)
        for message in (b"error: nothing named `x`\n", b"error: pass `--max-macro-depth`\n"):
            self.assertEqual(check_programs.errors_status(message), 1)

    def test_the_first_line_that_differs_is_named(self):
        self.assertEqual(check_programs.first_difference(b"a\nb\nc", b"a\nx\nc"), "line 2 is b'b', not b'x'")
        self.assertEqual(check_programs.first_difference(b"a", b"a\nb"), "line 2 is None, not b'b'")


if __name__ == "__main__":
    unittest.main()
