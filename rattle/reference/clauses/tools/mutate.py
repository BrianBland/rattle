#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""usage: mutate.py SOURCE_ROOT WORK OUTCOMES.txt KERNEL.txt...

Changes the statement that the compiler gave for each function that OUTCOMES.txt calls validated, one place at a time,
and has the checker judge the function's unchanged text against it. The eight ways: a dropped conjunct,
swapped operands, another comparison, connective, width or definition of `specs` of the same type, another number, another
variable of the same type, a dropped `¬`, a clause that is lost whole, and a lost mark. A label's name isn't changed, since no statement has it, and `×` isn't turned into `⊎`. The
change is made in the kernel's term, before anything of this folder reads it but tools/unfold.py, for a trait's method. A mutant that is still validated is a
survivor: it is listed, and the exit status is 1.
"""
import collections, copy, itertools, os, re, sys
from concurrent.futures import ThreadPoolExecutor
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.setrecursionlimit(100000)
from chain import marks
from report import IMPORTS, KEYWORDS, compute, lists, numbers, project, shown, text_for, traits, write
from statements import AT, INTEGERS, OPERATIONS, RELATIONS, Contracts, Unknown, deep_contract, head, short, spine, statement, tree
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

def same_kind(name):
    """Another constant of the tables of src/Operations.antt, or another width, that takes and gives the same."""
    own = short(name)
    if own in AT:
        return f'Rattle-core-specs.Numbers.{list(AT)[(list(AT).index(own) + 1) % len(AT)]}'
    for table in OPERATIONS, RELATIONS:
        if own in table and table[own].takes:
            kind = lambda it: (table[it].takes, table[it].gives)
            # `pos` and `negsuc` are constructors, and the tables have three of the names of Int under another one.
            them = [it for it in table if kind(it) == kind(own) and it not in ('pos', 'negsuc', 'Some', 'magnitude', 'neg_ℤ', 'ltb_ℤ')]
            if own in them and len(them) > 1:
                new = them[(them.index(own) + 1) % len(them)]
                if 'ℤ' in new:
                    return f'RattleIntegers.Integer.{new}'
                if '.' not in new:
                    return f'native.Bool.{new}'
                return 'Rattle-core-specs.Numbers.' + new.replace('Widths.', 'Int.Widths.').replace('Operators.', 'Int.Operators.')
    return None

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
        if x[0] == 'def' and (new := TO.get(x[1].strip('"')) or same_kind(x[1].strip('"'))):
            yield 'another operator', ['def', f'"{new}"'] + x[2:]
        return
    if x[0] == 'con':
        if x[1] == '"std.Bool.Bool"':
            yield 'another number', x[:3] + ['"std.Bool.false"' if x[3] == '"std.Bool.true"' else '"std.Bool.true"']
        if x[3] in INTEGERS:
            yield 'another operator', x[:3] + [INTEGERS[1 - INTEGERS.index(x[3])]] + x[4:]
        for k in range(4, len(x)):
            for kind, new in mutants(x[k], types):
                yield kind, x[:k] + [new] + x[k + 1:]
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
        row = OPERATIONS.get(short(head(function))) or RELATIONS.get(short(head(function)))
        if row and not row.takes or short(head(function)) in AT:
            alike = False  # Operands of two sorts, or a width.
        else:
            alike = not row or len(row.takes) > 1 and row.takes[-1] == row.takes[-2]
        if head(function) == 'Prim.¬◌':
            yield 'a dropped negation', arguments[0]
        if len(arguments) >= 2 and alike and arguments[-1] != arguments[-2] and head(function) != 'native.List.length':
            yield 'swapped operands', applied(function, arguments[:-2] + [arguments[-1], arguments[-2]])
        for kind, new in mutants(function, types):
            yield kind, applied(new, arguments)
        # The first argument of a path or of `length` is a type, which another one would make no term.
        first = head(function) in ('std.Path.◌≡◌', 'std.Logic.◌≢◌', 'native.List.length') or short(head(function)) == 'Int.SomeIf'
        for k in range(first, len(arguments)):
            for kind, new in mutants(arguments[k], types):
                yield kind, applied(function, arguments[:k] + [new] + arguments[k + 1:])
        return
    start = {'lam': 2, 'Pi': 2, 'let': 3, '.': 1}.get(x[0], 0) if isinstance(x[0], str) else 0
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

def index(contracts, names):
    """`parts`: the names of each function's clauses. A name that ends in a keyword may be the start of a longer one."""
    contracts.parts, names = collections.defaultdict(list), set(names)
    for it in contracts.bodies:
        for m in re.finditer(r'-(?:requires|ensures|panics_only_if|total_if)(?=-[\w-]+(?:\.@abbrev)?$)', it):
            if it[:m.start()] in names:
                contracts.parts[it[:m.start()]].append(it)

def of_function(contracts, name):
    """(kind, contracts with one definition of the function changed)"""
    for part in sorted(contracts.parts.get(name, ())):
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

def judge(work, lib_marks, cases):
    """What the checker says of each (name, text, contract), by name. Eight parts are judged at a time."""
    def part(k):
        folder, mine = os.path.join(work, str(k)), cases[k::8]
        texts, contracts = {}, {}
        for _, text, deep in mine:
            texts.setdefault(text, f't{len(texts)}')
            contracts.setdefault(deep, f'c{len(contracts)}')
        project(folder, 'RattleMutants')
        write(folder, 'Lib', 'pub mod Report\n')
        write(folder, 'Report', IMPORTS.replace('use RattleReport.Statements as Compiler\n', '')
              + f'\nabbrev pub crate : Marks\ncrate = {lib_marks}\n'
              + ''.join(f'\nabbrev pub {it} : Text\n{it} = {as_antt(text)}\n' for text, it in texts.items())
              + ''.join(f'\nabbrev pub {it} : Contract {deep[0]} ({deep[1]})\n{it} = {deep[2]}\n' for deep, it in contracts.items())
              + '\n' + lists([f'    ("{own}", summarize (check_clauses crate {texts[text]} {contracts[deep]} {numbers(deep[2], text)})),\n'
                              for own, text, deep in mine]))
        return compute(folder, [it[0] for it in mine])
    found = {}
    with ThreadPoolExecutor(8) as pool:
        for it in pool.map(part, range(min(8, len(cases)))):
            found.update(it)
    return found

def main():
    root, work, outcomes, kernels = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4:]
    wanted = [line.split(':')[0] for line in open(outcomes, encoding='utf-8') if line.rstrip().endswith(': validated')]
    contracts, plain, expanded = Contracts(kernels), Crate(root), traits.Crate(root)
    for name in wanted:
        contracts.adopt(name)
    texts = {name: text_for(plain, expanded, name, contracts.of_traits.get(name))[0] for name in wanted}
    index(contracts, wanted)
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

    found = judge(work, lib_marks, [(own, texts[name], deep) for own, _, _, name, deep in made])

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
