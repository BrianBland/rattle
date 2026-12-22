#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""usage: extract.py CRATE OUT.kernel.txt FUNCTION... < what `antt print` shows of the crate's contracts

Keeps the lines that define the contracts of these functions, unchanged, and for a trait's method in an `impl` the `requires` and
`ensures` of the trait and the members of the `impl`. The rest is hundreds of megabytes.
"""
import re, sys

crate, out, functions = sys.argv[1], sys.argv[2], set(sys.argv[3:])
NAME = r"Rattle-" + re.escape(crate) + r"-contracts(?:-'\.piece'[\d_]+)?\."
LINE = re.compile(r'^"' + NAME + r'(?:([^"]*?)-(requires|ensures|total_if|panics_only_if)(-[\w-]+)?(\.@abbrev)?|([^"]*-members))"(?: \{[^}]*\})? [:=] ')
CITED = re.compile(r'\(def "' + NAME + r'([^"]*)-requires" 𝓁\)')
own = {it.rpartition('-')[0] + '-members' for it in functions}
found, lines, others, cited = set(), set(), {}, set()
for line in sys.stdin:
    m = LINE.match(line)
    if m and m[1] in functions:
        found.add(m[1])
        lines.add(line)
        if m[2] == 'requires':
            cited.update(CITED.findall(line))
    elif m and m[5] in own:
        lines.add(line)
    elif m and m[2] in ('requires', 'ensures') and not (m[3] or '').endswith('-by-default'):
        others.setdefault(m[1], set()).add(line)
for it in cited - functions:
    lines |= others[it]
if missing := functions - found:
    sys.exit(f'no contract of {sorted(missing)}')
with open(out, 'w', encoding='utf-8', newline='\n') as f:
    f.writelines(sorted(lines))
print(f'{len(found)} functions, {len(lines)} lines')
