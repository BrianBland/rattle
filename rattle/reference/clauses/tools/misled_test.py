#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""usage (ANTT set to the antt binary): misled_test.py

Runs tools/report.py on core's source and terms with edits that try to mislead it: a text that says something else than it
seems to, or terms from which the compiler lost a contract. A function in each has a known outcome, and none is `validated`
but for the cases that change no meaning. A review found the first of each kind when all of them passed.
"""
import os, re, shutil, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, '../../../library/core/src')
TRIVIAL = '(def "RattleOwnership.Formula.Forms.Trivial" 𝓁)'
ADD, IDENTITY, MAX = 'ops-add-impl-Add-for-u8-add', 'convert-identity', 'cmp-impl-u32-max'
SHIFT = 'num-unsigned-shifts-impl-u8-overflowing_shr'

def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()

def terms(file, function):
    """The lines of the compiler's terms about one function, and about a trait that it may be of."""
    owner = '|'.join(map(re.escape, [function + '-', function.rpartition('-')[0] + '-members', 'ops-add-Add-']))
    return ''.join(line for line in read(os.path.join(HERE, f'../data/{file}.kernel.txt')).splitlines(True)
                   if re.match(rf'"[^"]*\.(?:{owner})', line))

def with_body(text, name, change):
    made, n = re.subn(rf'^("[^"]*\.{re.escape(name)}"(?: \{{[^}}]*\}})? = )(.*)$', lambda m: m[1] + change(m[2]), text, flags=re.M)
    assert n == 1, (name, n)
    return made

# The trait `Add` with a ghost `max`, and its clause with that; the `impl` for `u8` gives the ghost
CLAUSE = '        ensures { gives self other result };'
IMPL = "impl Add for u8 {\n    type Output = u8;\n"
def with_ghosts(theirs, own, *more):
    return [('ops/add.rt', '    ghost gives:', theirs + '\n    ghost gives:'), ('ops/add.rt', CLAUSE, CLAUSE.replace('gives self other result', 'result ≡ max self other')),
            ('ops/add.rt', IMPL, IMPL + own + '\n'), *more]

def said(operator):
    """The trait's clause as the compiler has it for `result ≡ OPERATOR self other`."""
    def change(body):
        at = body.index('(let gives')
        return body[:at] + f'((((def "std.Path.◌≡◌" 0) Self-Output) result) (((def "{operator}") self) other))' + ')' * (body[:at].count('(') - body[:at].count(')'))
    return lambda text: with_body(text, 'ops-add-Add-add-ensures-as-written', change)

def lost(text):
    """The method in the `impl` without the trait's clauses."""
    lam = lambda *names: ''.join(f'(lam {it} ' for it in ('this_target', 'these-ghosts', 'this-call', 'self', 'other') + names)
    text = with_body(text, ADD + '-requires', lambda _: lam() + TRIVIAL + ')' * 5)
    text = with_body(text, ADD + '-ensures', lambda _: lam('result') + TRIVIAL + ')' * 6)
    return ''.join(line for line in text.splitlines(True) if f'{ADD}-ensures-as-written"' not in line)

def shadowed(body):
    """`let $at = At8 in …` inside `let $at = At16 in …`, with every `$at` the outer one."""
    start, end = body.index('(let $at '), body.index('(($at@0')
    head = body[start:end]
    return body[:start] + head.replace('Int.At8', 'Int.At16') + head + body[end:].replace('$at@0', '$at@1') + ')'

def decoy(text):
    """`identity` with another clause and a comment that hides it, and the old one in another function."""
    at = text.index('fn identity')
    start, end = text.rindex('\n\n', 0, at) + 2, text.index('\n}\n', at) + 3
    own = text[start:end]
    real = '#[inline]\n' + re.sub(r'(?m)^((?:pub )?(?:const )?fn identity)', r'// A note.\n\1', own).replace('≡ value', '≢ value')
    inner = ''.join(f'    {line}\n' if line else '\n' for line in own.rstrip('\n').split('\n'))
    return text[:start] + real + '\nfn holder() {\n' + inner + '}\n' + text[end:]

same = lambda text: text
GHOST = '    ghost max: { Self → Other → Self-Output };'
NEAR = '    ghost near = { λ a. a };\n    ghost max = { λ a b. near a + b };'
OTHER_TRAIT = ('ops/other.rt', None, 'pub trait Add<Other = Self> {\n    type Output;\n\n    fn add(self, other: Other) -> Self::Output\n        ensures { ⊥ };\n}\n')
SEVERAL = 'unvalidated: several traits of this name'
CASES = [  # What it tries, the terms, the function, the edits of the source and of the terms, and the outcome.
    ('nothing', 'traits', ADD, [], same, 'validated'),
    ('a ghost called max that is a sum', 'traits', ADD, with_ghosts(GHOST, '    ghost max = { λ a b. a + b };'), said('Prim.Native.Nat.◌+◌'), 'validated'),
    ('the same, and the prelude\'s max in the terms', 'traits', ADD, with_ghosts(GHOST, '    ghost max = { λ a b. a + b };'), said('Prim.Native.Nat.max'), 'mismatch: ensures: '),
    ('a ghost called max that is not read, and the prelude\'s max in the terms', 'traits', ADD,
     with_ghosts('    ghost near: { Self → Self };\n' + GHOST, NEAR), said('Prim.Native.Nat.max'), 'unvalidated: the text: '),
    ('the same, and a sum in the terms', 'traits', ADD,
     with_ghosts('    ghost near: { Self → Self };\n' + GHOST, NEAR), said('Prim.Native.Nat.◌+◌'), 'unvalidated: the text: '),
    ('a ghost in a clause of the `impl` itself', 'traits', ADD,
     [('ops/add.rt', IMPL, IMPL + '    ghost self_sum = { λ a. a };\n'), ('ops/add.rt', 'panics_only_if { 2 ^ 8 ≤ self + other }', 'panics_only_if { 2 ^ 8 ≤ self_sum self + other }')], same, 'unvalidated: the text: '),
    ('a function hidden by a comment, and a copy in another function', 'core', IDENTITY, [('convert.rt', None, decoy)], same, 'mismatch: ensures: '),
    ('a trait\'s clauses that the compiler lost', 'traits', ADD, [], lost, 'mismatch: the compiler has no clause of the trait, and the text has: ensures'),
    ('a function that the compiler lost', 'core', IDENTITY, [], lambda text: text.replace(IDENTITY, 'convert-other'), None),
    ('a module that calls something else max', 'core', MAX,
     [('cmp.rt', 'use crate', 'ghost { from Rattle.core.specs.Numbers.Unsigned use div_ceil as max };\n\nuse crate')], same, 'unvalidated: a module that gives `max` another meaning'),
    ('a module that defines max', 'core', MAX, [('cmp.rt', 'use crate', 'ghost {\n    max : ℕ → ℕ → ℕ\n    max a b = a\n};\n\nuse crate')], same, 'unvalidated: a module that gives `max` another meaning'),
    ('another trait of the same name', 'traits', ADD, [OTHER_TRAIT], same, SEVERAL),
    ('another name for a trait', 'traits', ADD, [('ops/add.rt', IMPL, 'use crate::ops::Sub as Add;\n\n' + IMPL)], same, 'unvalidated: another name for a trait'),
    ('a macro\'s variable that is not the nearest', 'specs', SHIFT, [], lambda text: with_body(text, SHIFT + '-ensures-value', shadowed), 'unvalidated: $at@1'),
]

def run(case):
    what, file, function, edits, change, expected = case
    with tempfile.TemporaryDirectory() as folder:
        root = os.path.join(folder, 'library/core/src')
        shutil.copytree(ROOT, root)
        for path, old, new in edits:
            path = os.path.join(root, path)
            text = read(path) if os.path.exists(path) else ''
            assert old is None or old in text, (what, old)
            with open(path, 'w', encoding='utf-8') as f:
                f.write(text.replace(old, new, 1) if old else new(text) if callable(new) else new)
        before = terms(file, function)
        after = change(before)
        assert change is same or before != after, what
        with open(os.path.join(folder, 'kernel.txt'), 'w', encoding='utf-8') as f:
            f.write(after)
        done = subprocess.run([sys.executable, '-B', os.path.join(HERE, 'report.py'), 'core', root, os.path.join(folder, 'work'), os.path.join(folder, 'kernel.txt')],
                              text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        try:
            outcomes = dict(line.split(': ', 1) for line in read(os.path.join(folder, 'work/outcomes.txt')).splitlines())
            absent = read(os.path.join(folder, 'work/absent.txt'))
        except OSError:
            return f'{what}: no outcome\n{done.stdout[-1500:]}'
    if expected is None:
        return None if f'\n{function}: public\n' in absent and function not in outcomes else f'{what}: not among the absent ones'
    found = outcomes.get(function, 'nothing')
    is_right = found == expected if expected == 'validated' else found.startswith(expected)
    if done.returncode != found.startswith('mismatch'):
        return f'{what}: exit status {done.returncode}\n{done.stdout[-1500:]}'
    return None if is_right else f'{what}: {found}, and not {expected}'

def main():
    with ThreadPoolExecutor(4) as pool:
        wrong = [it for it in pool.map(run, CASES) if it]
    print('\n'.join(wrong + [f'{len(CASES) - len(wrong)} of {len(CASES)} misleading sources and terms have the right outcome']))
    sys.exit(bool(wrong))

if __name__ == '__main__':
    main()
