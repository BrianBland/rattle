#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""usage: extract.py CRATE OUT.kernel.txt FUNCTION... < what `antt print` shows of the crate's contracts

Keeps the lines that define the contracts of these functions, unchanged. The rest is hundreds of megabytes.
"""
import re, sys

crate, out, functions = sys.argv[1], sys.argv[2], set(sys.argv[3:])
LINE = re.compile(r'^"Rattle-' + re.escape(crate) + r"-contracts(?:-'\.piece'[\d_]+)?\.([^\"]*?)-"
                  r'(requires|ensures|total_if|panics_only_if)(-[\w-]+)?(\.@abbrev)?"(?: \{[^}]*\})? [:=] ')
found = set()
lines = set()
for line in sys.stdin:
    m = LINE.match(line)
    if m and m[1] in functions:
        found.add(m[1])
        lines.add(line)
if missing := functions - found:
    sys.exit(f'no contract of {sorted(missing)}')
with open(out, 'w', encoding='utf-8', newline='\n') as f:
    f.writelines(sorted(lines))
print(f'{len(found)} functions, {len(lines)} lines')
