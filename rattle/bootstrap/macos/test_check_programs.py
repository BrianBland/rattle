#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""The exceptions of check_programs.py that hold only before a version of macOS."""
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


if __name__ == "__main__":
    unittest.main()
