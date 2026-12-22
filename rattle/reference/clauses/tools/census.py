#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""usage: census.py [--check] [--root LIBRARY]

Counts the clauses of `rattle/library` by shape and writes data/census.txt; with --check it compares instead.
A clause that can't be read is counted under `other` and makes the exit status 1. So does a sum that is off.

`planned core` is an estimate by this script's own small parser. What is covered is decided by the reader in AnTT.
"""
import collections, difflib, os, re, sys
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from clause_text import clauses_of

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEYWORDS = ['requires', 'ensures', 'total_if', 'spec']

COMMENT = re.compile(r'(?:(?<=[\s(){}.;,@])|^)--[^\n]*|\{-.*?-\}', re.S)
WORD = re.compile(r'"(?:[^"\\\n]|\\.)*"|«[^»\n]*»|[(){}\[\];,@⦃⦄]|\.[\w$-]+|[^\s(){}\[\];,@"«»⦃⦄.]+|\.')
PAIRS = {'(': ')', '[': ']', '{': '}', '⦃': '⦄'}

def words(text):
    """The words of a clause, or None if its brackets don't match or something is left over."""
    text = COMMENT.sub(' ', text)
    found, at = [], 0
    for m in WORD.finditer(text):
        if text[at:m.start()].strip():
            return None
        found.append(m[0])
        at = m.end()
    if text[at:].strip() or not found:
        return None
    stack = []
    for word in found:
        if word in PAIRS:
            stack.append(PAIRS[word])
        elif word in PAIRS.values() and (not stack or stack.pop() != word):
            return None
    return None if stack else found

FEATURES = [
    ('macro', lambda w: '$' in w),
    ('quantifier', lambda w: w == ':'),
    ('λ', lambda w: w == 'λ'),
    ('elim', lambda w: w == 'elim'),
    ('let', lambda w: w == 'let'),
    ('record', lambda w: w == 'record'),
    ('cond', lambda w: w == 'cond'),
    ('specs', lambda w: w == 'specs'),
    ('types', lambda w: w == 'types'),
    ('.now/.old/.new', lambda w: w in ('.now', '.old', '.new')),
    ('.field', lambda w: w[0] == '.' and w not in ('.now', '.old', '.new')),
    ('list', lambda w: w in ('[', '++', '∷')),
    ('length', lambda w: w == 'length'),
    ('string', lambda w: w[0] == '"'),
    ('≡', lambda w: w == '≡'), ('≢', lambda w: w == '≢'), ('¬', lambda w: w == '¬'),
    ('order', lambda w: w in ('<', '≤', '>', '≥')),
    ('+-*', lambda w: w in ('+', '-', '*')),
    ('/%^', lambda w: w in ('/', '%', '^')),
    ('ℤ order', lambda w: w in ('<ℤ', '≤ℤ', '>ℤ', '≥ℤ')),
    ('ℤ +-*', lambda w: w in ('+ℤ', '-ℤ', '*ℤ')),
    ('×', lambda w: w == '×'), ('⊎', lambda w: w == '⊎'), ('↔', lambda w: w == '↔'), ('→', lambda w: w == '→'),
]

NAME = re.compile(r'^[A-Za-z_][\w-]*$')

def shape_of(read):
    """The features of a clause in the order above. `λ` and `elim` use `→`-like marks of their own, not counted."""
    if read is None:
        return 'other'
    # the path behind `specs` or `types` is one name, and no field
    kept, in_path = [], False
    for word in read:
        in_path = word in ('specs', 'types') or in_path and word[0] == '.' and word not in ('.now', '.old', '.new')
        if not in_path or word[0] != '.':
            kept.append(word)
    found = [name for name, test in FEATURES if any(test(w) for w in kept)]
    if 'macro' not in found and 'specs' not in found and any(
            NAME.match(a) and (NAME.match(b) or b.isdigit() or b == '(') and a not in KNOWN
            for a, b in zip(read, read[1:])):
        found.append('application')
    return ' '.join(found) or 'atom'

KNOWN = {'length', 'elim', 'cond', 'let', 'in', 'record'}
RESERVED = KNOWN | {'specs', 'types', 'contracts'}

class Outside(Exception):
    pass

class Core:
    """Reads the planned core: `×`, `⊎`, `→`, `¬`, `⊤`, `⊥`; `≡`, `≢` and orders of terms; `+`, `-`, `*`; names with
    `.now`, `.old` or `.new`; numerals; `true`, `false`; `length`."""
    LEVELS = {'→': (0, 'r'), '⊎': (1, 'r'), '×': (2, 'r'), '≡': (4, 'n'), '≢': (4, 'n'), '<': (50, 'n'), '≤': (50, 'n'),
              '>': (50, 'n'), '≥': (50, 'n'), '+': (65, 'l'), '-': (65, 'l'), '*': (70, 'l')}
    CLAIMS = {'→', '⊎', '×'}

    def __init__(self, read):
        self.words, self.at = read, 0

    def peek(self):
        return self.words[self.at] if self.at < len(self.words) else None

    def take(self):
        self.at += 1
        return self.words[self.at - 1]

    def atom(self):
        word = self.take() if self.peek() is not None else None
        if word == '(':
            sort = self.expression(0)
            if self.peek() != ')':
                raise Outside
            self.take()
            return sort
        if word in ('⊤', '⊥'):
            return 'claim'
        if word is not None and re.fullmatch(r'\d[\d_]*|0x[0-9a-fA-F_]+', word):
            return 'term'
        if word is not None and NAME.match(word) and word not in RESERVED:
            if self.peek() in ('.now', '.old', '.new'):
                self.take()
            return 'term'
        raise Outside

    def operand(self):
        if self.peek() == '¬':
            self.take()
            if self.operand() != 'claim':
                raise Outside
            return 'claim'
        if self.peek() == 'length':
            self.take()
            if self.atom() != 'term':
                raise Outside
            return 'term'
        return self.atom()

    def expression(self, least):
        left = self.operand()
        while (word := self.peek()) in self.LEVELS and self.LEVELS[word][0] >= least:
            level, side = self.LEVELS[self.take()]
            right = self.expression(level if side == 'r' else level + 1)
            wanted = 'claim' if word in self.CLAIMS else 'term'
            if left != wanted or right != wanted:
                raise Outside
            left = 'term' if word in '+-*' else 'claim'
            if side == 'n' and self.LEVELS.get(self.peek(), (None,))[0] == level:
                raise Outside
        return left

def in_core(clause, read):
    if clause.keyword == 'spec' or clause.star or clause.name == 'io' or read is None:
        return False
    core = Core(read)
    try:
        return core.expression(0) == 'claim' and core.peek() is None
    except Outside:
        return False

def files(root):
    for folder, folders, names in os.walk(root):
        folders.sort()
        for name in sorted(names):
            if name.endswith('.rt'):
                yield os.path.join(folder, name)

def table(title, counts, total):
    lines = [title]
    for key, count in sorted(counts.items(), key=lambda it: (-it[1], it[0])):
        lines.append(f'{count:7}  {100 * count / total:5.1f}%  {key}')
    return lines + [f'{sum(counts.values()):7}  total', '']

def census(root):
    clauses = [c for path in files(root) for c in clauses_of(os.path.relpath(path, root), open(path, encoding='utf-8').read())]
    read = [None if c.text is None else words(c.text) for c in clauses]
    shapes = collections.Counter(map(shape_of, read))
    keywords = collections.Counter(c.keyword + ('*' if c.star else ' io' if c.name == 'io' else '') for c in clauses)

    headers, core = collections.OrderedDict(), 0
    for clause, it in zip(clauses, read):
        fits = in_core(clause, it)
        core += fits
        header = headers.setdefault((clause.path, clause.owner), [clause.function, []])
        header[1].append(fits)

    def share(chosen):
        whole = sum(all(fits) for _, fits in chosen)
        return f'{whole} of {len(chosen)} ({100 * whole / max(len(chosen), 1):.1f}%)'
    named = {key: it for key, it in headers.items() if it[0] is not None}
    is_test = lambda key: 'tests' in key[0].split('/')

    lines = [
        '# Written by tools/census.py; tools/census.py --check compares it with the library again.',
        f'clauses: {len(clauses)}',
        f'headers with a clause: {len(headers)}, of which functions: {len(named)} (the others are closures and loose macro text)',
        f'clauses in the planned core: {core} of {len(clauses)} ({100 * core / max(len(clauses), 1):.1f}%)',
        f'functions whose every clause is in the planned core: {share(list(named.values()))}',
        f'  outside tests/: {share([it for key, it in named.items() if not is_test(key)])}',
        f'  in tests/: {share([it for key, it in named.items() if is_test(key)])}',
        '',
    ]
    lines += table('by keyword', keywords, max(len(clauses), 1))
    lines += table('by shape', shapes, max(len(clauses), 1))
    for shape, _ in sorted(shapes.items(), key=lambda it: (-it[1], it[0]))[:5]:
        chosen = [c for c, it in zip(clauses, read) if shape_of(it) == shape]
        lines.append(f'examples of: {shape}')
        # evenly spaced, so that one file doesn't give all ten
        for k in range(min(10, len(chosen))):
            c = chosen[k * len(chosen) // min(10, len(chosen))]
            lines.append(f'  {c.path}:{c.line}: {c.keyword}: {" ".join((c.text or "").split())[:160]}')
        lines.append('')
    problems = [f'{c.path}:{c.line}: a clause that this script cannot read' for c, it in zip(clauses, read) if it is None]
    if sum(shapes.values()) != len(clauses):
        problems.append(f'the shapes add up to {sum(shapes.values())}, and there are {len(clauses)} clauses')
    return '\n'.join(lines).rstrip('\n') + '\n', problems

def main():
    words_given = sys.argv[1:]
    check = '--check' in words_given
    root = words_given[words_given.index('--root') + 1] if '--root' in words_given else os.path.join(HERE, '../../library')
    text, problems = census(root)
    out = os.path.join(HERE, 'data/census.txt')
    if check:
        old = open(out, encoding='utf-8').read()
        changes = list(difflib.unified_diff(old.splitlines(), text.splitlines(), 'data/census.txt', 'the library', lineterm=''))
        print('\n'.join(changes) or 'census.txt: same')
        problems += ['census.txt is out of date'] if changes else []
    else:
        with open(out, 'w', encoding='utf-8', newline='\n') as f:
            f.write(text)
    print('\n'.join(problems), file=sys.stderr, end='\n' if problems else '')
    sys.exit(1 if problems else 0)

main()
