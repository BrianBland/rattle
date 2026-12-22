#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""usage: mutate_texts.py SOURCE_ROOT WORK OUTCOMES.txt KERNEL.txt...

The other side of mutate.py: the compiler's statements stay, and the texts get a mistake, one place at a time. Of the
functions that OUTCOMES.txt calls validated, it takes one for each way that clauses are written, where the width of a type
and a long number don't make another way. The checker has to refuse each changed text, and most of them for what they
say: a text that it can no longer read is counted apart. The ways are another operator, another name of `specs` that takes
and gives the same, another width, another number, another name of the same type, a dropped `¬`, conjunct, clause or mark, a renamed
clause, another keyword, and `Wrapping` for `Saturating` or the other way round. A changed text that is still validated is a
survivor: it is listed, and the exit status is 1.
"""
import collections, os, re, sys
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.setrecursionlimit(100000)
from chain import marks
from mutate import judge
from report import shown, text_for, traits
from statements import Contracts, deep_contract, statement
from texts import HERE, Crate

NEAR = {'≤': '<', '<': '≤', '≥': '>', '>': '≥', '≡': '≢', '≢': '≡', '+': '-', '-': '+', '*': '+', '/': '%', '%': '/', '^': '*',
        '×': '⊎', '⊎': '×', '→': '×', '+ℤ': '-ℤ', '-ℤ': '+ℤ', '*ℤ': '+ℤ', '<ℤ': '≤ℤ', '≤ℤ': '<ℤ', 'min': 'max', 'max': 'min',
        'true': 'false', 'false': 'true', 'pos': 'negsuc', '.old': '.new', '.new': '.old', '.0': '.1', '.1': '.0',
        'leb': 'ltb', 'ltb': 'eqb', 'eqb': 'leb'}
KEYWORD = re.compile(r'(?<![\w-])(requires|ensures|total_if|panics_only_if)( [\w-]+)? \{')
# `ghost gives: { … } = {` in a trait and `ghost gives = {` in an `impl`. No type in core has a brace.
GHOST = re.compile(r'(?<![\w-])ghost (\w+)(?:: \{[^{}]*\})? = \{')
TOKEN = re.compile(r'0x[0-9a-f_]+|\d+|(?:specs::)[\w:]+|specs\.[\w.]+|\.\w[\w-]*|\w+|[-+*<≤]ℤ|[^\w\s]')

def same_kinds():
    """Of each name of `specs` that Operations.antt lists, the next one of the same table that takes and gives the same."""
    text = open(os.path.join(HERE, '../src/Operations.antt'), encoding='utf-8').read()
    kinds = collections.defaultdict(list)
    for which, written, takes, gives in re.findall(r'^  (fixed|holding) \[ (.*?) \] \[ (.*?) \] (.*?)λ T v\.', text, re.M):
        for style in ('.', '::'):
            for it in re.findall(rf'"(specs{re.escape(style)}[^"]*)"', written)[:1]:
                kinds[which, takes, gives, style].append(it)
    kinds['widths'] = re.findall(r'^  \("(\S+)", \w+\),$', text, re.M)
    return {it: them[(k + 1) % len(them)] for them in kinds.values() if len(them) > 1 for k, it in enumerate(them)}

def closing(text, start):
    depth = 0
    for k in range(start, len(text)):
        depth += {'{': 1, '(': 1, '}': -1, ')': -1}.get(text[k], 0)
        if depth == 0:
            return k
    raise ValueError(text[start:start + 80])

def ghosts(text):
    """Of each ghost that a clause of a trait's method names, where it is given: by the `impl`, or else by the trait."""
    said = ' '.join(text[m.end():closing(text, m.end() - 1)] for m in KEYWORD.finditer(text))
    found = {}
    for m in GHOST.finditer(text):
        if re.search(rf'(?<![\w.]){m[1]}\b', said):
            found[m[1]] = m
    return found.values()

def names_of(text):
    """The types of the parameters and of the result, as they are written."""
    start = re.search(r'\bfn \w+', text).end()
    if text[start] == '<':
        start = text.index('(', start)
    end = closing(text, start)
    types = {name: ty.strip() for name, ty in re.findall(r'(\w+): ([^,()]+)', text[start + 1:end])}
    head = re.search(r'^impl(?:<[^>]*>)? (.*?) \{$', text, re.M)
    if head and re.match(r'\s*self\b', text[start + 1:end]):
        types['self'] = head[1].split(' for ')[-1]
    if m := re.match(r' -> (.*?)\s*(?=requires|ensures|total_if|panics_only_if|where|\{)', text[end + 1:], re.S):
        types['result'] = m[1]
    owner = head and head[1].split(' for ')[-1]
    integer = lambda ty: re.sub(r'^(?:NonZero<)?([ui])(?:\d+|size)>?$', r'\1', ty)
    return {name: integer(owner if ty == 'Self' and owner else ty) for name, ty in types.items()}

def mistakes(text, others):
    """(kind, start, end, what stands there instead)"""
    types = names_of(text)
    if m := re.search(r'^ *#\[total\]\n', text, re.M):
        yield 'a dropped mark', m.start(), m.end(), ''
    for m in KEYWORD.finditer(text):
        start, end = m.end(), closing(text, m.end() - 1)
        yield 'a dropped clause', m.start(), end + 1, ''
        if m[1] in ('requires', 'ensures'):
            yield 'a renamed clause', *(m.span(2) if m[2] else (m.end(1), m.end(1))), ' other_name'
            if m[1] == 'requires':
                yield 'another keyword', *m.span(1), 'ensures'
        yield from in_body(text, start, end, types, others, m[1] == 'ensures')
    for m in ghosts(text):
        start, end = m.end(), closing(text, m.end() - 1)
        yield 'a dropped ghost', m.start(), end + 2, ''
        names = re.match(r'\s*λ ([^.]*)\.', text[start:end])
        # The type of each isn't written here. Where two differ, the changed text can't be read.
        bound = [it for it in names[1].split() if it != '_'] if names else []
        begin = start + names.end() if names else start
        yield from in_body(text, begin, end, {it: 'one' for it in bound}, others, True)
        if len(bound) > 1:
            yield 'swapped parameters', start + names.start(1), start + names.end(1), ' '.join([bound[1], bound[0], *names[1].split()[2:]])
    if m := re.search(r'\b(Wrapping|Saturating)<', text):
        new = {'Wrapping': 'Saturating', 'Saturating': 'Wrapping'}[m[1]]
        yield 'another type', 0, len(text), re.sub(rf'\b{m[1]}<', f'{new}<', text)
    if m := re.search(r'\btrait (\w+)', text):
        yield 'another trait', *m.span(1), m[1] + 'Other'

def in_body(text, start, end, types, others, has_result):
    """The mistakes between two braces."""
    body, depth, cuts = text[start:end], 0, []
    for it in re.finditer(r'[()×→⊎λ]', body):
        depth += {'(': 1, ')': -1}.get(it[0], 0)
        if depth == 0 and it[0] not in '()':
            cuts.append((it[0], it.start()))
    if cuts and all(kind == '×' for kind, _ in cuts):
        at = [0] + [k for _, k in cuts] + [len(body)]
        for k in range(len(at) - 1):
            here = (0, at[1] + len('×')) if k == 0 else (at[k], at[k + 1])
            yield 'a dropped conjunct', start + here[0], start + here[1], ' '
    for it in TOKEN.finditer(body):
        here = (start + it.start(), start + it.end())
        if it[0] in NEAR:
            yield 'another operator', *here, NEAR[it[0]]
        elif it[0] in others:
            yield 'another width' if '::At' in it[0] else 'another name of `specs`', *here, others[it[0]]
        elif it[0] == '¬':
            yield 'a dropped negation', *here, ''
        elif it[0][0].isdigit():
            yield 'another number', *here, str(int(it[0].replace('_', ''), 0) + 1)
        for name, ty in types.items():
            if types.get(it[0]) == ty and name != it[0] and (name != 'result' or has_result):
                yield 'another name', *here, name

def main():
    root, work, outcomes, kernels = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4:]
    contracts, plain, expanded, others = Contracts(kernels), Crate(root), traits.Crate(root), same_kinds()
    lib_marks = marks(os.path.relpath(os.path.join(root, 'lib.rt'), os.path.join(HERE, '..', '..', '..')))
    chosen = {}
    for line in open(outcomes, encoding='utf-8'):
        if line.rstrip().endswith(': validated'):
            name = line.split(':')[0]
            text = text_for(plain, expanded, name, contracts.adopt(name) and contracts.of_traits[name])[0]
            said = ' '.join(text[m.start():closing(text, m.end() - 1) + 1] for m in [*KEYWORD.finditer(text), *ghosts(text)])
            shape = re.sub(r'\s+', ' ', re.sub(r'::At(\d+|Word)\b|(?<!\w)(0x\w+|\d{2,})', 'N', said))
            chosen.setdefault(shape, (name, text))
    made = []
    for name, text in chosen.values():
        deep, seen = deep_contract(contracts, statement(contracts, name)), {text}
        for kind, start, end, new in mistakes(text, others):
            changed = text[:start] + new + text[end:]
            if changed not in seen:
                seen.add(changed)
                line = text.count('\n', 0, start)
                made.append((f'm{len(made)}', kind, f'{name}: {new or "nothing"} for {text[start:end]!r} in {text.split(chr(10))[line].strip()!r}', changed, deep))
    found = judge(work, lib_marks, [(own, changed, deep) for own, _, _, changed, deep in made])

    kinds, survivors, lines = collections.defaultdict(collections.Counter), [], []
    for own, kind, place, *_ in made:
        text = shown(found[own])
        lines.append(f'{kind}: {place}: {text}\n')
        outcome = 'agrees' if text.endswith('agrees') else 'undecided' if 'undecided' in text else \
            'unread' if text.startswith('is_left_out') else 'mismatch'
        kinds[kind][outcome] += 1
        if outcome == 'agrees':
            survivors.append(lines[-1])
    with open(os.path.join(work, 'verdicts.txt'), 'w', encoding='utf-8') as f:
        f.writelines(lines)
    total = collections.Counter()
    for kind, count in sorted(kinds.items()):
        total.update(count)
        print(f'{sum(count.values()):6}  {kind}: {count["mismatch"]} with a counterexample or another form, '
              f'{count["undecided"]} undecided, {count["unread"]} not read')
    print(f'{len(made) - len(survivors)} of {len(made)} changed texts of {len(chosen)} functions refused, '
          f'{total["mismatch"] + total["undecided"]} of them for what they say')
    if survivors or not made:
        print(''.join(survivors[:40]))
        sys.exit(1)

if __name__ == '__main__':
    main()
