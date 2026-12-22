#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""usage: controls.py WORK

Plants bugs in the compiler's MIR of crates/chain and crates/widths, and has AnTT refuse the claim about each. For a bug
`B` there are two declarations. `B-differs` has to be admitted: it says at which arguments the text and the wrong MIR
give different results. `B` claims that the checker passes the function's crate with the bug, by `refl`, and has to be
refused with `TypeMismatch` in `B`. For each wrong text there is the same with the MIR as it is. A bug for which no
arguments were found, such as two calls in the other order, has only `B`. A text that
isn't covered also has `B-parses`, so that it isn't refused as a syntax error.
"""
import os, re, sys
from concurrent.futures import ThreadPoolExecutor
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from crate import unfolding, antt, as_text, bodies, callers_first, crate_module, functions_of, project, write
from mutants import all_mutants, verdict_of

# The name of a control, the function, the kind of tools/mutants.py, and what its MIR has to contain.
CALLS = [
    ('swapped-arguments', 'under', 'swapped arguments', ''),
    ('swapped-arguments-of-one-of-two-calls', 'apart', 'swapped arguments', ''),
    ('wrong-callee', 'max3', 'another callee', ''),
    ('wrong-callee-on-one-arm', 'max_unless', 'another callee', ''),
    ('dropped-call', 'max3', 'a dropped call', ''),
    ('dropped-call-on-one-arm', 'max_unless', 'a dropped call', ''),
    ('dropped-call-of-the-test', 'test_by_call', 'a dropped call', ''),
    ('stale-result', 'apart', 'another argument', r'\(\(Mir\.copy 3\) ∷ \(\(Mir\.copy 3\) ∷'),
    ('result-in-another-local', 'small_sum', 'a result in another local', ''),
    ('another-argument', 'middle', 'another argument', ''),
    ('another-constant-argument', 'at_least_ten', 'another constant', ''),
    ('wrong-body-of-a-callee', 'half', 'another operator', ''),
    ('returns-another-local', 'let_if_call', 'another result', ''),
    ('dropped-call-with-no-use', 'unused_call', 'a dropped call', ''),
    ('operator-at-another-type', 'half', 'an operator at another type', ''),
    ('comparison-at-another-type', 'max2', 'an operator at another type', ''),
]
WIDTHS = [(f'wraps-{ty}', f'sum_{ty}', 'an overflow that wraps', '')
          for ty in ('u8', 'u16', 'u32', 'u64', 'u128', 'i8', 'i16', 'i32', 'i64', 'i128', 'usize', 'isize')]
WIDTHS += [(f'wraps-in-{name}_{ty}', f'{name}_{ty}', 'an overflow that wraps', '')
           for name in ('difference', 'product', 'quotient', 'remainder') for ty in ('i8', 'i64')]
# The two sides give the same, but this checker compares the order of calls, and so has to refuse them.
SAME = [('two-calls-in-the-other-order', 'two_calls', 'two calls in the other order', '')]
# A wrong text: the name, the function, what to replace in the file, and by what. The MIR is the compiler's.
TEXTS = [
    ('text-swapped-arguments', 'under', 'over(b, a)\n}\n\npub fn apart', 'over(a, b)\n}\n\npub fn apart'),
    ('text-other-callee', 'middle', 'max2(low, min2(high, c))', 'max2(low, max2(high, c))'),
    ('text-callee-with-another-body', 'half', 'a / 2', 'a / 3'),
    ('text-call-left-out', 'test_by_call', 'else { half(a) }', 'else { a }'),
    ('text-stale-variable', 'small_sum', 'left + right', 'left + left'),
    ('text-unused-call-left-out', 'unused_call', 'let _unused = quotient(a, b);', ''),
]
# A text that isn't covered, for which there is no claim that it differs.
UNCOVERED = [
    ('text-hides-a-function', 'max2(max2(a, b), c)', 'let max2 = a; max2(max2(a, b), c)'),
    ('text-attribute', 'pub fn half', '#[unproved]\npub fn half'),
    ('text-calls-itself', 'a / 2', 'half(a)'),
    ('text-calls-an-unknown-function', 'a / 2', 'other(a)'),
    ('text-one-argument-too-many', 'over(b, a)\n}\n\npub fn apart', 'over(b, a, a)\n}\n\npub fn apart'),
    ('text-another-parameter-type', 'pub fn half(a: u32)', 'pub fn half(a: u64)'),
    ('text-type-with-a-name-of-its-own', 'pub fn half', 'type u32 = u64;\n\npub fn half'),
    ('text-import-with-the-name-of-a-type', 'pub fn half', 'mod wide { pub type word = u64; }\nuse wide::word as u32;\n\npub fn half'),
    ('text-macro', 'pub fn half', 'macro_rules! m { () => {} }\n\npub fn half'),
    ('text-other-attribute-of-the-crate', '#![targets(', '#![no_core]\n#![targets('),
    ('text-async-function', 'pub fn half', 'pub async fn half'),
    ('text-two-functions-of-one-name', 'pub fn half', 'pub fn half(a: u32) -> u32 { a }\n\npub fn half'),
    ('text-literal-that-does-not-fit', 'max2(a, 10)', 'max2(a, 4294967306)'),
]

HEAD = '''use RattleLanguage.Syntax as Mir
from Rattle.base.specs.Text use Text
from Rattle.syntax.specs.Grammar use file
from RattleCalls.Program use Functions, check_text, run_mir, run_text, unlisted_in
from RattleCalls.Report use Verdict
from RattleIntegers.Integer use negsuc, pos
from RattleLanguage.Syntax use i128, i16, i32, i64, i8, u128, u16, u32, u64, u8
from RattleLanguage.Target use bits64
from RattleLanguage.Value use bool, int
from RattleCrate.Crate use functions, names, text
from RattleCrate.Mutants use with
from RattleValidate.Result use faulted, ok
from std.Bool use Bool, false, true
from std.List use [], ◌∷◌
from std.Option use none, some
from std.Path use refl, ◌≡◌

'''

# A text with a function that the compiler's list lacks: `B` claims that the list has them all.
LACKS = [('text-function-that-the-list-lacks', 'pub fn half', 'pub fn quarter(a: u32) -> u32 { a / 4 }\n\npub fn half')]

def split(verdict):
    """The arguments and the two results of `mismatch (ARGS) (ok V) faulted`."""
    parts, depth, word = [], 0, ''
    for c in verdict[len('mismatch '):].replace('std.', '') + ' ':
        depth += (c == '(') - (c == ')')
        if c == ' ' and not depth:
            parts.append(word)
            word = ''
        else:
            word += c
    return [it for it in parts if it]

def of_crate(work, crate, wanted, same, texts, uncovered, lacks):
    here = os.path.dirname(os.path.abspath(__file__))
    source = open(os.path.join(here, f'../crates/{crate}/src/lib.rt'), encoding='utf-8').read()
    functions = functions_of(crate, bodies(os.path.join(here, f'../data/{crate}.kernel.txt')))
    number = {name: n for name, n, _ in functions}
    made = all_mutants(functions)
    own = '\n'
    asked = []  # (control, its text's name, its list of functions, the function or None, the verdict)
    for control, name, kind, part in wanted + same:
        them = [mir for k, n, mir in made if (k, n) == (kind, name) and re.search(part, mir)]
        if not them:
            sys.exit(f'{control}: no bug of this kind')
        for j, mir in enumerate(them):
            own += f'abbrev pub {control}-{j} : Mir.Function\n{control}-{j} = {mir}\n\n'
        asked += [(control, j, 'text', f'(with {number[name]} {control}-{j} functions)', name) for j in range(len(them))]
    for control, name, old, new in texts + [(a, None, b, c) for a, b, c in uncovered + lacks]:
        if source.count(old) != 1:
            sys.exit(f'{control}: the text has {old!r} {source.count(old)} times')
        own += f'abbrev pub {control}-text : Text\n{control}-text = {as_text(source.replace(old, new).encode())}\n\n'
        asked.append((control, 0, f'{control}-text', 'functions', name))
    folder = os.path.join(work, crate)
    project(folder, 'RattleCrate')
    write(folder, 'Crate', crate_module(source.encode(), functions))
    found = verdict_of(folder, own, [(f'{control}-{j}', text, fns, name, number[name]) for control, j, text, fns, name in asked if name])
    alike = {it[0] for it in same}
    lines, controls = [], []
    for control in dict.fromkeys(it[0] for it in asked):
        mine = [it for it in asked if it[0] == control]
        # The first one of the kind for which there are arguments at which the two differ.
        chosen = mine[0] if mine[0][4] is None or control in alike else next((it for it in mine if found[f'{control}-{it[1]}'].startswith('mismatch')), None)
        if chosen is None:
            sys.exit(f'{control}: no bug of this kind makes a difference')
        _, j, text, fns, name = chosen
        if control in alike and not found[f'{control}-{j}'].startswith('unvalidated'):
            sys.exit(f'{control}: {found[f"{control}-{j}"]}')
        differs = name and control not in alike
        if differs:
            args, a, b = split(found[f'{control}-{j}'])
            lines.append(f"\n  pub {control}-differs :\n      (run_text bits64 {text} {len(functions)} {as_text(name.encode())} {args} ≡ {a}) ×\n"
                         f"      (run_mir bits64 {fns} {len(functions)} {number[name]} {args} ≡ {b})\n  {control}-differs = (refl, refl)\n")
        if not name:
            lines.append(f'\n  pub {control}-parses : elim (file {text}) as (λ _. Bool) [ none ↦ false | some _ ↦ true ] ≡ true\n  {control}-parses = refl\n')
        if control in {it[0] for it in lacks}:
            lines.append(f'\n  pub {control} : unlisted_in {text} names ≡ some []\n  {control} = refl\n')
            controls.append((control, False))
            continue
        lines.append(f'\n  pub {control} : check_text bits64 {text} {fns} names ≡ true\n  {control} = refl\n')
        controls.append((control, bool(differs)))
    used = sorted(set(re.findall(r'\S+-(?:text|\d+)\b', ' '.join(f'{it[2]} {it[3]}' for it in asked))))
    write(folder, 'Controls', HEAD + 'from RattleCrate.Mutants use ' + ', '.join(re.sub(r'^\(', '', it) for it in used) + '\n\nmod _ where\n  unfolding\n'
          + ''.join(f'    {it}\n' for it in unfolding()) + ''.join(lines)
          + f'\n  pub the-unchanged-crate : check_text bits64 text functions names ≡ true\n  the-unchanged-crate = refl\n'
          + '\n  pub the-unchanged-list : unlisted_in text names ≡ some []\n  the-unchanged-list = refl\n')
    write(folder, 'Lib', 'pub mod Crate\npub mod Mutants\npub mod Controls\n')
    out = antt(folder, 'check', '--no-cache', 'src/Controls.antt').stdout
    refused = set(re.findall(r'TypeMismatch: (?:in `([^`]+)`)', out)) | set(re.findall(r'TypeMismatch: [^\n]*\(in `([^`]+)`\)', out))
    wrong = [f'{control}: not refused with TypeMismatch' for control, _ in controls if control not in refused]
    wrong += [f'{it}: refused, and has to be admitted' for it in refused - {control for control, _ in controls}]
    count = re.search(r'src/Controls\.antt: (\d+) declaration\(s\) admitted, (\d+) rejected, 0 with holes', out)
    differs = sum(name for _, name in controls)
    good = differs + len(uncovered + lacks) + 2  # Two are about the crate as it is.
    if not count or (int(count[1]), int(count[2])) != (good, len(controls)):
        wrong.append(f'{count and count[0]}, and not {good} admitted and {len(controls)} rejected\n{out[:3000]}')
    return controls, differs, wrong

def main():
    work = sys.argv[1]
    with ThreadPoolExecutor(2) as pool:
        a = pool.submit(of_crate, work, 'chain', CALLS, SAME, TEXTS, UNCOVERED, LACKS)
        b = pool.submit(of_crate, work, 'widths', WIDTHS, [], [], [], [])
        results = [a.result(), b.result()]
    wrong = [it for _, _, them in results for it in them]
    planned = len(CALLS + SAME + WIDTHS + TEXTS + UNCOVERED + LACKS)
    total = sum(len(controls) for controls, _, _ in results)
    if total != planned:
        wrong.append(f'{total} controls, and not {planned}')
    if wrong:
        print('\n'.join(wrong))
        sys.exit(1)
    print('\n'.join(control for controls, _, _ in results for control, _ in controls))
    print(f'{total} of {total} planted bugs refused, {sum(it[1] for it in results)} of them with arguments at which the two sides differ')

if __name__ == '__main__':
    main()
