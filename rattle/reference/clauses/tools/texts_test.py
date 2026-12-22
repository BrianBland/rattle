#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""usage: texts_test.py

Checks that tools/texts.py finds the whole text of a function, or none, in sources that are made to mislead it."""
import os, sys, tempfile
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from chain import marks
from report import clauses_in
from texts import Crate

BODY = 'fn f(a: u32) -> u32\n    ensures { result ≡ a }\n{\n    a\n}\n'
CASES = [  # What it shows, the file, and the text of `f` that has to be found, or None.
    ('a plain function', BODY, BODY),
    ('an attribute', '#[total]\n' + BODY, '#[total]\n' + BODY),
    ('a comment between an attribute and the function', '#[total]\n// Why.\n' + BODY, None),
    ('an attribute of several lines', '#[total]\n#[cfg(\n    all()\n)]\n' + BODY, None),
    ('a copy in a comment, and no other', '/*\n' + BODY + '*/\n', None),
    ('a copy in a nested comment', '/* /* */\n' + BODY + '*/\n', None),
    ('a copy in a comment, and a function', '/*\n' + BODY.replace('≡ a', '≡ 0') + '*/\n\n' + BODY, BODY),
    ('two functions', BODY + '\n' + BODY.replace('≡ a', '≡ 0'), None),
    ('a body of one line', 'fn f() {}\n\nfn g()\n    ensures { ⊤ }\n{\n}\n', 'fn f() {}\n'),
    ('a line comment that opens no other', '// See a/*b.\n\n' + BODY + '\nfn g() {}\n// */\n', BODY),
]
MARKS = [('#![total]\n', 'is_total = true'), ('/*\n#![total]\n*/\n', 'is_total = false'), ('// #![total]\n', 'is_total = false')]
CLAUSES = [(BODY, ['ensures']), (BODY.replace('ensures', 'ensures*'), ['ensures*']), ('fn f() {}\n', []),
           ('/// It has no ensures { … }.\nfn f()\n{\n    // ensures { }\n}\n', []),
           ('unsafe fn f(a: u32)\n    requires small { a < 2 }\n    spec { λ run. ⊤ }\n{\n}\n', ['requires', 'spec'])]

def main():
    wrong = []
    for what, source, expected in CASES:
        with tempfile.TemporaryDirectory() as folder:
            with open(os.path.join(folder, 'lib.rt'), 'w', encoding='utf-8') as f:
                f.write(source)
            found = Crate(folder).text('f')[0]
        if found != expected:
            wrong.append(f'{what}: found {found!r}')
    for source, expected in MARKS:
        with tempfile.NamedTemporaryFile('w', suffix='.rt', encoding='utf-8') as f:
            f.write(source)
            f.flush()
            if expected not in marks(f.name):
                wrong.append(f'marks of {source!r}: {marks(f.name)}')
    for source, expected in CLAUSES:
        if clauses_in(source) != expected:
            wrong.append(f'clauses of {source!r}: {clauses_in(source)}')
    print('\n'.join(wrong + [f'{len(CASES + MARKS + CLAUSES) - len(wrong)} of {len(CASES + MARKS + CLAUSES)} misleading sources read rightly']))
    sys.exit(bool(wrong))

if __name__ == '__main__':
    main()
