#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""usage: compare_test.py WORK

Checks that `compare` in tools/crate.py sees each edit of what is claimed to be the compiler's: a report about another
MIR, another text or other numbers would be worth nothing."""
import os, re, sys
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from crate import HERE, antt, bodies, compare, crate_module, functions_of, project, write

EDITS = [  # What it shows, the edit of my module, and what has to be found different.
    ('another callee', lambda s: re.sub(r'(max3 = .*?Mir\.function )\d+', r'\g<1>7', s), {'max3'}),
    ('another operator', lambda s: s.replace('Mir.lt', 'Mir.le', 1), {'max2'}),
    ('another type of a parameter', lambda s: re.sub(r'(\nhalf = .*?parameters = \(\(Mir\.int Mir\.)u32', r'\g<1>u64', s), {'half'}),
    ('another type of a variable', lambda s: re.sub(r'(\nhalf = .*?variables = \(\(Mir\.int Mir\.)u32', r'\g<1>u64', s), {'half'}),
    ('another constant', lambda s: re.sub(r'(\nat_least_ten = .*?Mir\.u32\) )10', r'\g<1>11', s), {'at_least_ten'}),
    ('two numbers swapped', lambda s: re.sub(r'functions = \[ \((\d+), (\w+)\), \((\d+), (\w+)\)', r'functions = [ (\3, \2), (\1, \4)', s), {'the list of functions'}),
    ('a function left out', lambda s: re.sub(r'functions = \[ \(\d+, \w+\), ', 'functions = [ ', s), {'the list of functions'}),
    ('a name with another number', lambda s: re.sub(r'(names = \[ \(\[[^\]]*\], )\d+', r'\g<1>7', s), {'the names'}),
    ('a name that is there twice', lambda s: re.sub(r'names = \[ (\(\[[^\]]*\], \d+\), )', r'names = [ \1\1', s), {'the names'}),
    ('another text', lambda s: s.replace('text = [ 47', 'text = [ 48', 1), {'the text'}),
]

def main():
    work = sys.argv[1]
    source = open(os.path.join(HERE, '../crates/chain/src/lib.rt'), 'rb').read()
    theirs = bodies(os.path.join(HERE, '../data/chain.kernel.txt'))
    module = crate_module(source, functions_of('chain', theirs))
    found = {}
    folder = os.path.join(work, 'all')
    project(folder, 'RattleCrate')
    for k, (what, edit, _) in enumerate(EDITS + [('nothing', lambda s: s, set())]):
        edited = edit(module)
        if (edited == module) != (what == 'nothing'):
            sys.exit(f'{what}: the edit changes nothing')
        write(folder, f'Crate{k}', edited)
    write(folder, 'Lib', ''.join(f'pub mod Crate{k}\n' for k in range(len(EDITS) + 1)))
    done = antt(folder, 'check', '-j', '4', 'src')
    if done.returncode:
        sys.exit(done.stdout[-2000:])
    wrong = []
    for k, (what, _, expected) in enumerate(EDITS + [('nothing', None, set())]):
        printed = os.path.join(folder, f'printed{k}.txt')
        with open(printed, 'w', encoding='utf-8') as f:
            f.write(antt(folder, 'print', os.path.join(os.path.abspath(folder), 'cache', f'RattleCrate.Crate{k}.oantt'))
                    .stdout.replace(f'RattleCrate.Crate{k}.', 'RattleCrate.Crate.'))
        different = {it for it, same in compare('chain', source, theirs, bodies(printed)).items() if not same}
        if different != expected:
            wrong.append(f'{what}: {different}, and not {expected}')
    print('\n'.join(wrong + [f'{len(EDITS) + 1 - len(wrong)} of {len(EDITS) + 1} edited copies of the compiler\'s terms judged rightly']))
    sys.exit(bool(wrong))

if __name__ == '__main__':
    main()
