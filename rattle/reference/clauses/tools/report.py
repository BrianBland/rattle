#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""usage: report.py CRATE SOURCE_ROOT WORK KERNEL.txt...

Checks the contract of every function of a crate against its text. KERNEL.txt are what `antt print` shows of the crate's
contracts, SOURCE_ROOT is the folder of its `lib.rt`, and WORK a new folder for the project that this writes and checks.

A function counts as validated only if antt admits the claim about it in WORK/src/Claims.antt: that its text says the
compiler's statement, for all types, results and arguments. The statement is compared with the compiler's terms by
tools/compare_statements.py. Each other function is listed in WORK/outcomes.txt with a reason, or with how the two
differ. The last sum is over all functions that the compiler shows. A clause that the compiler lost is a mismatch, also if
the trait has it. A function that it lost altogether is in WORK/absent.txt, with those that are private to the crate, and
the report has their number.
Exit status 0 if every function has an outcome and none is a mismatch, and otherwise 1.
"""
import collections, json, os, re, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.setrecursionlimit(100000)
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), '../../bodies/tools'))
import items, traits
from chain import marks, unfolding
from statements import OPERATIONS, PIECE, Contracts, Unknown, bound, deep_contract, definition, head, spine, statement
from statements_to_antt import HEAD as STATEMENTS_HEAD, source
from texts import HERE, Crate, as_antt, indent

KEYWORDS = ('requires', 'ensures', 'total_if', 'panics_only_if')
SYNTAX = ('Arguments, Contract, Terms, always, and_clause, and_term, and_value, at_bits, at_least, at_most, bool, both, by_clause, '
          'by_mark, called, differ, either, equal, fails, first_of, four, greater, greatest, here, implies, in_saturating, in_wrapping, integer, least, '
          'length_of, less, list, minus, nat, never, new_of, next, no_more, no_terms, none_of, now_of, number, old_of, option, '
          'over, pair, parameter, plus, power, rest, saturating, second_of, shared, stated, three, times, truth, unique, unit, unsaid, '
          'variable, where_is, word_bits, wrapping')
# What the statements of a whole crate may name, besides what src/Statements.antt does.
MORE = '''use Rattle.core.specs.Numbers.BitOrder as BitOrder
use Rattle.core.specs.Numbers.Bits as Bits
use Rattle.core.specs.Numbers.Int as Int
use Rattle.core.specs.Numbers.Int.Operators as Operators
use Rattle.core.specs.Numbers.Int.Widths as Widths
use Rattle.core.specs.Numbers.Unsigned as Unsigned
use Rattle.core.specs.Numbers.Wrappers as Wrappers
from RattleClauses.Sorts use Saturating, Wrapping
from RattleGenerated.Logic use cons, nil
from RattleGenerated.Logic.Types.Values use TupleOf
from RattleIntegers.Integer use ltb_ℤ, magnitude, neg_ℤ, negsuc, pos, ℤ, ◌*ℤ◌, ◌+ℤ◌, ◌-ℤ◌, ◌<ℤ◌, ◌≤ℤ◌
from native.Bool use eqb, leb, ltb
from std.Option use Option, none, some
'''
IMPORTS = f'''use RattleReport.Statements as Compiler
from Prim.Native.Nat use ℕ
from Prim.Native.String use String
from RattleClauses.Check use Verdict, check_clauses, validated-says
from RattleClauses.Functions use Marks
from RattleClauses.Meaning use statement
from RattleClauses.Operations use w128, w16, w32, w64, w8, word
from RattleClauses.Says use Says
from RattleClauses.Sorts use Saturating, Wrapping
from RattleClauses.Summary use Summary, given, summarize
from RattleClauses.Syntax use {SYNTAX}
from RattleClauses.Words use Text
from RattleGenerated.Logic use cons, nil
from RattleGenerated.Logic.Types.Values use TupleOf
from RattleGenerated.Prelude use Bool, List, ⊤, ◌≡◌
from RattleIntegers.Integer use ℤ
from RattleOwnership.References use MutValue, RefValue
from std.Bool use false, true
from std.List use [], ◌∷◌
from std.Option use Option
from std.Path use refl
'''

def project(work, name):
    os.makedirs(os.path.join(work, 'src'))
    own = json.load(open(os.path.join(HERE, '../antt-project.json'), encoding='utf-8'))
    folder = os.path.realpath(os.path.join(HERE, '..'))
    mounts = {key: os.path.normpath(os.path.join(folder, path)) for key, path in own['mounts'].items()}
    own.update(name=name, mounts={'RattleClauses': folder, **mounts})
    with open(os.path.join(work, 'antt-project.json'), 'w', encoding='utf-8') as f:
        json.dump(own, f, indent=2)

def write(work, module, text):
    with open(os.path.join(work, 'src', f'{module}.antt'), 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)

def antt(work, *arguments):
    # Every verdict of a report is made with a cache folder of its own, which starts empty.
    env = dict(os.environ, ANTT_NO_PROJECT_YAML='1', ANTT_CACHE_DIR=os.path.join(os.path.abspath(work), 'cache'))
    return subprocess.run([os.environ.get('ANTT', 'antt'), *arguments], cwd=work, env=env, text=True,
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

def block():
    names = unfolding() + ['native.Decide.dec_le', 'native.Decide.dec_lt', 'native.Decide.ℕ_discrete']
    return 'mod _ where\n  unfolding\n' + ''.join(f'    {it}\n' for it in names)

def numbers(contract, text):
    """What to try for a counterexample, of both sides. A power of a large number is never computed."""
    clauses = ' '.join(re.findall(r'^ *(?:requires|ensures|total_if|panics_only_if)\b(.*)$', text, re.M))
    # A bit function of `specs` counts up to its argument, which may be a negative number's 2 ^ 128 - 1 in a wrong clause.
    # So may a power that stands in a wrong place, such as that of a width. Without a value to try, a clause that differs is
    # undecided and not a mismatch.
    counting = '|'.join(str(row.number) for it, row in OPERATIONS.items() if it.startswith(('Bits.', 'BitOrder.')))
    if re.search(rf'called (?:{counting}) |and_term \(power ', contract) or re.search(r'\bspecs(?:\.bit|::Numbers::Bit)', clauses):
        return '[]'
    found = {int(it) for it in re.findall(r'number (\d+)', contract)}
    found |= {int(it, 0) for it in re.findall(r'(?<![\w.])(0x[0-9a-f]+|[1-9]\d*)\b', clauses)}
    # Nor is a function of `specs`, which may count up to a large number.
    if re.search(r'power \([^()]*\) \((?!number)|called ', contract) or re.search(r'\^ [a-z(]|\bspecs\b', clauses):
        found = {it for it in found if it <= 64}
    near = sorted({n + k for n in found for k in (-1, 0, 1) if n + k >= 0} - {0, 1, 2, 3})
    return '[ ' + ', '.join(map(str, [0, 1, 2, 3] + near[:10])) + ' ]'

def has_clause(contracts, name):
    return any(f'{name}-{it}-as-written' in contracts.bodies for it in KEYWORDS)

def clauses_in(text):
    """The keywords of the clauses that a function's text has in its header, with the star of a starred one."""
    lines = text.split('\n')
    at = next(k for k, line in enumerate(lines) if re.match(r'\s*(?:pub(?:\([^)]*\))? )?(?:const )?(?:unsafe )?fn ', line))
    end = next((k for k in range(at, len(lines)) if lines[k] == ' ' * indent(lines[at]) + '{'), at)
    header = '\n'.join(re.sub(r'//.*', '', line) for line in lines[at:end + 1])
    return re.findall(r'(?<![\w-])(requires\*?|ensures\*?|total_if|panics_only_if|spec)(?=[^\w-][^{};]*\{)', header)

def text_for(texts, expanded, name, method=None):
    """The function's text as it stands in the file, or as a macro of the crate writes it, or None and why."""
    if word := expanded.renames(name, bool(method)) or method and expanded.renames(method, True):
        return None, f'a module that gives `{word}` another meaning'
    if method:
        if why := expanded.doubt(name, method):
            return None, why
        text, why = expanded.text_of_method(name, method)
        return (None, 'a macro that is not read') if text and '$' in text else (text, why)
    text, why = texts.text(name)
    if text is not None and '$' not in text:
        return text, None
    it = expanded.items.get(name)
    if it is None or it.kind != 'fn' or it.is_unplain or it.has_cfg or it.owner and not it.head:
        return None, why or 'a macro that is not read'
    text = it.render(it.toks)
    return (None, 'a macro that is not read') if '$' in text else (text, None)

def without_clause(contracts, texts, expanded, methods, name):
    """The outcome of a function for which the compiler shows no clause as it was written."""
    text, why = text_for(texts, expanded, name, methods.get(name))
    found = [] if text is None else clauses_in(text)
    if text is not None and name not in methods:
        theirs, why = expanded.clauses_of_trait(name)
        found += theirs or []
    if why:
        return f'unvalidated: {why}, and the compiler has no clause'
    if any(it.endswith('*') or it == 'spec' for it in found):
        return 'unvalidated: a starred clause or a `spec`'
    return f'mismatch: the compiler has no clause, and the text has: {", ".join(found)}' if found else 'without a clause'

def why_not(contracts, name, unknown):
    """A few words for what the statement has that isn't covered."""
    text = str(unknown)
    if 'that is not its clauses, raised' in text:
        return 'clauses in another form'
    for part, reason in (('Integer.ℤ', 'a signed integer'), ('Float', 'a floating number'), ('-Members', "a bound's methods"),
                         ('crate-declarations', 'a type of the crate'), ('-specs.', 'a predicate of the crate'),
                         ('term let', 'a `let`'), ('Value.Pointer', 'a pointer'), ('TupleOf', 'a tuple')):
        if part in text:
            return reason
    return text if text.startswith(('a ', 'other ', 'variable ')) else re.sub(r'^(term|type) \S*?([^.]+)$', r'another \1: \2', text)

def values(it):
    """`statement`'s arguments for the `Statement` it."""
    types = [name for name, text in it.binders if text == 'Type 0']
    rest = 'usize_bits'
    for name, text in reversed(it.binders):
        if text != 'Type 0' and name != 'usize_bits':
            rest = f'({name}, {rest})'
    return ('given [ ' + ', '.join(types) + ' ]' if types else 'given []'), rest

def case(own, it, contract, text_of, sorts, result, tried):
    """The declarations for one function: the compiler's contract, that it is the compiler's, and the verdict."""
    taken = set(re.findall(r'[\w-]+', IMPORTS))  # A parameter's name may be one of these, and any other will do.
    it = it._replace(binders=[(f'{name}-given' if name in taken else name, ty) for name, ty in it.binders])
    names = ' '.join(name for name, _ in it.binders + [('result', it.result)])  # of the compiler's statement
    every = ([] if it.binders[:1] == [('usize_bits', 'ℕ')] else [('usize_bits', 'ℕ')]) + it.binders + [('result', it.result)]
    binders = ' '.join(f'({name} : {ty})' for name, ty in every)
    own_names = ' '.join(name for name, _ in every)
    types, v = values(it)
    return f'''
abbrev pub {own}-theirs : Contract {sorts} ({result})
{own}-theirs = {contract}
''', f'''
pub {own}-moved : {binders} →
    statement {{T = {types}}} {own}-theirs result {v} ≡ Compiler.{it.name} {names}
{own}-moved {own_names} = refl
''', f'summarize (check_clauses crate {text_of} {own}-theirs {tried})', f'''
  pub {own} : {binders} →
      Says crate {text_of} ({types}) {sorts} ({result}) result {v} (Compiler.{it.name} {names})
  {own} {own_names} =
      validated-says (check_clauses crate {text_of} {own}-theirs {tried}) refl
        ({types}) result {v} (Compiler.{it.name} {names}) ({own}-moved {own_names})
'''

def shown(text):
    """A counterexample in words: `differs "ensures" (at_values …)`."""
    text = re.sub(r'\b[\w.]+\.(?=\w)', '', text)
    if m := re.match(r'differs "(\w+)" (.*)$', text):
        found = re.findall(r'(number|negative) (\d+)|(true|false)', m[2])
        if 'at_values' in m[2]:
            return f'{m[1]}: ' + ', '.join(b and '-' * (a == 'negative') + b or c for a, b, c in found)
        return f'{m[1]}: {m[2].replace("_", " ")}'
    return text

def lists(entries, parts=1):
    """Definitions `all-0`, `all-1`, … that have the entries between them."""
    return block() + ''.join(f'\n  pub all-{k} : List (String × Summary)\n  all-{k} = ' + (''.join(['[\n', *entries[k::parts], '  ]']) if entries[k::parts] else '[]') + '\n'
                             for k in range(parts))

def compute(work, asked, parts=1):
    """{name: summary} for the verdicts in `lists`, as antt computes them, some at a time."""
    if parts > 1:
        antt(work, 'check', '-j', '8', 'src/Report.antt')  # Fills the cache for the rest.
    found = {}
    def part(k):
        return antt(work, 'nf', '--step-limit', '4000000000', 'src/Report.antt', f'all-{k}').stdout
    with ThreadPoolExecutor(parts) as pool:
        for shown in pool.map(part, range(parts)):
            # `("NAME", summary) ∷ ("NAME", summary) ∷ … ∷ []`
            found.update(re.findall(r'\("([^"]+)", ((?:(?! ∷ (?:\("|\[\])).)*)\)(?= ∷ )', re.sub(r'\s+', ' ', shown)))
    if set(found) != set(asked):
        sys.exit(f'antt gave {len(found)} of {len(asked)} verdicts:\n' + shown[:3000])
    return found

LIB = '-- Written by tools/report.py.\n'

def verdicts(root, work, cases, chosen):
    """What antt computes for each function, the claims that it admits, and the comparison with the compiler's terms."""
    parts = min(8, len(chosen))
    lib_marks = marks(os.path.relpath(os.path.join(root, 'lib.rt'), os.path.join(HERE, '..', '..', '..')))
    texts_of = ''.join(f'\nabbrev pub {name}-text : Text\n{name}-text = {as_antt(text)}\n' for name, *_, text in chosen)
    write(work, 'Report', LIB + IMPORTS + f'\nabbrev pub crate : Marks\ncrate = {lib_marks}\n' + texts_of
          + ''.join(it[0] + it[1] for it in cases.values()) + '\n'
          + lists([f'    ("{name}", {it[2]}),\n' for name, it in cases.items()], parts))
    write(work, 'Lib', LIB + 'pub mod Statements\npub mod Report\npub mod Claims\n')
    write(work, 'Claims', LIB)
    found = compute(work, [it[0] for it in chosen], parts)
    agreeing = [it for it in cases if found[it].endswith('agrees')]
    write(work, 'Claims', LIB + IMPORTS + 'from RattleReport.Report use crate, ' + ', '.join(f'{it}-{part}' for it in agreeing for part in ('text', 'theirs', 'moved'))
          + '\n\n' + block() + ''.join(cases[it][3] for it in agreeing))

    # The claims, all of it checked again without a cache.
    done = antt(work, 'check', '--no-cache', '-j', '8', 'src')
    if done.returncode:
        sys.exit('antt refused the claims:\n' + done.stdout[-4000:])
    admitted = re.search(r'^src/Claims\.antt: (\d+) declaration\(s\) admitted, 0 rejected, 0 with holes', done.stdout, re.M)
    if not admitted or int(admitted[1]) != len(agreeing):
        sys.exit(f'{admitted and admitted[1]} claims admitted, not {len(agreeing)}')
    antt(work, 'check', 'src/Statements.antt')
    printed = antt(work, 'print', os.path.join(os.path.abspath(work), 'cache', 'RattleReport.Statements.oantt'))
    with open(os.path.join(work, 'printed.txt'), 'w', encoding='utf-8') as f:
        f.write(printed.stdout)
    compared = subprocess.run([sys.executable, '-B', os.path.join(HERE, 'compare_statements.py'), os.path.join(work, 'printed.txt'),
                               'RattleReport.Statements', os.path.join(work, 'kernel.txt')], text=True, stdout=subprocess.PIPE)
    if compared.returncode or f"{len(chosen)} of {len(chosen)} statements are the compiler's" not in compared.stdout:
        sys.exit(compared.stdout)
    return found, agreeing, compared.stdout.strip()

def main():
    crate, root, work, kernels = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4:]
    project(work, 'RattleReport')
    contracts, texts, expanded = Contracts(kernels), Crate(root), traits.Crate(root)
    every, outcome, chosen, methods = contracts.functions(), {}, [], {}
    for name in every:
        try:
            if contracts.adopt(name):
                methods[name] = contracts.of_traits[name]
        except Unknown as unknown:
            outcome[name] = "unvalidated: a trait's clause: " + re.sub(r'^.*?: |\S+-(?=(?:requires|ensures))|\.@abbrev', '', str(unknown)[:300])
    names = [it for it in every if it not in outcome and has_clause(contracts, it)]
    for name in every:
        if name not in outcome and not has_clause(contracts, name):
            outcome[name] = without_clause(contracts, texts, expanded, methods, name)
    for name in names:
        if name not in methods and (theirs := expanded.clauses_of_trait(name)[0]):
            outcome[name] = f'mismatch: the compiler has no clause of the trait, and the text has: {", ".join(theirs)}'
            continue
        try:
            it = statement(contracts, name)
            sorts, result, contract = deep_contract(contracts, it)
        except Unknown as unknown:
            outcome[name] = 'unvalidated: ' + why_not(contracts, name, unknown)
            continue
        text, why = text_for(texts, expanded, name, methods.get(name))
        if text is None:
            outcome[name] = f'unvalidated: {why}'
        else:
            chosen.append((name, it, sorts, result, contract, text))

    # The compiler's terms for these, which compare_statements.py takes whole. What a trait says of its own body for a
    # method, `NAME-ensures-by-default`, is no part of an `impl`.
    kept = {it[0] for it in chosen}
    cited = {methods[it] for it in kept if it in methods}  # Of these only the `requires` and `ensures`, and of an `impl` its members.
    own = {f"{it.rpartition('-')[0]}-members" for it in kept if it in methods}
    line = re.compile(r"^\"Rattle-\w+-contracts(?:-'\.piece'[\d_]+)?\.([^\"]*?)-(?:requires|ensures|total_if|panics_only_if)(?:-[\w-]+)?(?:\.@abbrev)?\"")
    with open(os.path.join(work, 'kernel.txt'), 'w', encoding='utf-8') as out:
        for path in kernels:
            for it in open(path, encoding='utf-8'):
                m, short = line.match(it), PIECE.match(it[1:].split('"')[0])
                if m and (m[1] in kept or m[1] in cited and it[m.end(1):].startswith(('-requires', '-ensures')) and '-by-default' not in it[:m.end()]) or short and short[2] in own:
                    out.write(it)
    write(work, 'Statements', STATEMENTS_HEAD + MORE + ''.join(source(it) for _, it, *_ in chosen))
    cases = {name: case(name, it, contract, f'{name}-text', sorts, result, numbers(contract, text))
             for name, it, sorts, result, contract, text in chosen}
    found, agreeing, compared = verdicts(root, work, cases, chosen) if chosen else ({}, [], "0 of 0 statements are the compiler's")

    for name in cases:
        text = found[name]
        if name in agreeing:
            outcome[name] = 'validated'
        elif 'is_left_out' in text:
            outcome[name] = 'unvalidated: the text: ' + shown(text).split()[-1].replace('_', ' ')
        else:
            outcome[name] = 'mismatch: ' + shown(text)
    with open(os.path.join(work, 'outcomes.txt'), 'w', encoding='utf-8') as f:
        f.writelines(f'{name}: {it}\n' for name, it in outcome.items())
    absent = expanded.with_clause(set(outcome), clauses_in)
    with open(os.path.join(work, 'absent.txt'), 'w', encoding='utf-8') as f:
        f.writelines(f'{name}: {"public" if is_public else "private to the crate, or an `impl`"}\n' for name, is_public in absent)
    if set(outcome) != set(contracts.functions()):
        sys.exit('not every function has an outcome')
    count = collections.Counter(outcome.values())
    mismatches = [name for name, it in outcome.items() if it.startswith('mismatch')]
    print(f'{crate}: {len(outcome)} functions, {len(names)} for which the compiler shows a clause')
    print(f'{count["validated"]:6}  validated')
    print(f'{len(mismatches):6}  mismatch')
    print(f'{sum(n for it, n in count.items() if it.startswith("unvalidated")):6}  unvalidated')
    for it, n in count.most_common():
        if it.startswith('unvalidated'):
            print(f'{n:12}  {it.split(": ", 1)[1]}')
    for name in mismatches:
        print(f'MISMATCH {name}: {outcome[name]}')
    unvalidated = sum(n for it, n in count.items() if it.startswith('unvalidated'))
    print(f'{count["without a clause"]:6}  without a clause, in the text and for the compiler')
    if count['validated'] + len(mismatches) + unvalidated + count['without a clause'] != len(outcome):
        sys.exit('the outcomes do not add up')
    print(f'{count["validated"]} + {len(mismatches)} + {unvalidated} + {count["without a clause"]} = {len(outcome)}')
    print(f'{len(absent)} more functions have a clause in the text and are not among those of the compiler, {sum(it for _, it in absent)} of them public')
    print(compared)
    sys.exit(1 if mismatches else 0)

if __name__ == '__main__':
    main()
