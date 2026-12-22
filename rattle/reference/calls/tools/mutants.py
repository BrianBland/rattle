#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""usage: mutants.py CRATE SOURCE.rt KERNEL.txt WORK

Changes the compiler's MIR of each function of a crate in one place at a time, and has the checker judge the function
against its unchanged text. The other functions stay as they are. The kinds:

- of a call: two arguments swapped, another callee of the same types, a number that no function has, the call dropped,
  its result put into another local, an argument replaced by another local of the same type, and two calls in the other
  order
- of anything else: another operator, an operator at another type, an overflow that wraps, operands swapped, another constant, an assignment dropped,
  the arms of a `cond` swapped, and another local returned

A mutant that is still validated is a survivor: it is listed, and the exit status is 1. The ones in ALIKE mean the same as
the original, and have to be validated.
"""
import collections, os, re, sys
from concurrent.futures import ThreadPoolExecutor
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from crate import as_text, bodies, callers_first, conv, crate_module, functions_of, project, types_of, verdicts, write
from statements import tree

OTHER = {'add': 'sub', 'sub': 'add', 'mul': 'add', 'div': 'rem', 'rem': 'div',
         'lt': 'le', 'le': 'lt', 'gt': 'ge', 'ge': 'gt', 'eq': 'ne', 'ne': 'eq'}

# In `unused_call(a, b)` nothing reads local 3, which gets the result of the call, and local 2 is a copy of `a`, local 0.
# So the result may go into local 1, 2 or 7, which nothing reads either before it is set again, and `a` may be returned.
ALIKE = {('chain', 'a result in another local', 'unused_call', f'(Mir.seq (Mir.call {local} ') for local in (1, 2, 7)} | {
    ('chain', 'another result', 'unused_call', '(Mir.return (Mir.copy 0))')}

def shown(x):
    return x if isinstance(x, str) else '(' + ' '.join(map(shown, x)) + ')'

def items(x):
    """The elements of `(a ∷ (b ∷ []))`."""
    found = []
    while x != '[]':
        found.append(x[0])
        x = x[2]
    return found

def as_list(xs):
    out = '[]'
    for x in reversed(xs):
        out = [x, '∷', out]
    return out

def swaps(xs):
    for j in range(len(xs)):
        for k in range(j):
            if xs[j] != xs[k]:
                new = list(xs)
                new[j], new[k] = xs[k], xs[j]
                yield new

def mutants(x, types, signatures):
    """(kind, a changed body). `types` are those of the locals, and `signatures` those of the functions by number."""
    if isinstance(x, str):
        return
    def others(operand):
        """The locals of the type of the local that the operand copies."""
        if operand[0] == 'Mir.copy' and int(operand[1]) < len(types):
            for local, ty in enumerate(types):
                if ty == types[int(operand[1])] and str(local) != operand[1]:
                    yield ['Mir.copy', str(local)]
    if not isinstance(x[0], str):
        pass
    elif x[0] == 'Mir.seq':
        if x[1][0] == 'Mir.call':
            yield 'a dropped call', x[2]
            if x[2][0] == 'Mir.seq' and x[2][1][0] == 'Mir.call':
                yield 'two calls in the other order', ['Mir.seq', x[2][1], ['Mir.seq', x[1], x[2][2]]]
        if x[1][0] == 'Mir.assign':
            yield 'a dropped assignment', x[2]
    if x[0] == 'Mir.call':
        own, arguments = x[2][1], items(x[3])
        for new in swaps(arguments):
            yield 'swapped arguments', x[:3] + [as_list(new)]
        for number, signature in signatures.items():
            if number != own and signature == signatures.get(own):
                yield 'another callee', x[:2] + [['Mir.function', number, '[]'], x[3]]
        yield 'an unknown callee', x[:2] + [['Mir.function', '7', '[]'], x[3]]
        for new in others(['Mir.copy', x[1]]):
            yield 'a result in another local', [x[0], new[1]] + x[2:]
        for k, argument in enumerate(arguments):
            for new in others(argument):
                yield 'another argument', x[:3] + [as_list(arguments[:k] + [new] + arguments[k + 1:])]
    if x[0] == 'Mir.binary':
        op = x[1] if isinstance(x[1], str) else x[1][0]
        new = 'Mir.' + OTHER[op.split('.')[1]]
        yield 'another operator', [x[0], new if isinstance(x[1], str) else [new, x[1][1]]] + x[2:]
        if not isinstance(x[1], str):
            yield 'an overflow that wraps', [x[0], [op, 'Mir.wrapping']] + x[2:]
        yield 'an operator at another type', x[:2] + [['Mir.int', 'Mir.u8'] if x[2] != ['Mir.int', 'Mir.u8'] else ['Mir.int', 'Mir.u16']] + x[3:]
        if x[3] != x[4]:
            yield 'swapped operands', x[:3] + [x[4], x[3]]
    if x[0] == 'Mir.constant':
        yield 'another constant', x[:2] + [str(int(x[2]) + 1)]
    if x[0] == 'Mir.cond' and x[2] != x[3]:
        yield 'swapped arms', x[:2] + [x[3], x[2]]
    if x[0] == 'Mir.return':
        for new in others(x[1]):
            yield 'another result', [x[0], new]
    for k in range(isinstance(x[0], str), len(x)):  # A list of operands starts with an operand.
        for kind, new in mutants(x[k], types, signatures):
            yield kind, x[:k] + [new] + x[k + 1:]

def all_mutants(functions):
    """[(kind, the function's name, its new MIR as text)]"""
    signatures = {str(number): types_of(body) for _, number, body in functions}
    made = []
    for name, _, body in functions:
        text = conv(body)
        at = text.index('body = ') + len('body = ')
        fields = dict((it[0], it[1]) for it in body[1:])
        locals_of = types_of(body)[:-1] + variables(fields['variables'])
        seen = {text}
        for kind, new in mutants(tree(text[at:-2]), locals_of, signatures):
            changed = text[:at] + shown(new) + ' }'
            if changed not in seen:
                seen.add(changed)
                made.append((kind, name, changed))
    return made

def variables(x):
    from crate import elements
    return [conv(it).strip('()').split('Mir.')[-1] for it in elements(x)]

MODULE = '''use RattleLanguage.Syntax as Mir
from Rattle.base.specs.Text use Text
from RattleCalls.Program use Functions, Items, items_of, keep, number_of, signature_in
from RattleCalls.Report use Verdict, judge, unvalidated
from RattleIntegers.Integer use negative, pos
from RattleLanguage.Syntax use Function, FunctionId
from RattleLanguage.Target use bits64
from RattleCrate.Crate use functions, names, text
from native.Bool use eqb
from std.Bool use cond
from std.List use List, [], ◌∷◌, ◌++◌
from std.Option use none, some

-- The compiler's functions, with one of them replaced.
abbrev pub with : FunctionId → Function → Functions → Functions
with id f [] = []
with id f ((own, g) ∷ rest) = cond (eqb id own) ((id, f) ∷ rest) ((own, g) ∷ with id f rest)

-- The verdict on the function of this name, in that list.
abbrev pub on : Items → Functions → Text → FunctionId → Verdict
on items fns name id =
    judge bits64 items fns names [ pos 0, pos 1, pos 2, pos 3, pos 7, pos 100, negative 1 ] name id
      (number_of name (keep bits64 items fns names)) (signature_in items name)

'''

def verdict_of(work, definitions, asked):
    """{own: words} for (own, the text's name, the list of functions, the function's name, its number), as antt computes
    them. Writes the module Mutants, with these definitions, into the project."""
    texts = list(dict.fromkeys(it[1] for it in asked))
    entry = '      ({}, on items {} {} {}),\n'
    write(work, 'Lib', 'pub mod Crate\npub mod Mutants\n')
    write(work, 'Mutants', MODULE + definitions + ''.join(
        f'abbrev pub all-{k} : List (Text × Verdict)\nall-{k} = elim (items_of {text}) [\n  | none ↦ [\n'
        + ''.join('      ({}, unvalidated),\n'.format(as_text(own.encode())) for own, it, *_ in asked if it == text) + '  ]\n  | some items ↦ [\n'
        + ''.join(entry.format(as_text(own.encode()), fns, as_text(name.encode()), number)
                  for own, it, fns, name, number in asked if it == text) + '  ] ]\n\n' for k, text in enumerate(texts))
        + 'abbrev pub all : List (Text × Verdict)\nall = ' + ' ++ '.join(f'all-{k}' for k in range(len(texts))) + '\n')
    return verdicts(work, 'Mutants', [it[0] for it in asked])

def main():
    crate, source, kernel, work = sys.argv[1:]
    functions = functions_of(crate, bodies(kernel))
    number = {name: n for name, n, _ in functions}
    made = all_mutants(functions)
    module = crate_module(open(source, 'rb').read(), functions)
    parts = [[(f'm{k}', *made[k]) for k in range(len(made)) if k % 4 == j] for j in range(4)]
    def judge_part(j):
        folder = os.path.join(work, str(j))
        project(folder, 'RattleCrate')
        write(folder, 'Crate', module)
        definitions = ''.join(f'abbrev pub {own} : Function\n{own} = {mir}\n\n' for own, _, _, mir in parts[j])
        return verdict_of(folder, definitions, [(own, 'text', f'(with {number[name]} {own} functions)', name, number[name])
                                                for own, _, name, _ in parts[j]])
    found = {}
    with ThreadPoolExecutor(4) as pool:
        for it in pool.map(judge_part, range(4)):
            found.update(it)
    alike = {it for it in ALIKE if it[0] == crate}
    seen = set()
    kinds, survivors = collections.defaultdict(collections.Counter), []
    with open(os.path.join(work, 'verdicts.txt'), 'w', encoding='utf-8') as f:
        for k, (kind, name, mir) in enumerate(made):
            verdict = found[f'm{k}']
            f.write(f'{kind}: {name}: {verdict}: {mir[mir.index("body = "):]}\n')
            kinds[kind][verdict.split()[0]] += 1
            same = {it for it in alike if it[1:3] == (kind, name) and it[3] in mir}
            if verdict == 'validated' and same:
                seen |= same
            elif verdict == 'validated':
                survivors.append(f'survivor: {kind}: {name}: {mir[mir.index("body = "):]}')
    for kind, count in sorted(kinds.items()):
        print(f'{sum(count.values()):6}  {kind}: {count["mismatch"]} with arguments at which the two differ, {count["unvalidated"]} without')
    print(f'{len(made) - len(survivors) - len(seen)} of {len(made)} mutants of {len(functions)} functions of {crate} refused'
          + f', and the other {len(seen)} mean the same' * bool(seen))
    survivors += [f'not validated, and has to be: {it}' for it in alike - seen]
    if survivors or not made:
        print('\n'.join(survivors))
        sys.exit(1)

if __name__ == '__main__':
    main()
