#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""usage: controls.py write | controls.py judge REPORT.txt

write: plants one mistake at a time in the readings of src/Readings.antt, wherever its kind fits, and writes them to
controls/src/Readings.antt. Each wrong reading is a `Contract` of its own, with the claim that it is what the compiler
stated. One right reading of each function goes the same way.
judge: reads what `antt check` said of that file. Each claim of a wrong reading has to be refused as a TypeMismatch.
Each contract, wrong or not, and each claim of a right reading has to be admitted.
"""
import collections, os, re, sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOURCE, OUT = os.path.join(HERE, 'src/Readings.antt'), os.path.join(HERE, 'controls/src/Readings.antt')
BLOCK = re.compile(r'abbrev pub (\S+) : Contract \[ ?(.*?) ?\] (.+)\n\1 = record \{\n  requires = (.*);\n  ensures = (.*);\n'
                   r'  ends = (.*);\n  panics = (.*);\n\}\n\npub \1-same : (.*) →\n    (statement .*)\n\1-same (.*) = refl\n')

def tree(text):
    stack = [[]]
    for token in re.findall(r'[()]|[^\s()]+', text):
        if token == '(':
            stack.append([])
        elif token == ')':
            done = stack.pop()
            stack[-1].append(done)
        else:
            stack[-1].append(token)
    return stack[0]

def text_of(x):
    return x if isinstance(x, str) else '(' + ' '.join(map(text_of, x)) + ')'

def top(x):
    return ' '.join(map(text_of, x))

def index(variable):
    x, k = variable[1], 0
    while x != 'here':
        x, k = x[1], k + 1
    return k

def variable(k):
    return ['variable', 'here'] if k == 0 else ['variable', ['next', variable(k - 1)[1]]]

def at_nodes(x, change):
    """Every result of changing one node of x."""
    yield from change(x)
    for k, part in enumerate(x):
        if isinstance(part, list) and x[0] != 'variable':
            for new in at_nodes(part, change):
                yield x[:k] + [new] + x[k + 1:]

NEAR = {'at_least': 'greater', 'greater': 'at_least', 'at_most': 'less', 'less': 'at_most'}
LAST = {'old_of': 'new_of', 'new_of': 'old_of'}
PAIRS = ('equal', 'differ', 'less', 'at_most', 'greater', 'at_least', 'plus', 'minus', 'times', 'over', 'rest', 'power',
         'least', 'greatest', 'implies')

def kinds(sorts):
    def dropped(x):
        if x[0] == 'both':
            yield from (part if isinstance(part, list) else [part] for part in x[1:])
        if x[0] == 'three':
            yield from (['both'] + x[1:k] + x[k + 1:] for k in (1, 2, 3))
    def swapped(x):
        if x[0] in PAIRS and x[-1] != x[-2]:
            yield x[:-2] + [x[-1], x[-2]]
    def compared(x):
        if x[0] in NEAR:
            yield [NEAR[x[0]]] + x[1:]
    def literal(x):
        if x[0] == 'number':
            yield ['number', str(int(x[1]) + 1)]
        if x[0] == 'truth':
            yield ['truth', {'true': 'false', 'false': 'true'}[x[1]]]
    def renamed(x):
        if x[0] == 'variable':
            k = index(x)
            yield from (variable(j) for j, sort in enumerate(sorts) if j != k and sort == sorts[k])
    def joined(x):
        if x[0] == 'both':
            yield ['either'] + x[1:]
        if x[0] == 'either':
            yield ['both'] + x[1:]
    def moment(x):
        if x[0] in LAST:
            yield [LAST[x[0]]] + x[1:]
    def nested(x):
        if x[0] == 'three':
            yield ['both', x[1], ['both', x[2], x[3]]]
    return {'a dropped conjunct': dropped, 'swapped operands': swapped, 'a comparison off by one': compared,
            'a changed literal': literal, 'a wrong name': renamed, 'a sum and a product exchanged': joined,
            'old for new': moment, 'a regrouped product': nested}

NAMED = re.compile(r'record \{ name = "([^"]*)"; states = (.*?) \}')

def named(parts):
    return '[ ' + ', '.join(f'record {{ name = "{n}"; states = {s} }}' for n, s in parts) + ' ]' if parts else '[]'

def mistakes(sorts, result, fields):
    requires, ensures, ends, panics = fields
    for place, text, inside in ((0, requires, sorts), (1, ensures, [result] + sorts)):
        parts = NAMED.findall(text)
        word = ('requires', 'ensures')[place]
        def with_parts(new):
            return [named(new) if k == place else it for k, it in enumerate(fields)]
        for k, (name, states) in enumerate(parts):
            yield f'a dropped {word}', with_parts(parts[:k] + parts[k + 1:])
            yield f'a renamed clause', with_parts(parts[:k] + [(name + 'x', states)] + parts[k + 1:])
            for kind, change in kinds(inside).items():
                for new in at_nodes(tree(states), change):
                    yield kind, with_parts(parts[:k] + [(name, top(new))] + parts[k + 1:])
        if len(parts) > 1:
            yield 'reordered clauses', with_parts(parts[1:] + parts[:1])
    if panics.startswith('by_clause ('):
        for kind, change in kinds(sorts).items():
            for new in at_nodes(tree(panics[len('by_clause ('):-1]), change):
                yield kind, [requires, ensures, ends, f'by_clause ({top(new)})']
    yield 'a wrong mark', [requires, ensures, 'unsaid' if ends == 'by_mark' else 'by_mark', panics]
    yield 'a wrong mark', [requires, ensures, ends, 'unsaid' if panics != 'unsaid' else 'by_mark']

def controls():
    text = open(SOURCE, encoding='utf-8').read()
    blocks = BLOCK.findall(text)
    if len(blocks) != len(re.findall(r'^\S+ = record \{$', text, re.M)):
        sys.exit('controls.py cannot read all of src/Readings.antt')
    imports = text[re.search(r'\n(?:from|use) ', text).start():text.index('\n-- One type parameter')]
    head = '-- Copyright 2026 Open Rattle contributors\n-- SPDX-License-Identifier: Apache-2.0\n\n' \
        '-- Written by tools/controls.py: each `wrong-` claim here is of a reading that differs from the text, and AnTT has to refuse it. Don\'t edit it.'
    imports = imports.replace('use Bool, List, refl,', 'use Bool, List, false, refl,')
    out, listing = [head + imports + 'from RattleClauses.Readings use only\n'], []
    for name, sorts, result, *fields, binders, meaning, arguments in blocks:
        sorts = [it.strip() for it in sorts.split(',')] if sorts else []
        bare = result[1:-1] if result[0] == '(' and result[-1] == ')' else result
        inside = [it[1:-1] if it[:1] == '(' and it[-1:] == ')' else it for it in sorts]
        seen = {tuple(fields)}
        chosen = [('right', 'as it is', fields)]
        for kind, new in mistakes(inside, bare, fields):
            if tuple(new) not in seen:
                seen.add(tuple(new))
                chosen.append(('wrong', kind, new))
        for k, (verdict, kind, new) in enumerate(chosen):
            own = f'{verdict}-{k}-{name}'
            listing.append((own, verdict, kind, name))
            claim = meaning.replace(f'}} {name} result', f'}} {own} result')
            assert claim != meaning
            out.append(f'''
-- {kind}
abbrev pub {own} : Contract [{', '.join(sorts)}] {result}
{own} = record {{ requires = {new[0]}; ensures = {new[1]}; ends = {new[2]}; panics = {new[3]} }}
pub {own}-same : {binders} →
    {claim}
{own}-same {arguments} = refl
'''.replace('[', '[ ').replace(']', ' ]').replace('[  ', '[ ').replace('  ]', ' ]').replace('[ ]', '[]'))
    return ''.join(out), listing

def judge(report):
    written, listing = controls()
    if written != open(OUT, encoding='utf-8').read():
        sys.exit('controls/src/Readings.antt is out of date')
    text = open(report, encoding='utf-8').read()
    refused = collections.defaultdict(set)
    for m in re.finditer(r'^src/Readings\.antt:\d+:\d+: (?!warning|note)(.*)$', text, re.M):
        words = re.match(r'(\w+): in `([^`]+)`', m[1])
        refused[words[2] if words else ''].add(words[1] if words else m[1])
    counts = re.search(r'^src/Readings\.antt: (\d+) declaration\(s\) admitted, (\d+) rejected, 0 with holes', text, re.M)
    failures, kinds_refused, functions = [], collections.Counter(), collections.Counter()
    expected = {f'{own}-same' for own, verdict, _, _ in listing if verdict == 'wrong'}
    for own, verdict, kind, name in listing:
        if verdict == 'wrong':
            if refused.get(f'{own}-same') == {'TypeMismatch'}:
                kinds_refused[kind] += 1
                functions[name] += 1
            else:
                failures.append(f'{own} ({kind}): {refused.get(own + "-same") or "ACCEPTED"}')
    failures += [f'{name or "the file"}: {sorted(why)}, which no control expects' for name, why in refused.items() if name not in expected]
    if not counts or (int(counts[1]), int(counts[2])) != (2 * len(listing) - len(expected), len(expected)):
        failures.append(f'the counts of antt: {counts and counts[0]}, for {len(listing)} contracts and {len(expected)} controls')
    for kind, count in sorted(kinds_refused.items()):
        print(f'{count:5}  {kind}')
    print(f'fewest for one function: {min(functions.values(), default=0)}, right readings admitted: {len(listing) - len(expected)}')
    if failures:
        print('\n'.join(failures[:40]))
        sys.exit(f'{sum(kinds_refused.values())} of {len(expected)} planted bugs refused, {len(failures)} failures')
    print(f'{sum(kinds_refused.values())} of {len(expected)} planted bugs refused')

if sys.argv[1] == 'write':
    with open(OUT, 'w', encoding='utf-8', newline='\n') as f:
        f.write(controls()[0])
else:
    judge(sys.argv[2])
