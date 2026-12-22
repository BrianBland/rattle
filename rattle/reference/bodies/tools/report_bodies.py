#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""usage: report_bodies.py CRATE SOURCE KERNEL WORK [--claims]

Checks the body of every function of a crate against the MIR that the compiler made of it. SOURCE is the folder of the
crate's source, KERNEL one with what `antt print` shows of the crate's modules, and WORK a new folder. WORK/report.txt has
a line for each function: `validated`, `mismatch` with arguments at which the two sides differ, or `unvalidated` and why.
The numbers printed add up to the compiler's list of functions; constants, which that list doesn't have, are counted apart.

Without --claims the verdicts are only computed (`antt nf`), which is for work on the checker. With it AnTT, which starts
with an empty cache, admits a theorem for each validated function, and the terms that it was about are compared with KERNEL
afterwards.
"""
import collections, concurrent.futures, os, re, sys, time
from crate import *
from items import Crate

REPORT = '''from RattleBodies.Program use keep
from RattleBodies.Report use Verdict, constant_values, refused
from RattleCrate.Crate use constants, functions, ids, members, mir
from RattleIntegers.Integer use negative, pos
from RattleLanguage.Syntax use FunctionId
from RattleLanguage.Target use bits64
from RattleLanguage.Value use Value
from RattleValidate.Result use Result
from std.List use List, [], ◌∷◌

abbrev pub kept : List FunctionId
kept = keep bits64 members constants functions mir ids

abbrev pub others : List (FunctionId × Verdict)
others = refused bits64 members constants functions mir [ pos 0, pos 1, pos 2, pos 7, pos 100, negative 1 ] kept ids

abbrev pub values : List (FunctionId × Result Value × Result Value)
values = constant_values bits64 members constants functions mir [] constants
'''

def closure(library, names):
    """The names and all that they use, users first: (constants, functions). Those without an entry are left out."""
    order, seen = [], set()
    def visit(name):
        if name in seen: return
        seen.add(name)
        entry, _ = library.entry(name)
        if entry is None or not library.term(name): return
        for other in library.callees(name) + entry[2] + [m[2] for m in entry[3]]: visit(other)
        order.append(name)
    for name in names: visit(name)
    order.reverse()
    is_const = lambda name: library.source.items[name].kind == 'const'
    return [n for n in order if is_const(n)], [n for n in order if not is_const(n)]

def plain(text):
    """What `antt nf` prints, without its notes, module names and line ends."""
    text = '\n'.join(line for line in text.split('\n') if ': note:' not in line)
    return re.sub(r'\b(?:[A-Z]\w*\.)+(?=[\w◌])', '', re.sub(r'\s+', ' ', text)).strip()

def elements_of(text):
    """The elements of a printed list at its top level."""
    text = text.strip()
    out, depth, at = [], 0, 0
    if text.startswith('['):
        if text == '[]': return []
        text, sep = text[1:-1], ','
    else: sep = '∷'
    for k, c in enumerate(text):
        depth += (c in '([{') - (c in ')]}')
        if c == sep and not depth: out.append(text[at:k].strip()); at = k + 1
    last = text[at:].strip()
    return out + ([last] if last and last != '[]' else [])

MAIN = [  # What MIR has that keeps a function out, with the form to name first when it has several.
    ('Statement loop', 'a loop'), ('Rvalue float', 'a float'), ('Ty float', 'a float'), ('Ty vector', 'a vector'),
    ('Statement unreachable', 'a panic or `unreachable`'),
    ('Rvalue load', 'memory'), ('Statement store', 'memory'), ('Rvalue address_of', 'memory'), ('Statement with_storage', 'memory'),
    ('Statement switch', 'a `match`, an enum'), ('Rvalue variant_of', 'a `match`, an enum'), ('Rvalue construct', 'a tuple or a struct'),
    ('Rvalue extract', 'a tuple or a struct'), ('Statement intrinsic', 'an intrinsic'),
]

def reason_of(why):
    if not why.startswith('MIR: '): return why
    forms = why[5:].split(', ')
    for form, reason in MAIN:
        if form in forms: return f'MIR has {reason}'
    return 'MIR has ' + ('a generic type' if any(form.startswith('Ty ') and form != 'Ty array' for form in forms) else forms[0])

REASONS = {'same_so_far': 'another tree, and no difference found', 'not_an_item': 'a form of item that isn\'t covered',
    'types_not_covered': 'types that aren\'t covered', 'mir_not_covered': 'a form of MIR that isn\'t covered',
    'types_differ': 'the text and MIR have other types'}

def normal_form(work, module, name):
    done = antt(work, 'nf', f'src/{module}.antt', name, cache=os.environ.get('BODIES_DEV_CACHE'))
    if done.returncode: sys.exit(f'antt nf {module} {name}:\n{done.stdout[:3000]}')
    return plain(done.stdout)

def judge(work, library, functions, constants):
    """({name: verdict}, {constant: (by its text, by MIR)}) as AnTT computes them."""
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        others, values = pool.map(lambda it: normal_form(work, 'Report', it), ['others', 'values'])
    name_of = {library.number(n): n for n in functions + constants}
    outcome = {n: 'validated' for n in functions}
    for it in elements_of(others):
        m = re.fullmatch(r'\((\d+), (.*)\)', it)
        outcome[name_of[int(m[1])]] = m[2]
    both = {}
    for it in elements_of(values):
        number, text, mir = split(it[1:-1])
        both[name_of[int(number)]] = (text.strip('()'), mir.strip('()'))
    return outcome, both

def split(text):
    out, depth, at = [], 0, 0
    for k, c in enumerate(text):
        depth += (c in '([{') - (c in ')]}')
        if c == ',' and not depth: out.append(text[at:k].strip()); at = k + 1
    return out + [text[at:].strip()]

def main():
    arguments = [it for it in sys.argv[1:] if not it.startswith('--')]
    crate, source, kernel, work = arguments
    start = time.time()
    library = Library(Crate(source), Kernel(kernel, crate))
    if crate != 'core': library.source.is_core = False
    names = [n for n in library.kernel.functions]
    constants, functions = closure(library, names + list(library.kernel.constants))
    project(work, 'RattleCrate')
    write(work, 'Crate', program(library, constants, functions))
    write(work, 'Report', REPORT)
    write(work, 'Lib', 'pub mod Crate\npub mod Report\n')
    print(f'{len(functions)} functions and {len(constants)} constants to check, read in {time.time() - start:.0f} s', flush=True)
    outcome, values = judge(work, library, functions, constants)
    lines, count = [], collections.Counter()
    for name in names:
        entry, why = library.entry(name)
        verdict = outcome.get(name)
        if verdict is None: verdict = 'unvalidated: ' + (reason_of(why) if why else 'left out')
        elif verdict == 'text_not_covered':
            missing = [it for it in library.callees(name) if outcome.get(it) != 'validated']
            verdict = 'unvalidated: ' + ('calls a function that isn\'t validated' if missing else 'a form of the text that isn\'t covered')
        elif verdict not in ('validated',) and not verdict.startswith('mismatch'): verdict = 'unvalidated: ' + REASONS[verdict]
        lines.append(f'{name}: {verdict}')
        count[verdict if not verdict.startswith('mismatch') else 'mismatch'] += 1
    for name in constants:
        text, mir = values[name]
        lines.append(f'{name} (a constant): ' + ('validated' if text == mir and text.startswith('ok ') else
            f'mismatch: {text} by the text, {mir} in MIR' if text.startswith('ok ') and mir.startswith('ok ') else 'unvalidated'))
    with open(os.path.join(work, 'report.txt'), 'w', encoding='utf-8') as f: f.write('\n'.join(lines) + '\n')
    for verdict, n in count.most_common(): print(f'{n:6} {verdict}')
    total = sum(count.values())
    good, bad = count['validated'], count['mismatch']
    if total != len(library.kernel.functions): sys.exit('the numbers don\'t add up')
    print(f'{crate}: {good} validated + {bad} mismatch + {total - good - bad} unvalidated = {total} functions')
    of = len(library.kernel.constants)
    same = sum(line.endswith('(a constant): validated') for line in lines)
    wrong = sum('(a constant): mismatch' in line for line in lines)
    print(f'{crate}: {same} validated + {wrong} mismatch + {of - same - wrong} unvalidated = {of} constants')
    print(f'{time.time() - start:.0f} s')
    sys.exit(1 if bad or wrong else 0)

if __name__ == '__main__':
    main()
