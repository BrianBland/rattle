#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""usage: make_tests.py MIRS.antt TEXT_NAME TEXT_MODULE MIR_MODULE OUT_PREFIX FIRST_ITEM NAME...

Reads the MIR functions that tools/kernel_to_antt.py wrote, makes the mutants of each (a changed constant, swapped
operands of a non-commutative operator, a changed operator, a dropped assignment, swapped branches of a `cond`), and
writes OUT_PREFIX + 'Mutants.antt' (the mutants as MIR functions) and OUT_PREFIX + 'Tests.antt' (one Bool per function
and per mutant: what `check_text_tree` says), plus OUT_PREFIX + 'Tests.txt' (names and what each mutant changed)."""
import re, sys

mirs, text_name, text_mod, mir_mod, prefix, first = sys.argv[1:7]
names = sys.argv[7:]
src = open(mirs, encoding='utf-8').read()

def definition(name):
    m = re.search(r'^%s = (record \{.*\})$' % re.escape(name), src, re.M)
    return m.group(1)

def balanced(s, i):
    """index just after the parenthesized group that starts at s[i]"""
    if s[i] != '(':
        j = i
        while j < len(s) and s[j] not in ' )':
            j += 1
        return j
    d = 0
    for j in range(i, len(s)):
        if s[j] == '(':
            d += 1
        elif s[j] == ')':
            d -= 1
            if d == 0:
                return j + 1
    raise ValueError

OPERAND = r'\(Mir\.(?:copy \d+|constant \(Mir\.int Mir\.u32\) \d+)\)'
OPS = {'add': 'sub', 'sub': 'add', 'mul': 'add', 'div': 'rem', 'rem': 'div',
       'lt': 'le', 'le': 'lt', 'gt': 'ge', 'ge': 'gt', 'eq': 'ne', 'ne': 'eq'}
NONCOMM = ['sub', 'div', 'rem', 'lt', 'le', 'gt', 'ge']

def mutants(body):
    out = []
    # changed constant
    for m in re.finditer(r'\(Mir\.constant \(Mir\.int Mir\.u32\) (\d+)\)', body):
        n = int(m.group(1))
        out.append(('constant %d -> %d' % (n, n + 1),
                    body[:m.start(1)] + str(n + 1) + body[m.end(1):]))
    # changed operator and swapped operands
    for m in re.finditer(r'\(Mir\.binary (\(Mir\.(\w+) Mir\.strict\)|Mir\.(\w+)) (\(Mir\.int Mir\.u32\)) (%s) (%s)\)' % (OPERAND, OPERAND), body):
        op = m.group(2) or m.group(3)
        wrap = m.group(1)
        new = ('(Mir.%s Mir.strict)' if m.group(2) else 'Mir.%s') % OPS[op]
        out.append(('operator %s -> %s' % (op, OPS[op]), body[:m.start(1)] + new + body[m.end(1):]))
        if op in NONCOMM and m.group(5) != m.group(6):
            out.append(('operands of %s swapped' % op,
                        body[:m.start(5)] + m.group(6) + ' ' + m.group(5) + body[m.end(6):]))
    # dropped assignment
    for m in re.finditer(r'\(Mir\.seq \(Mir\.assign ', body):
        i = m.start()
        j = i + len('(Mir.seq ')
        k = balanced(body, j)          # the assign
        e = balanced(body, i)          # the whole seq
        rest = body[k + 1:e - 1]
        out.append(('assignment dropped: ' + body[j:k], body[:i] + rest + body[e:]))
    # swapped branches
    for m in re.finditer(r'\(Mir\.cond ', body):
        i = m.start()
        j = i + len('(Mir.cond ')
        t1 = balanced(body, j)         # the test operand
        a0 = t1 + 1
        a1 = balanced(body, a0)
        b0 = a1 + 1
        b1 = balanced(body, b0)
        out.append(('branches swapped', body[:a0] + body[b0:b1] + ' ' + body[a0:a1] + body[b1:]))
    return out

mut_lines, test_lines, info = [], [], []
imports = set()
n_total = 0
for idx, name in enumerate(names):
    d = definition(name)
    bi = d.index('body = ') + len('body = ')
    body = d[bi:-2]            # drop the closing ' }'
    assert d.endswith(' }')
    ms = mutants(body)
    item = int(first) + idx
    test_lines.append('abbrev pub ok_%s : Bool\nok_%s = check_text_tree %s %d %s\n' % (name, name, text_name, item, name))
    info.append((name, 'ok_%s' % name, 'function', ''))
    for k, (what, nb) in enumerate(ms):
        mn = '%s_m%d' % (name, k)
        mut_lines.append('abbrev pub %s : Mir.Function\n%s = %s\n' % (mn, mn, d[:bi] + nb + ' }'))
        test_lines.append('abbrev pub ok_%s : Bool\nok_%s = check_text_tree %s %d %s\n' % (mn, mn, text_name, item, mn))
        info.append((name, 'ok_%s' % mn, 'mutant', what))

head = '-- Copyright 2026 Open Rattle contributors\n-- SPDX-License-Identifier: Apache-2.0\n\n-- Written by tools/make_tests.py.\n'
with open(prefix + 'Mutants.antt', 'w', encoding='utf-8', newline='\n') as f:
    f.write(head + 'use RattleLanguage.Syntax as Mir\nfrom std.List use List, [], \u25cc\u2237\u25cc\n\n' + '\n'.join(mut_lines))
mutmod = prefix.split('/')[-1] + 'Mutants'
with open(prefix + 'Tests.antt', 'w', encoding='utf-8', newline='\n') as f:
    f.write(head + 'from RattleValidate.CheckTree use check_text_tree\n')
    f.write('from RattleValidate.%s use %s\n' % (mir_mod, ', '.join(names)))
    allm = [l.split(' ')[2] for l in mut_lines if l.startswith('abbrev')]
    f.write('from RattleValidate.%s use %s\n' % (mutmod, ', '.join(allm)))
    f.write('from RattleValidate.%s use %s\nfrom std.Bool use Bool\nfrom std.List use List, [], \u25cc\u2237\u25cc\n\n' % (text_mod, text_name))
    f.write('\n'.join(test_lines))
    f.write('\nabbrev pub results : List Bool\nresults = ' + ' \u2237 '.join(t for _, t, _, _ in info) + ' \u2237 []\n')
with open(prefix + 'Tests.txt', 'w', encoding='utf-8', newline='\n') as f:
    for n, t, kind, what in info:
        f.write('%s\t%s\t%s\t%s\n' % (n, t, kind, what))
print(len(names), 'functions,', len(info) - len(names), 'mutants')
