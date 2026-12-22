#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""usage (ANTT set to the antt binary): misled_test.py [WORD]

Runs tools/report.py, for the cases with WORD in their name or for all, on core's source and terms with edits that try to mislead it: a text that says something else than it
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
BORROWED = 'ops-borrowed-impl-Add-usize-for-a-usize-add'
AND, POW = 'ops-bits-impl-BitAnd-for-usize-bitand', 'num-wrappers-methods-impl-Saturating-u8-2-pow'
SHIFT = 'num-unsigned-shifts-impl-u8-overflowing_shr'

def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()

def terms(file, function):
    """The lines of the compiler's terms about one function, and about a trait that it may be of."""
    owner = '|'.join(map(re.escape, [function + '-', function.rpartition('-')[0] + '-members', 'ops-add-Add-', 'ops-bits-BitAnd-']))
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

def in_a_string(text):
    """`identity` with another clause and two spaces before `fn`, and the old one in a string."""
    at = text.index('fn identity')
    start, end = text.rindex('\n\n', 0, at) + 2, text.index('\n}\n', at) + 3
    return text[:start] + text[start:end].replace('fn identity', ' fn identity').replace('≡ value', '≢ value') + '\nconst OLD: &str = r"\n' + text[start:end] + '";\n' + text[end:]

def one_line(text):
    """`identity` with its header on one line."""
    at = text.index('fn identity')
    end = text.index('\n{\n', at)
    return text[:at] + re.sub(r'\s+', ' ', text[at:end]) + ' {\n' + text[end + 3:]

def without_clauses(text):
    """The terms of `identity` after the compiler lost its clauses."""
    return subprocess.run([sys.executable, '-B', os.path.join(HERE, 'lose_clause.py'), IDENTITY], input=text, text=True, stdout=subprocess.PIPE, check=True).stdout

same = lambda text: text
GHOST = '    ghost max: { Self → Other → Self-Output };'
NEAR = '    ghost near = { λ a. a };\n    ghost max = { λ a b. near a + b };'
OTHER_TRAIT = ('ops/other.rt', None, 'pub trait Add<Other = Self> {\n    type Output;\n\n    fn add(self, other: Other) -> Self::Output\n        ensures { ⊥ };\n}\n')
OTHER = 'unvalidated: a trait that may be another one'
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
    ('another trait of the same name elsewhere', 'traits', ADD, [OTHER_TRAIT], same, 'validated'),
    ('another trait of the same name, by its path', 'traits', ADD, [OTHER_TRAIT, ('ops.rt', None, lambda text: text + '\npub mod other;\n'), ('ops/add.rt', 'impl Add for u8 {', 'impl crate::ops::other::Add for u8 {')], same, "unvalidated: a trait or an `impl` that isn't found"),
    ('another trait that a macro makes', 'traits', BORROWED,
     [('ops/borrowed.rt', None, lambda text: re.sub(r'\bAdd, ', '', text, count=1)),
      ('ops/borrowed.rt', 'use ', 'mod inner {\n    macro_rules! make { ($v:vis) => { $v trait Add<Other = Self> { type Output; fn add(self, other: Other) -> Self::Output ensures { ⊥ }; } }; }\n    make!(pub);\n}\nuse self::inner::Add;\nuse ')], same, OTHER),
    ('another trait of the same name, by a `use`', 'traits', BORROWED,
     [OTHER_TRAIT, ('ops.rt', None, lambda text: text + '\npub mod other;\n'), ('ops/borrowed.rt', None, lambda text: 'use crate::ops::other::Add;\n' + re.sub(r'\bAdd, ', '', text, count=1))], same, OTHER),
    ('another name for a trait', 'traits', BORROWED, [('ops/borrowed.rt', None, lambda text: re.sub(r'\bAdd, ', '', text, count=1)), ('ops/borrowed.rt', 'use ', 'use crate::ops::Sub as Add;\nuse ')], same, OTHER),
    ('two wrappers with each other\'s names', 'wrappers', POW, [('num/wrappers/methods.rt', None, lambda text: re.sub(r'(?m)^use super::[^;]*;', 'use super::{Wrapping as Saturating, Saturating as Wrapping};', text, count=1))], same, 'unvalidated: a module in which `Saturating` may be another type'),
    ('a wrapper of the file itself', 'wrappers', POW, [('num/wrappers/methods.rt', None, lambda text: re.sub(r'(?m)^use super::[^;]*;', 'use super::Wrapping;\npub struct Saturating<T>(pub u8, pub T);', text, count=1))], same, 'unvalidated: a module in which `Saturating` may be another type'),
    ('a wrapper with another field', 'wrappers', POW, [('num/wrappers.rt', 'pub struct Saturating<T>(pub T);', 'pub struct Saturating<T>(pub T, pub u8);')], same, 'unvalidated: a module in which `Saturating` may be another type'),
    ('a primitive type\'s name for another', 'core', MAX, [('cmp.rt', 'use crate', 'type u32 = i32;\n\nuse crate')], same, 'unvalidated: a module in which `u32` may be another type'),
    ('a function with two spaces, and a copy in a string', 'core', IDENTITY, [('convert.rt', None, in_a_string)], same, 'mismatch: ensures: '),
    ('a lost clause before a brace on its line', 'core', IDENTITY, [('convert.rt', None, one_line)], without_clauses, 'mismatch: the compiler has no clause, and the text has: ensures'),
    ('a module that calls something else leb', 'core', MAX, [('cmp.rt', 'use crate', 'ghost { from native.Bool use ltb as leb };\n\nuse crate')], same, 'unvalidated: a module that gives `ltb` another meaning'),
    ('a macro that may give max another meaning', 'core', MAX, [('cmp.rt', 'use crate', 'macro_rules! name { ($v:vis $n:ident) => { ghost { from a.b use c as $n }; }; }\nname!(pub max);\n\nuse crate')], same, "unvalidated: a module with an item that isn't read"),
    ('a ghost max of the `impl` alone', 'traits', ADD, [with_ghosts(GHOST, '')[1], ('ops/add.rt', IMPL, IMPL + '    ghost max = { λ a b. a + b };\n')], said('Prim.Native.Nat.max'), 'unvalidated: the text: '),
    ('core\'s `specs` in a ghost of another crate', 'traits', AND, [], same, 'unvalidated: the text: ', 'other'),
    ('a macro\'s variable that is not the nearest', 'specs', SHIFT, [], lambda text: with_body(text, SHIFT + '-ensures-value', shadowed), 'unvalidated: $at@1'),
]

def edited(case):
    """The files of the source that a case changes, and its terms."""
    what, file, function, edits, change = case[:5]
    files = {}
    for path, old, new in edits:
        whole = os.path.join(ROOT, path)
        text = files.get(path) or (read(whole) if os.path.exists(whole) else '')
        assert old is None or old in text, (what, old)
        files[path] = text.replace(old, new, 1) if old else new(text) if callable(new) else new
        assert files[path] != text, (what, path)
    before = terms(file, function)
    after = change(before)
    assert change is same or before != after, what
    return files, after

def run(case, files, kernel):
    what, _, function, _, _, expected, crate = (*case, 'core')[:7]
    with tempfile.TemporaryDirectory() as folder:
        root = os.path.join(folder, 'library/core/src')
        shutil.copytree(ROOT, root)
        for path, text in {**{os.path.join(root, path): text for path, text in files.items()}, os.path.join(folder, 'kernel.txt'): kernel}.items():
            with open(path, 'w', encoding='utf-8') as f:
                f.write(text)
        done = subprocess.run([sys.executable, '-B', os.path.join(HERE, 'report.py'), crate, root, os.path.join(folder, 'work'), os.path.join(folder, 'kernel.txt')],
                              text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        try:
            outcomes = dict(line.split(': ', 1) for line in read(os.path.join(folder, 'work/outcomes.txt')).splitlines())
            absent = read(os.path.join(folder, 'work/absent.txt'))
        except OSError:
            return f'{what}: no outcome\n{done.stdout[-1500:]}'
    if expected is None:
        return None if f'\n{function}: public\n' in absent and function not in outcomes else f'{what}: not among the absent ones'
    found = outcomes.get(function, 'nothing')
    if done.returncode != found.startswith('mismatch'):
        return f'{what}: exit status {done.returncode}\n{done.stdout[-1500:]}'
    return None if (found == expected if expected == 'validated' else found.startswith(expected)) else f'{what}: {found}, and not {expected}'

def main():
    cases = [it for it in CASES if ''.join(sys.argv[1:]) in it[0]]
    made = [edited(it) for it in cases]
    with ThreadPoolExecutor(6) as pool:
        wrong = [it for it in pool.map(run, cases, *zip(*made)) if it]
    print('\n'.join(wrong + [f'{len(cases) - len(wrong)} of {len(cases)} misleading sources and terms have the right outcome']))
    sys.exit(bool(wrong))

if __name__ == '__main__':
    main()
