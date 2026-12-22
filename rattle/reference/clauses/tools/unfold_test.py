#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""usage: unfold_test.py

Gives tools/unfold.py small definitions, and compares what it makes of them with what it should be, or with a refusal."""
import os, sys
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from statements import tree
from unfold import Stuck, Unfolding, text_of

NAT = '(data "N")'
TYPE = '(Type 0)'
def call(function, *arguments):
    for it in arguments:
        function = f'({function} {it})'
    return function

def constant(name):
    return f'(def "{name}")'

# The trait `T` has the ghost `gives`, and its method `f` ensures `gives self other result`.
CLAUSE = '(let gives (Pi _ Self (Type 0)) (. Self-T gives) (((gives@0 self) other) result))'

def definitions(gives, clause=CLAUSE, own=('self', 'other'), limit='(def "Said")', members='(def "i-members")', cited=None, short=None):
    trait = lambda body: f'(lam this_target (lam Self (lam Self-T (lam these-ghosts (lam this-call (lam self (lam other {body})))))))'
    kind = lambda ty: f'(Pi this_target X (Pi Self {TYPE} (Pi Self-T M (Pi these-ghosts G (Pi this-call C (Pi self Self (Pi other Self {ty})))))))'
    at = lambda name: '(lam this_target ' + call(constant(name), 'this_target', NAT, call(members, 'this_target')) + ')'
    cite = call(constant('T-f-ensures-as-written'), 'this_target', 'Self', 'Self-T', 'these-ghosts', 'this-call', 'self', 'other', 'result')
    simple = f'(Pi this_target X (Pi these-ghosts G (Pi this-call C (Pi self {NAT} (Pi other {NAT} {TYPE})))))'
    limits = (f'(lam this_target (lam this-call (lam {own[0]} (lam {own[1]} {limit}))))',
              f'(Pi this_target X (Pi this-call C (Pi {own[0]} {NAT} (Pi {own[1]} {NAT} {TYPE}))))')
    inner = lambda text: text[text.index(' ', text.index('this_target') + 12) + 1:-1] if text.startswith('(Pi') else text[len('(lam this_target '):-1]
    said, of = trait('(def "Trivial")'), kind(TYPE)
    # The trait's clause for its own piece, under `this_target`, and the `impl` that cites it without that.
    in_short = {} if not short else {
        'T-f-requires': (f'(lam this_target (def "{short}"))', of),
        'T-f-requires.@abbrev': (inner(said), inner(of)),
        'i-f-requires': ('(lam this_target ' + call(constant('T-f-requires.@abbrev'), NAT, call(members, 'this_target')) + ')', simple),
    }
    return {
        'T-f-requires': (trait('(def "Trivial")'), kind(TYPE)),
        'T-f-ensures': (trait(f'(lam result {cite})'), kind(f'(Pi result Self {TYPE})')),
        'T-f-ensures-as-written': (trait(f'(lam result {clause})'), kind(f'(Pi result Self {TYPE})')),
        'i-members': (f'(lam this_target (let Self {TYPE} {NAT} (let gives (def "L") (def "l") (rec (gives {gives})))))', 'M'),
        'i-f-requires': (at('T-f-requires'), simple),
        'i-f-ensures': (at('T-f-ensures'), simple),
        'i-f-ensures-as-written': (at(cited or 'T-f-ensures-as-written'), simple),
        'i-f-total_if': limits, 'i-f-panics_only_if': limits, **in_short,
    }

def outcome(**given):
    them = {name: tuple(map(tree, map(lambda it: it if it[0] == '(' else f'({it} {it})', pair))) for name, pair in definitions(**given).items()}
    unfolding = Unfolding(lambda it: them[it][0], lambda it: them[it][1], lambda name: name if name in them else None)
    try:
        found = unfolding.unfolded('i-f', lambda start: sorted(it for it in them if it.startswith(start)))
    except Stuck as stuck:
        return 'refused'
    return tuple(text_of(found[it][0]) for it in ('i-f-ensures-as-written', 'i-f-panics_only_if'))

def lam(body, *names):
    for it in reversed(('this_target',) + names):
        body = f'(lam {it} {body})'
    return body

CLAUSES = ('these-ghosts', 'this-call', 'self', 'other', 'result')
LIMITS = ('this-call', 'self', 'other')
SUM = '(lam a (lam b (lam c ' + call(constant('Eq'), NAT, 'c', call(constant('+'), 'a', 'b')) + ')))'
SAID = lam(call(constant('Eq'), NAT, 'result', call(constant('+'), 'self', 'other')), *CLAUSES)
PLAIN = lam('(def "Said")', *LIMITS)
CASES = [  # What it shows, the definitions, and the two bodies that have to come out.
    ('a ghost at its arguments', dict(gives=SUM), (SAID, PLAIN)),
    ('a ghost that a `let` gives', dict(gives=f'(let $Gives {TYPE} (def "+") (lam a (lam b (lam c ((($Gives@0 a) b) c)))))'),
     (lam('((((def "+") self) other) result)', *CLAUSES), PLAIN)),
    ('a ghost that is a constant', dict(gives='(def "IsSum")'), (lam('((((def "IsSum") self) other) result)', *CLAUSES), PLAIN)),
    ('other names in the `impl`', dict(gives=SUM, own=('one', 'two'), limit='(((def "<") one) two)'),
     (SAID, lam('(((def "<") self) other)', *LIMITS))),
    ('names that change places', dict(gives=SUM, own=('other', 'self'), limit='(((def "<") other) self)'),
     (SAID, lam('(((def "<") self) other)', *LIMITS))),
    ('a binder that would catch an argument', dict(gives='(lam a (lam b (lam c ((def "Below") (lam self (((def "<") self) a))))))'), 'refused'),
    ('a binder of the same name that hides a parameter', dict(gives='(lam a (lam b (lam c ((def "Below") (lam a a)))))'), 'refused'),
    ('a variable of an outer binder', dict(gives='(lam a (lam b (lam c a@1)))'), 'refused'),
    ('a form that it doesn\'t know', dict(gives='(lam a (lam b (lam c (elim "Option" 1 a))))'), 'refused'),
    ('a clause that isn\'t the trait\'s', dict(gives=SUM, cited='T-f-ensures'), 'refused'),
    ('a ghost that the members don\'t have', dict(gives=SUM, clause='((. Self-T other_ghost) self)'), 'refused'),
    ('two parameters of one name', dict(gives=SUM, own=('one', 'one')), 'refused'),
    ('the short form in the trait\'s own piece', dict(gives=SUM, short='T-f-requires.@abbrev'), (SAID, PLAIN)),
    ('a short form of another definition', dict(gives=SUM, short='Other.@abbrev'), 'refused'),
    ('members that aren\'t known', dict(gives=SUM, members='(def "k")'),
     (lam('(let gives (Pi _ (data "N") (Type 0)) (. ((def "k") this_target) gives) (((gives@0 self) other) result))', *CLAUSES), PLAIN)),
]

def main():
    wrong = [f'{what}: {found}' for what, given, expected in CASES if (found := outcome(**given)) != expected]
    print('\n'.join(wrong + [f'{len(CASES) - len(wrong)} of {len(CASES)} terms worked out or refused rightly']))
    sys.exit(bool(wrong))

if __name__ == '__main__':
    main()
