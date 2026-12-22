#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""usage: report.py CRATE SOURCE_ROOT WORK KERNEL.txt...

Checks the contract of every function of a crate against its text. KERNEL.txt are what `antt print` shows of the crate's
contracts, SOURCE_ROOT is the folder of its `lib.rt`, and WORK a new folder for the project that this writes and checks.

A function counts as validated only if antt admits the claim about it in WORK/src/Claims.antt: that its text says the
compiler's statement, for all types, results and arguments. The statement is compared with the compiler's terms by
tools/compare_statements.py. Each other function is listed in WORK/outcomes.txt with a reason, or with how the two
differ. The last sum is over all functions of the crate, so that a clause that the compiler lost can't go unseen.
Exit status 0 if every function has an outcome and none is a mismatch, and otherwise 1.
"""
import collections, json, os, re, subprocess, sys
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.setrecursionlimit(100000)
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), '../../bodies/tools'))
import items
from chain import marks, unfolding
from statements import OPERATIONS, Contracts, Unknown, bound, deep_contract, definition, head, spine, statement
from statements_to_antt import HEAD as STATEMENTS_HEAD, source
from texts import HERE, Crate, as_antt, indent

KEYWORDS = ('requires', 'ensures', 'total_if', 'panics_only_if')
SYNTAX = ('Arguments, Contract, Terms, always, and_clause, and_term, and_value, at_bits, at_least, at_most, bool, both, by_clause, '
          'by_mark, called, differ, either, equal, fails, first_of, four, greater, greatest, here, implies, integer, least, '
          'length_of, less, list, minus, nat, never, new_of, next, no_more, no_terms, none_of, now_of, number, old_of, option, '
          'over, pair, parameter, plus, power, rest, second_of, shared, stated, three, times, truth, unique, unit, unsaid, '
          'variable, where_is, word_bits')
# What the statements of a whole crate may name, besides what src/Statements.antt does.
MORE = '''use Rattle.core.specs.Numbers.BitOrder as BitOrder
use Rattle.core.specs.Numbers.Bits as Bits
use Rattle.core.specs.Numbers.Int as Int
use Rattle.core.specs.Numbers.Int.Widths as Widths
use Rattle.core.specs.Numbers.Unsigned as Unsigned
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

def text_for(texts, expanded, name):
    """The function's text as it stands in the file, or as a macro of the crate writes it, or None and why."""
    text, why = texts.text(name)
    if text is not None and '$' not in text:
        return text, None
    it = expanded.items.get(name)
    if it is None or it.kind != 'fn' or it.is_unplain or it.has_cfg or it.owner and not it.head:
        return None, why or 'a macro that is not read'
    text = it.render(it.toks)
    return (None, 'a macro that is not read') if '$' in text else (text, None)

def without_clause(contracts, texts, name):
    """The outcome of a function for which the compiler shows no clause as it was written."""
    if (head(spine(definition(contracts, f'{name}-requires')[1])[0]) or '').endswith(('-requires', '-requires.@abbrev')):
        return "unvalidated: a trait's method, which has the trait's clauses"
    text, why = texts.text(name)
    if text is None:
        return f'unvalidated: {why}, and the compiler has no clause'
    found = clauses_in(text)
    if any(it.endswith('*') or it == 'spec' for it in found):
        return 'unvalidated: a starred clause or a `spec`'
    return f'mismatch: the compiler has no clause, and the text has: {", ".join(found)}' if found else 'without a clause'

def why_not(contracts, name, unknown):
    """A few words for what the statement has that isn't covered."""
    text = str(unknown)
    if 'that is not its clauses, raised' in text:
        own = head(spine(definition(contracts, f'{name}-requires')[1])[0]) or ''
        return "a trait's method, which has the trait's clauses" if own.endswith('-requires') else 'clauses in another form'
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

def compute(work, asked):
    """{name: summary} for the verdicts, as antt computes them."""
    done = antt(work, 'nf', '--step-limit', '4000000000', 'src/Report.antt', 'all')
    text = re.sub(r'\s+', ' ', done.stdout)
    # `("NAME", summary) ∷ ("NAME", summary) ∷ … ∷ []`
    found = dict(re.findall(r'\("([^"]+)", ((?:(?! ∷ (?:\("|\[\])).)*)\)(?= ∷ )', text))
    if set(found) != set(asked):
        sys.exit(f'antt gave {len(found)} of {len(asked)} verdicts:\n' + done.stdout[:3000])
    return found

LIB = '-- Written by tools/report.py.\n'

def main():
    crate, root, work, kernels = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4:]
    project(work, 'RattleReport')
    contracts, texts, expanded = Contracts(kernels), Crate(root), items.Crate(root)
    names = [it for it in contracts.functions() if has_clause(contracts, it)]
    outcome, chosen = {it: without_clause(contracts, texts, it) for it in contracts.functions() if it not in set(names)}, []
    for name in names:
        try:
            it = statement(contracts, name)
            sorts, result, contract = deep_contract(contracts, it)
        except Unknown as unknown:
            outcome[name] = 'unvalidated: ' + why_not(contracts, name, unknown)
            continue
        text, why = text_for(texts, expanded, name)
        if text is None:
            outcome[name] = f'unvalidated: {why}'
        else:
            chosen.append((name, it, sorts, result, contract, text))

    # The compiler's terms for these, which compare_statements.py takes whole.
    kept = {it[0] for it in chosen}
    line = re.compile(r"^\"Rattle-\w+-contracts(?:-'\.piece'[\d_]+)?\.([^\"]*?)-(?:requires|ensures|total_if|panics_only_if)(?:-[\w-]+)?(?:\.@abbrev)?\"")
    with open(os.path.join(work, 'kernel.txt'), 'w', encoding='utf-8') as out:
        for path in kernels:
            for it in open(path, encoding='utf-8'):
                if (m := line.match(it)) and m[1] in kept:
                    out.write(it)
    write(work, 'Statements', STATEMENTS_HEAD + MORE + ''.join(source(it) for _, it, *_ in chosen))
    cases = {name: case(name, it, contract, f'{name}-text', sorts, result, numbers(contract, text))
             for name, it, sorts, result, contract, text in chosen}
    lib_marks = marks(os.path.relpath(os.path.join(root, 'lib.rt'), os.path.join(HERE, '..', '..', '..')))
    texts_of = ''.join(f'\nabbrev pub {name}-text : Text\n{name}-text = {as_antt(text)}\n' for name, *_, text in chosen)
    write(work, 'Report', LIB + IMPORTS + f'\nabbrev pub crate : Marks\ncrate = {lib_marks}\n' + texts_of
          + ''.join(it[0] + it[1] for it in cases.values()) + '\n' + block() + '\n  pub all : List (String × Summary)\n  all = [\n'
          + ''.join(f'    ("{name}", {it[2]}),\n' for name, it in cases.items()) + '  ]\n')
    write(work, 'Lib', LIB + 'pub mod Statements\npub mod Report\npub mod Claims\n')
    write(work, 'Claims', LIB)
    found = compute(work, [it[0] for it in chosen])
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
    print(compared.stdout.strip())
    sys.exit(1 if mismatches else 0)

if __name__ == '__main__':
    main()
