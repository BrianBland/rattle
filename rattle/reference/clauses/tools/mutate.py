#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""usage: mutate.py SOURCE_ROOT WORK OUTCOMES.txt KERNEL.txt...

Changes the statement that the compiler gave for each function that OUTCOMES.txt calls validated, one place at a time,
and has the checker judge the function's unchanged text against it. The seven ways: a dropped conjunct,
swapped operands, another comparison or connective, another number, another variable of the same type, a clause that is
lost whole, and a lost mark. A label's name isn't changed, since no statement has it, and `×` isn't turned into `⊎`. The
change is made in the kernel's term, before anything of this folder reads it. A mutant that is still validated is a
survivor: it is listed, and the exit status is 1.
"""
import collections, copy, itertools, os, re, sys
from concurrent.futures import ThreadPoolExecutor
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.setrecursionlimit(100000)
from chain import marks
from report import IMPORTS, KEYWORDS, block, compute, numbers, project, shown, write
from statements import Contracts, Unknown, deep_contract, head, spine, statement, tree
from texts import HERE, Crate, as_antt

TO = {
    'Prim.Native.Nat.◌<◌': 'Prim.Native.Nat.◌≤◌', 'Prim.Native.Nat.◌≤◌': 'Prim.Native.Nat.◌<◌',
    'std.Path.◌≡◌': 'std.Logic.◌≢◌', 'std.Logic.◌≢◌': 'std.Path.◌≡◌',
    'Prim.Native.Nat.◌+◌': 'Prim.Native.Nat.◌-◌', 'Prim.Native.Nat.◌-◌': 'Prim.Native.Nat.◌+◌',
    'Prim.Native.Nat.◌*◌': 'Prim.Native.Nat.◌+◌', 'Prim.Native.Nat.◌/◌': 'Prim.Native.Nat.◌%◌',
    'Prim.Native.Nat.◌%◌': 'Prim.Native.Nat.◌/◌', 'Prim.Native.Nat.◌^◌': 'Prim.Native.Nat.◌*◌',
    'Prim.Native.Nat.min': 'Prim.Native.Nat.max', 'Prim.Native.Nat.max': 'Prim.Native.Nat.min',
    'RattleGenerated.Prelude.◌>◌': 'RattleGenerated.Prelude.◌≥◌', 'RattleGenerated.Prelude.◌≥◌': 'RattleGenerated.Prelude.◌>◌',
}

def text_of(x):
    return x if isinstance(x, str) else '(' + ' '.join(map(text_of, x)) + ')'

def mutants(x, types):
    """(kind, the changed tree) for every place in the body of a clause. `types` are those of the binders."""
    if isinstance(x, str):
        for other, ty in types.items():
            if other != x and x in types and ty == types[x]:
                yield 'another variable', other
        return
    if x[0] == 'lit':
        n = sum(int(byte, 16) << 8 * k for k, byte in enumerate(x[2].strip('[]').split())) + 1
        yield 'another number', x[:2] + ['[' + ' '.join(f'{it:02x}' for it in n.to_bytes((n.bit_length() + 7) // 8 or 1, 'little')) + ']']
        return
    if x[0] in ('def', 'data', 'record', 'Type'):
        if x[0] == 'def' and (new := TO.get(x[1].strip('"'))):
            yield 'another operator', ['def', f'"{new}"'] + x[2:]
        return
    if x[0] == 'con':
        if x[1] == '"std.Bool.Bool"':
            yield 'another number', x[:3] + ['"std.Bool.false"' if x[3] == '"std.Bool.true"' else '"std.Bool.true"']
        return
    if x[0] == 'Sg':
        for k in range(1, len(x)):
            rest = [part[1] for j, part in enumerate(x[1:], 1) if j != k]
            yield 'a dropped conjunct', rest[0] if len(rest) == 1 else ['Sg'] + [[str(j), it] for j, it in enumerate(rest)]
        for k in range(1, len(x)):
            for kind, new in mutants(x[k][1], types):
                yield kind, x[:k] + [[x[k][0], new]] + x[k + 1:]
        return
    if x[0] == 'Pi':
        yield 'another operator', ['Sg', ['0', x[2]], ['1', x[3]]]
        yield 'swapped operands', x[:2] + [x[3], x[2]]
    function, arguments = spine(x)
    if arguments:
        def applied(f, them):
            for it in them:
                f = [f, it]
            return f
        if len(arguments) >= 2 and arguments[-1] != arguments[-2] and head(function) != 'native.List.length':
            yield 'swapped operands', applied(function, arguments[:-2] + [arguments[-1], arguments[-2]])
        for kind, new in mutants(function, types):
            yield kind, applied(new, arguments)
        # The first argument of a path or of `length` is a type, which another one would make no term.
        first = head(function) in ('std.Path.◌≡◌', 'std.Logic.◌≢◌', 'native.List.length')
        for k in range(first, len(arguments)):
            for kind, new in mutants(arguments[k], types):
                yield kind, applied(function, arguments[:k] + [new] + arguments[k + 1:])
        return
    start = {'lam': 2, 'Pi': 2, 'let': 4, '.': 1}.get(x[0], 0) if isinstance(x[0], str) else 0
    for k in range(start, len(x)):
        if x[0] == '.' and k == 2:
            if x[2] in ('old', 'new'):
                yield 'another variable', x[:2] + [{'old': 'new', 'new': 'old'}[x[2]]]
            continue
        for kind, new in mutants(x[k], types):
            yield kind, x[:k] + [new] + x[k + 1:]

def inside(contracts, name):
    """The binders' types, the body of a clause's definition, and what puts a new body back."""
    x, ty = tree(contracts.bodies[name]), tree(contracts.types[name])
    outer, types = [], {}
    while x[0] == 'lam' or x[0] == 'let' and x[1] == 'Self':
        if x[0] == 'lam':
            types[x[1]] = ty[2]
            ty = ty[3]
        outer.append(x[:-1])
        x = x[-1]
    def back(body):
        for it in reversed(outer):
            body = it + [body]
        return body
    return types, x, back

TRIVIAL = ['def', '"RattleGenerated.Prelude.⊤"']

def of_function(contracts, name):
    """(kind, contracts with one definition of the function changed)"""
    parts = [it for it in contracts.bodies if re.fullmatch(
        re.escape(name) + r'-(requires|ensures|panics_only_if|total_if)-[\w-]+(\.@abbrev)?', it)]
    for part in sorted(parts):
        if not part.endswith('.@abbrev') and part + '.@abbrev' in contracts.bodies:
            continue
        types, body, back = inside(contracts, part)
        if body[0] == 'Sg' and body[1][0] != '0':  # The list of the labeled clauses.
            changes = [('a dropped conjunct', body[:k] + body[k + 1:]) for k in range(1, len(body))] if len(body) > 2 else []
        else:
            changes = [('a dropped conjunct', TRIVIAL)] if body != TRIVIAL else []
            changes += list(mutants(body, types))
        for kind, new in changes:
            own = copy.copy(contracts)
            own.bodies = collections.ChainMap({}, contracts.bodies)
            own.bodies[part] = text_of(back(new))
            yield kind, f'{part}: {text_of(new)[:200]}', own

def without(contracts, name):
    """(kind, contracts in which the compiler lost a mark or a whole `requires` or `ensures` of the function)"""
    for keyword, kind in (('requires', 'a lost clause'), ('ensures', 'a lost clause'), ('total_if', 'a lost mark'),
                          ('panics_only_if', 'a lost mark')):
        part = f'{name}-{keyword}'
        part = f'{part}.@abbrev' if f'{part}.@abbrev' in contracts.bodies else part
        # A clause's body names `NAME-KEYWORD-as-written`, and a mark's is an empty list.
        body = contracts.bodies[part]
        written = f'{name}-{keyword}-as-written' in body
        empty = {'total_if': '"RattleGenerated.Logic.Claims.AllOf"', 'panics_only_if': '"RattleGenerated.Logic.Claims.AnyOf"'}
        if not (written if keyword in ('requires', 'ensures') else empty.get(keyword, '-') in body and not written):
            continue
        x = tree(body)
        outer = []
        while x[0] == 'lam':
            outer.append(x[:-1])
            x = x[-1]
        x = ['def', '"RattleOwnership.Formula.Forms.Never"' if keyword == 'total_if' else '"RattleOwnership.Formula.Forms.Trivial"', '𝓁']
        for it in reversed(outer):
            x = it + [x]
        own = copy.copy(contracts)
        own.bodies = collections.ChainMap({}, contracts.bodies)
        own.bodies[part] = text_of(x)
        yield kind, part, own

def main():
    root, work, outcomes, kernels = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4:]
    wanted = [line.split(':')[0] for line in open(outcomes, encoding='utf-8') if line.rstrip().endswith(': validated')]
    contracts, texts = Contracts(kernels), Crate(root)
    lib_marks = marks(os.path.relpath(os.path.join(root, 'lib.rt'), os.path.join(HERE, '..', '..', '..')))
    made, unread, seen, same = [], [], set(), 0
    for name in wanted:
        right = deep_contract(contracts, statement(contracts, name))
        for kind, place, own in itertools.chain(of_function(contracts, name), without(contracts, name)):
            try:
                deep = deep_contract(own, statement(own, name))
            except Unknown as unknown:
                unread.append((kind, place, unknown))
                continue
            if deep == right:
                sys.exit(f'a mutant that changes nothing: {place}')
            if (name, deep) not in seen:
                seen.add((name, deep))
                made.append((f'm{len(made)}', kind, place, name, deep))
            else:
                same += 1

    parts = [made[k::4] for k in range(4)]
    def judge(k):
        folder = os.path.join(work, str(k))
        project(folder, 'RattleMutants')
        used = sorted({it[3] for it in parts[k]})
        write(folder, 'Lib', 'pub mod Report\n')
        write(folder, 'Report', IMPORTS.replace('use RattleReport.Statements as Compiler\n', '')
              + f'\nabbrev pub crate : Marks\ncrate = {lib_marks}\n'
              + ''.join(f'\nabbrev pub {name}-text : Text\n{name}-text = {as_antt(texts.text(name)[0])}\n' for name in used)
              + ''.join(f'\nabbrev pub {own} : Contract {deep[0]} ({deep[1]})\n{own} = {deep[2]}\n' for own, _, _, _, deep in parts[k])
              + '\n' + block() + '\n  pub all : List (String × Summary)\n  all = [\n'
              + ''.join(f'    ("{own}", summarize (check_clauses crate {name}-text {own} {numbers(deep[2], texts.text(name)[0])})),\n'
                        for own, _, _, name, deep in parts[k]) + '  ]\n')
        return compute(folder, [it[0] for it in parts[k]])
    found = {}
    with ThreadPoolExecutor(4) as pool:
        for it in pool.map(judge, range(4)):
            found.update(it)

    kinds, survivors, undecided = collections.defaultdict(collections.Counter), [], []
    for own, kind, place, name, _ in made:
        text = shown(found[own])
        outcome = 'agrees' if text.endswith('agrees') else 'undecided' if 'undecided' in text else \
            'mismatch' if re.match(r'(requires|ensures|total_if|panics_only_if): |has other', text) else 'other'
        kinds[kind][outcome] += 1
        if outcome in ('agrees', 'other'):
            survivors.append(f'{outcome}: {kind}: {place}: {text}')
        if outcome == 'undecided':
            undecided.append(f'{kind}: {place}')
    with open(os.path.join(work, 'undecided.txt'), 'w', encoding='utf-8') as f:
        f.writelines(it + '\n' for it in undecided)
    with open(os.path.join(work, 'verdicts.txt'), 'w', encoding='utf-8') as f:
        f.writelines(f'{kind}: {place}: {shown(found[own])}\n' for own, kind, place, *_ in made)
    for kind, count in sorted(kinds.items()):
        print(f'{sum(count.values()):6}  {kind}: {count["mismatch"]} with a counterexample or another form, {count["undecided"]} undecided')
    print(f'{same} more that are the same as another one of the list')
    print(f'{len(unread)} more that tools/statements.py refuses to read')
    print(f'{len(made) - len(survivors)} of {len(made)} mutants of {len(wanted)} functions refused')
    if survivors or not made:
        print('\n'.join(survivors[:40]))
        sys.exit(1)

if __name__ == '__main__':
    main()
