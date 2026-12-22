#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""usage: lose_clause.py NAME < KERNEL.txt > EDITED.txt

Edits printed terms to what they would be if the compiler had lost the `ensures` of the function NAME altogether."""
import re, sys
name = re.escape(sys.argv[1])
for line in sys.stdin:
    if re.match(rf'"[^"]*\.{name}-ensures-as-written', line):
        continue
    if re.match(rf'"[^"]*\.{name}-ensures\.@abbrev" = ', line):
        binders = re.findall(r'\(lam (\S+) ', line)
        line = line.split(' = ')[0] + ' = ' + ''.join(f'(lam {it} ' for it in binders) \
            + '(def "RattleOwnership.Formula.Forms.Trivial" 𝓁)' + ')' * len(binders) + '\n'
    sys.stdout.write(line)
