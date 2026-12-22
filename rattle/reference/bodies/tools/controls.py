#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""usage: controls.py CRATE SOURCE KERNEL WORK

After mutants.py, for core: has AnTT refuse the claim about planted bugs. Two of each kind of mutant with arguments at which
the two sides differ, and the wrong texts below. For a bug `B`, `B` claims by `refl` that the checker accepts the function,
and has to be refused with TypeMismatch in `B`; `B-differs` has to be admitted, and says what the two sides give at those
arguments. A wrong text that isn't covered has `B-parses` instead, so that it isn't refused as a syntax error."""
import json, os, re, sys
from crate import *
from mutants import MODULE
from report_bodies import unfolded

SIGN, BODY = 'num-signed-signs-impl-i8-is_negative', 'self < 0'
UNCOVERED = [  # (name, what to replace in SIGN's text, by what)
    ('async', 'pub const fn', 'pub async fn'),
    ('attribute', 'pub const fn', '#[unproved] pub const fn'),
    ('reference', '(self)', '(&self)'),
    ('another-result', '-> bool', '-> u8'),
    ('another-type', 'impl i8', 'impl u8'),
    ('a-type-of-its-own', 'impl i8', 'impl Own'),
    ('generic-impl', 'impl i8', 'impl<T> i8'),
    ('generic', 'is_negative(self)', 'is_negative<T>(self)'),
    ('another-parameter', '(self)', '(self, other: i8)'),
    ('loop', BODY, 'while self < 0 {} self < 0'),
    ('unknown-call', BODY, 'other(self) < 0'),
    ('call-of-itself', BODY, 'Self::is_negative(self)'),
    ('literal-too-large', BODY, 'self < 256'),
    ('literal-of-another-type', BODY, 'self < 0_u8'),
    ('item-in-a-body', BODY, 'fn f() {} self < 0'),
    ('constant-in-a-body', BODY, 'const self: i8 = 1; self < 0'),
    ('use-in-a-body', BODY, 'use a::b; self < 0'),
    ('macro', BODY, 'm!(self < 0)'),
    ('negated-twice-as-a-text', BODY, '0 < self'),
    ('a-semicolon', BODY, 'self < 0;'),
    ('an-assignment-of-a-constant', BODY, 'let x = self; x = 0; x < 0'),
    ('chained-comparison', BODY, 'self < 0 < 0'),
    ('closure', BODY, '(|x: i8| x < 0)(self)'),
    ('tuple', BODY, '(self, 0).0 < 0'),
    ('two-members', BODY, 'self < 0 } pub fn b(self) -> bool { true'),
]
ALIKE = [  # Other texts for the same MIR, which have to be accepted: so the refusals above aren't of any change at all.
    ('parentheses', BODY, '(self) < (0)'), ('return', BODY, 'return self < 0;'), ('a-let', BODY, 'let x = self; x < 0'),
    ('a-suffix', BODY, 'self < 0_i8'), ('hexadecimal', BODY, 'self < 0x0'), ('a-comment', BODY, '/* > */ self < 0 // >'),
    ('a-block', BODY, '{ self < 0 }'), ('a-hidden-variable', BODY, 'let x = 1_u8; let x = self; x < 0'),
    ('what-a-return-leaves-out', BODY, 'return self < 0; true'),
]

def main():
    crate, source, kernel, work = sys.argv[1:]
    library = Library(Crate(source), Kernel(kernel, crate))
    planted = json.load(open(os.path.join(work, 'planted.json'), encoding='utf-8'))
    out, claims, wanted = [], [], {}
    def claim(name, fns, code, number):
        claims.append(f'\n  pub {name} : check_entry bits64 members constants {fns} (without {number} checked)\n      '
                      f'(RattleBodies.Program.entry_of {number} {fns}) (function_of {number} {code}) ≡ true\n  {name} = refl\n')
    for kind, them in planted.items():
        for k, (function, new, verdict) in enumerate(them):
            side = kind.split(':')[0]
            name = re.sub(r'\W+', '-', kind.replace('&&', 'and').replace('||', 'or').replace('!', 'not').replace('`-`', 'minus')).strip('-') + f'-{k}'
            number = library.number(function)
            out.append(f'-- {function}\nabbrev pub {name}-new : ' + ('Function' if side == 'MIR' else 'Text') + f'\n{name}-new = ' + (new if side == 'MIR' else as_text(new.encode())) + '\n\n')
            fns = 'functions' if side == 'MIR' else f'(with_text {number} {name}-new functions)'
            code = 'mir' if side == 'text' else f'(with_mir {number} {name}-new mir)'
            claim(name, fns, code, number)
            wanted[name] = False
            # mismatch (ARGUMENTS) (ok V) faulted
            parts, depth, word = [], 0, ''
            for c in verdict[len('mismatch '):].replace('std.', '') + ' ':
                depth += (c in '([') - (c in ')]')
                if c == ' ' and not depth: parts.append(word); word = ''
                else: word += c
            args, a, b = [it for it in parts if it]
            claims.append(f'\n  pub {name}-differs : (run_source bits64 members constants {fns} (suc (length checked)) {number} {args} ≡ {a}) ×\n'
                          f'      (run_mir bits64 members constants {fns} {code} (suc (length checked)) {number} {args} ≡ {b})\n  {name}-differs = (refl, refl)\n')
            wanted[f'{name}-differs'] = True
    text, number = library.entry(SIGN)[0][0], library.number(SIGN)
    for them, good in ((UNCOVERED, False), (ALIKE, True)):
        for name, old, new in them:
            if text.count(old) != 1: sys.exit(f'{name}: the text has {old!r} {text.count(old)} times')
            name = f'text-{name}' if not good else f'alike-{name}'
            out.append(f'abbrev pub {name}-new : Text\n{name}-new = {as_text(text.replace(old, new).encode())}\n\n')
            claim(name, f'(with_text {number} {name}-new functions)', 'mir', number)
            wanted[name] = good
            if not good:
                claims.append(f'\n  pub {name}-parses : elim (file {name}-new) as (λ _. Bool) [ none ↦ false | some _ ↦ true ] ≡ true\n  {name}-parses = refl\n')
                wanted[f'{name}-parses'] = True
    head = MODULE.replace('constant_by_text, eq_result, function_of, is_listed, stage_of', 'constant_by_text, eq_result, function_of, is_listed, run_mir, run_source, stage_of')
    head = head.replace('from std.Bool use cond, not, ◌&&◌', 'from std.Bool use Bool, cond, false, not, true, ◌&&◌').replace('from std.List', 'from Rattle.syntax.specs.Grammar use file\nfrom RattleLanguage.Syntax use ' + ', '.join(f'{s}{w}' for s in 'iu' for w in (8, 16, 32, 64, 128)) + '\nfrom RattleLanguage.Value use bool, int\nfrom RattleValidate.Result use faulted\nfrom std.List', 1)
    head = head.replace('\nabbrev without', 'from std.Path use refl, ◌≡◌\n\nabbrev without', 1)
    write(work, 'Controls', head + ''.join(out) + unfolded() + ''.join(claims))
    write(work, 'Lib', ''.join(f'pub mod {it}\n' for it in ['Crate', 'Passes', 'Controls']))
    done = antt(work, 'check', '--no-advice', 'src/Controls.antt').stdout
    with open(os.path.join(work, 'controls.txt'), 'w', encoding='utf-8') as f: f.write(done)
    refused = dict((m[2] or m[3], m[1]) for m in re.finditer(r'^src/Controls\.antt:\d+:\d+: (\w+): (?:in `([^`]+)`|[^\n]*\(in `([^`]+)`\))', done, re.M) if m[1] != 'warning')
    wrong = [f'{name}: refused, and has to be admitted' for name, good in wanted.items() if good and name in refused]
    wrong += [f'{name}: {refused.get(name, "admitted")}, and has to be refused with TypeMismatch' for name, good in wanted.items() if not good and refused.get(name) != 'TypeMismatch']
    wrong += [f'{name}: refused, and is no control' for name in refused if name not in wanted]
    bad = sum(not good for good in wanted.values())
    count = re.search(r'^src/Controls\.antt: (\d+) declaration\(s\) admitted, (\d+) rejected, 0 with holes', done, re.M)
    if not count or int(count[2]) != bad: wrong.append(f'{count and count[0]}, and not {bad} rejected\n{done[:2500]}')
    if wrong: print('\n'.join(wrong)); sys.exit(1)
    pairs = sum(name.endswith('-differs') for name in wanted)
    print(f'{bad} of {bad} planted bugs refused, {pairs} of them with arguments at which the two sides differ; {len(ALIKE)} texts that mean the same accepted')

if __name__ == '__main__':
    main()
