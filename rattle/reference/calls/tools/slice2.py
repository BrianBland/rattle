#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""usage: slice2.py WORK

Puts the functions and the mutants of `reference/validate`'s own tests through the checker of this folder, which has a
normal form of its own: its verdict on each has to be the one that the checker there gives. The functions are checked one
at a time, so one that calls another is refused by both.
"""
import os, re, subprocess, sys
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from crate import antt, as_text, project, write

def main():
    work = sys.argv[1]
    project(work, 'RattleCrate')
    src = os.path.join(os.path.dirname(os.path.abspath(__file__)), '../../validate/src')
    imports, lines, kinds = '', [], []
    for part in ('T2', 'T3', 'T4'):
        text = f'{part.lower()}_text'
        names = lambda kind: re.findall(r'^abbrev pub (\w+) : Mir\.Function$', open(os.path.join(src, f'{part}{kind}.antt'), encoding='utf-8').read(), re.M)
        functions, mutants = names('Mir'), names('Mutants')
        imports += f'from RattleValidate.{part}Text use {text}\nuse RattleValidate.{part}Mir as {part}Mir\nuse RattleValidate.{part}Mutants as {part}Mutants\nuse RattleValidate.{part}Tests as {part}Tests\n'
        for name, module, yes in [(it, f'{part}Mir', True) for it in functions] + [(it, f'{part}Mutants', False) for it in mutants]:
            function = name if yes else re.sub(r'_m\d+$', '', name)
            assert function in functions
            lines.append(f'  (check_text bits64 {text} [ (1, {module}.{name}) ] [ ({as_text(function.encode())}, 1) ], {part}Tests.ok_{name}),\n')
            kinds.append(yes)
    write(work, 'Slice2', 'from RattleCalls.Program use check_text\nfrom RattleLanguage.Target use bits64\nfrom std.Bool use Bool\n'
          'from std.List use List, [], ◌∷◌\n' + imports + '\nabbrev pub all : List (Bool × Bool)\nall = [\n' + ''.join(lines) + ' ]\n')
    write(work, 'Lib', 'pub mod Slice2\n')
    out = antt(work, 'nf', 'src/Slice2.antt', 'all').stdout
    found = [(a == 'true', b == 'true') for a, b in re.findall(r'\((?:\w+\.)*(true|false), (?:\w+\.)*(true|false)\)', out)]
    if len(found) != len(kinds):
        sys.exit(f'antt gave {len(found)} of {len(kinds)} verdicts:\n{out[:2000]}')
    wrong = [line.strip() for line, (a, b) in zip(lines, found) if a != b]
    print('\n'.join(wrong + [f'{len(found) - len(wrong)} of {len(found)} verdicts are those of reference/validate: '
          f'{sum(a for (a, _), yes in zip(found, kinds) if yes)} of {sum(kinds)} functions pass, '
          f'and {sum(not a for (a, _), yes in zip(found, kinds) if not yes)} of {len(kinds) - sum(kinds)} mutants are refused']))
    sys.exit(bool(wrong))

if __name__ == '__main__':
    main()
