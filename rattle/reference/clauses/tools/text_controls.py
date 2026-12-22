#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""usage: text_controls.py write | judge REPORT

Plants one mistake at a time in the texts of src/Texts.antt, and claims in controls/src/Chain.antt that each still says
what the compiler stated. `judge` reads what antt says of that file. A control counts only if the changed text can still
be read, which another claim says and antt admits, so that it's refused for what it says. The `unread-` edits are of forms
that the reader has to leave out, which is a claim too. The `right-` edits change
no meaning, and have to be admitted.
"""
import collections, os, re, sys
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from chain import HEAD, IMPORTS, block, claim, claims, crates
from texts import HERE, cut

OUT = os.path.join(HERE, '../controls/src/Chain.antt')
CLAUSE = re.compile(r'^ *(requires|ensures|total_if|panics_only_if)( \w+)? \{ (.*) \}$\n?', re.M)
# Each keeps the sorts, so the text can still be read.
NEAR = {' ≤ ': ' < ', ' < ': ' ≤ ', ' ≥ ': ' > ', ' > ': ' ≥ ', ' ≡ ': ' ≢ ', ' ≢ ': ' ≡ ', ' + ': ' - ', ' - ': ' + ',
        ' * ': ' + ', ' / ': ' % ', ' % ': ' / ', ' ^ ': ' * ', ' × ': ' ⊎ ', ' ⊎ ': ' × ', ' → ': ' × '}
WORDS = {'min': 'max', 'max': 'min', 'true': 'false', '.old': '.new', '.new': '.old'}

def mistakes(text):
    """(kind, start, end, what stands there instead)"""
    signature = re.search(r'fn [\w]+(?:<[^>]*>)?\((.*?)\)(?: -> (.*))?$', text, re.M)
    types = {name: ty for name, ty in re.findall(r'(\w+): ([^,]+)', signature[1])}
    owner = re.search(r'^impl.*?(\S+(?:<.*>)?) \{$', text.lstrip(), re.M)
    if re.match(r'(&(mut )?)?self\b', signature[1]):
        types['self'] = {'&self': '&', '&mut self': '&mut '}.get(signature[1].split(',')[0], '') + owner[1]
    types['result'] = signature[2] or '()'
    if len(names := [it for it in types if it not in ('self', 'result')]) > 1 and types[names[0]] == types[names[1]]:
        start = signature.start(1)
        other = {names[0]: names[1], names[1]: names[0]}
        swapped = re.sub(r'\w+(?=:)', lambda m: other.get(m[0], m[0]), signature[1])
        yield 'swapped parameters', start, signature.end(1), swapped
    if m := re.search(r'^ *#\[total\]\n', text, re.M):
        yield 'a dropped mark', m.start(), m.end(), ''
    head = re.search(r'^ *(pub )?(const )?(unsafe )?fn ', text, re.M).start()
    yield 'unread: another mark', head, head, '#[partial]\n'
    if owner is None and '#[total]' not in text:
        yield 'an added mark', head, head, '#[total]\n'
    if '#[total]' not in text:
        yield 'unread: a mark above a comment', head, head, '#[partial]\n/// Text.\n'
    clauses = list(CLAUSE.finditer(text))
    for one, two in zip(clauses, clauses[1:]):
        if one[1] == two[1]:
            yield 'reordered clauses', one.start(), two.end(), two[0] + one[0]
            if one[2] or one[1] == 'ensures':
                yield 'unread: two clauses of one name', *(two.span(2) if two[2] else (two.end(1), two.end(1))), one[2] or ' value'
    for it in re.finditer(r': (u\d+|usize)\b', signature[0]):
        yield 'unread: another type', signature.start() + it.start(1), signature.start() + it.end(1), 'i32'
    for m in clauses:
        yield 'a dropped clause', m.start(), m.end(), ''
        if m[1] in ('requires', 'ensures'):
            yield 'a renamed clause', *(m.span(2) if m[2] else (m.end(1), m.end(1))), ' other'
        if 'result' not in m[3] and m[1] != 'ensures':
            yield 'another keyword', *m.span(1), 'ensures'
        said, start = m[3], m.start(3)
        if m[1] in ('requires', 'ensures'):
            yield 'unread: an IO clause', *(m.span(2) if m[2] else (m.end(1), m.end(1))), ' io'
        yield 'unread: a star', m.end(1), m.end(1), '*'
        yield 'a negation', start, m.end(3), f'¬ ({said})'
        yield 'unread: another operator', start, m.end(3), f'({said}) ↔ ({said})'
        for it in re.finditer(r'(?<![\w.)] )\b([\w.]+) ([-<≤/%]) ([\w.]+)\b(?! [-*/%^+(\w])', said):
            if it[1] != it[3]:
                yield 'swapped operands', start + it.start(), start + it.end(), f'{it[3]} {it[2]} {it[1]}'
        parts = said.split(' × ') if not re.search(r'[()→⊎]', re.sub(r'\([^()→⊎]*\)', '', said)) else [said]
        at = start
        for k, part in enumerate(parts if len(parts) > 1 else []):
            last = k == len(parts) - 1
            yield 'a dropped conjunct', at - 3 * last, at + len(part) + 3 * (not last), ''
            at += len(part) + 3
        if len(parts) == 3:
            yield 'a regrouped product', start + len(parts[0]) + 3, m.end(3), f'({parts[1]} × {parts[2]})'
        for old, new in NEAR.items():
            for it in re.finditer(re.escape(old), said):
                yield 'another operator', start + it.start(), start + it.end(), new
        for it in re.finditer(r'(?<![\w.])(0x[0-9a-f]+|\d+)', said):
            yield 'another number', start + it.start(), start + it.end(), str(int(it[1], 0) + 1)
        for it in re.finditer(r'\.?\b[a-z]\w*', said):
            here = (start + it.start(), start + it.end())
            if it[0] in WORDS:
                yield 'another word', *here, WORDS[it[0]]
            for other, ty in types.items():
                if types.get(it[0]) == ty and other != it[0] and (other != 'result' or m[1] == 'ensures'):
                    yield 'another name', *here, other
        for it in re.finditer(r'\(([^()]* [-+] [^()]*)\)(?= [*/])|(?<=[*] )\(([^()]* [+] [^()]*)\)', said):
            yield 'dropped parentheses', start + it.start(), start + it.end(), it[1] or it[2]

def harmless(text):
    for m in CLAUSE.finditer(text):
        yield 'parentheses around it all', *m.span(3), f'({m[3]})'
        if ' ' in m[3]:
            # The text of several lines has to start on the line after its brace.
            yield 'more lines', m.start(3) - 1, m.end(3), '\n   ' + m[3].replace(' ', '\n   ')
        for it in re.finditer(r'(?<![\w.])(0x[0-9a-f]+|\d+)', m[3]):
            n = int(it[1], 0)
            yield 'the same number', m.start(3) + it.start(), m.start(3) + it.end(), f'{n:_}' if it[1][:2] == '0x' else hex(n)
        return

def controls():
    out, listing = [], []
    for name, crate, binders, rest, arguments in claims():
        text = cut(name)[1]
        seen = {text}
        for verdict, edits in ('right', harmless(text)), ('wrong', mistakes(text)):
            k = 0
            for kind, start, end, new in edits:
                if verdict == 'wrong' and crate == 'core' and kind == 'an added mark':
                    continue  # The crate has it.
                changed = text[:start] + new + text[end:]
                if changed in seen:
                    continue
                seen.add(changed)
                k += 1
                own_verdict = 'unread' if kind.startswith('unread: ') else verdict
                own = f'{own_verdict}-{k}-{name}'
                listing.append((own, own_verdict, kind, name))
                size = lambda it: len(it.encode())
                shown = lambda it: re.sub(r'\s+', ' ', it).strip() or 'nothing'
                bytes_of = '[ ' + ', '.join(map(str, new.encode())) + ' ]' if new else '[]'
                goal = claim(own, own, crate, binders, rest, arguments).replace('Texts.', '')
                out.append(f'''
  -- {kind}: {shown(new)} for {shown(text[start:end])}
  abbrev pub {own}-text : Text
  {own}-text = edited {size(text[:start])} {size(text[start:end])} {bytes_of} Texts.{name}
  pub {own}-reads : was_read (read_item {crate} {own}-text) ≡ {str(own_verdict != 'unread').lower()}
  {own}-reads = refl
''' + ('' if own_verdict == 'unread' else goal.replace(f'{crate} {own}', f'{crate} {own}-text')))
    head = HEAD + '-- Written by tools/text_controls.py: AnTT has to refuse each `wrong-` claim, and to admit the others. Don\'t edit it.\n'
    more = ('from RattleClauses.Words use Text\nfrom native.List use drop, take\n')
    imports = IMPORTS.format(texts='RattleClauses.Texts', more=', was_read', path=', ◌≡◌').replace('use [], ◌∷◌', 'use [], ◌++◌, ◌∷◌')
    edited = ('-- The text with other bytes at a place.\nabbrev pub edited : (start length : ℕ) → Text → Text → Text\n'
              'edited start length new text = take start text ++ (new ++ drop (start + length) text)\n\n')
    imports = imports.replace('refl, ℕ,', 'refl, ℕ, ◌+◌,')
    return head + imports + more + '\n' + crates() + edited + block() + ''.join(out), listing

def judge(report):
    written, listing = controls()
    if written != open(OUT, encoding='utf-8').read():
        sys.exit('controls/src/Chain.antt is out of date')
    text = open(report, encoding='utf-8').read()
    refused = collections.defaultdict(set)
    for m in re.finditer(r'^src/Chain\.antt:\d+:\d+: (?!warning|note)(.*)$', text, re.M):
        words = re.match(r'(\w+): in `([^`]+)`', m[1])
        refused[words[2] if words else ''].add(words[1] if words else m[1])
    counts = re.search(r'^src/Chain\.antt: (\d+) declaration\(s\) admitted, (\d+) rejected, 0 with holes', text, re.M)
    expected = {own for own, verdict, _, _ in listing if verdict == 'wrong'}
    unread = sum(verdict == 'unread' for _, verdict, _, _ in listing)
    failures, kinds, functions = [], collections.Counter(), collections.Counter()
    for own, verdict, kind, name in listing:
        if verdict == 'wrong':
            if refused.get(own) == {'TypeMismatch'}:
                kinds[kind] += 1
                functions[name] += 1
            else:
                failures.append(f'{own} ({kind}): {refused.get(own) or "ACCEPTED"}')
    failures += [f'{name or "the file"}: {sorted(why)}, which no control expects' for name, why in refused.items() if name not in expected]
    if not counts or (int(counts[1]), int(counts[2])) != (3 + 3 * len(listing) - unread - len(expected), len(expected)):
        failures.append(f'the counts of antt: {counts and counts[0]}, for {len(listing)} texts and {len(expected)} controls')
    for kind, count in sorted(kinds.items()):
        print(f'{count:5}  {kind}')
    print(f'fewest for one function: {min((functions[name] for name, *_ in claims()), default=0)}, '
          f'harmless edits admitted: {len(listing) - len(expected) - unread}, not read, as AnTT shows: {unread}')
    if failures:
        print('\n'.join(failures[:40]))
        sys.exit(f'{sum(kinds.values())} of {len(expected)} wrong texts refused, {len(failures)} failures')
    print(f'{sum(kinds.values())} of {len(expected)} wrong texts refused')

if sys.argv[1] == 'write':
    with open(OUT, 'w', encoding='utf-8', newline='\n') as f:
        f.write(controls()[0])
else:
    judge(sys.argv[2])
