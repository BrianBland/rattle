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
from chain import unfolding
from items import Crate

REPORT = '''from RattleBodies.Program use keep
from RattleBodies.Report use Verdict, constant_values, refused
from RattleCrate.Crate use constant-mir, constants, functions, ids, members, mir
from RattleIntegers.Integer use negative, pos
from RattleLanguage.Syntax use FunctionId
from RattleLanguage.Target use bits64
from RattleLanguage.Value use Value
from RattleValidate.Result use Result
from std.Bool use true
from std.List use List, [], ◌∷◌

abbrev pub kept : List FunctionId
kept = keep bits64 members constants functions true mir ids

abbrev pub others : List (FunctionId × Verdict)
others = refused bits64 members constants functions mir [ pos 0, pos 1, pos 2, pos 7, pos 100, negative 1 ] kept ids

abbrev pub values : List (FunctionId × Result Value × Result Value)
values = constant_values bits64 members constants functions constant-mir [] constants
'''

def closure(library, names):
    """The names and all that they use, users first: (constants, functions). Those without an entry are left out."""
    order, seen = [], set()
    def visit(name):
        if name in seen: return
        seen.add(name)
        entry, _ = library.entry(name)
        if entry is None or not library.term(name): return
        # A method that only the text calls, for some type, says nothing of the order. It is visited for itself.
        called = set(library.callees(name))
        for other in library.callees(name) + entry[2] + [m[2] for m in entry[3] if m[2] in called or library.source.items[m[2]].kind == 'const']: visit(other)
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
    ('Rvalue float', 'a float'), ('Ty float', 'a float'), ('Ty vector', 'a vector'),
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

REASONS = {'same_so_far': 'another tree, and no difference found (to look at by hand)', 'not_an_item': 'a form of item that isn\'t covered',
    'types_not_covered': 'types that aren\'t covered', 'mir_not_covered': 'a form of MIR that isn\'t covered'}

def normal_form(work, module, name):
    done = antt(work, 'nf', f'src/{module}.antt', name, cache=os.environ.get('BODIES_DEV_CACHE') or os.path.join(os.path.abspath(work), 'draft'))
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
        both[name_of[int(number)]] = (bare(text), bare(mir))
    return outcome, both

TYPES = {'bool': ('Bool', 'bool {}'), 'usize': ('ℤ', 'int u64 {}'), 'isize': ('ℤ', 'int i64 {}'),
         **{f'{s}{w}': ('ℤ', f'int {s}{w} {{}}') for s in 'ui' for w in (8, 16, 32, 64, 128)}}

PASSES = """from RattleBodies.Denotes use Denoted, LoopsDenoted, Within, all_plain, constant_denoted, crate_denoted, crate_loops_denoted, result_type
from RattleBodies.Ends use Ends
from RattleBodies.Program use check_program, constant_by_mir, function_of
from RattleCrate.Crate use constant-mir, constants, functions, members, mir
from RattleDenotation.Operations use call
from RattleDenotation.Program use Program, enter
from RattleLanguage.Syntax use Function, FunctionId
from RattleLanguage.Value use Value
from RattleValidate.Result use ok
from std.Option use some
from RattleLanguage.Target use bits64
from std.Bool use false, true
from std.List use List, [], ◌∷◌
from std.Path use refl, ◌≡◌

"""

CLAIMS = """from Prim.Native.Nat use ℕ, ◌≤◌
from RattleBodies.Program use constant_by_mir, constant_by_text, function_agrees, looping_agrees, run_mir, run_source
from RattleBodies.Steps use Fuel
from RattleCalls.Types use c_bool, c_int, c_isize, c_usize
from RattleCrate.Crate use constant-mir, constants, functions, members, mir
from RattleCrate.Passes use checked, passes, straight, straight-passes
from RattleIntegers.Integer use negsuc, pos, ℤ
from RattleLanguage.Syntax use i128, i16, i32, i64, i8, u128, u16, u32, u64, u8
from RattleLanguage.Target use bits64
from RattleLanguage.Value use bool, int
from RattleValidate.Check use Agree
from RattleValidate.Result use Defined, ok
from std.Bool use Bool, false, true
from std.List use List, [], ◌∷◌
from std.Path use refl, ◌≡◌

"""
SIZE = 60  # claims in a module

def unfolded():
    return 'mod _ where\n  unfolding\n' + ''.join(f'    {it}\n' for it in unfolding())

def types_of(term):
    """The names of a function's types in Rust, of the parameters and of the result."""
    fields = dict((it[0], it[1]) for it in tree(term)[1:])
    return [conv(it).strip('()').split('Mir.')[-1] for it in elements(fields['parameters']) + [fields['result']]]

def claim(name, number, term, count, loops):
    """At all arguments of the parameters' types the text and MIR give the same value, or both fault. If there may be loops
    then for any number of rounds that they may take they give the same, and what isn't covered isn't met."""
    *parameters, result = types_of(term)
    binders = ''.join(f' (x{k} : {TYPES[ty][0]})' for k, ty in enumerate(parameters))
    values = '[ ' + ', '.join(TYPES[ty][1].format(f'x{k}') for k, ty in enumerate(parameters)) + ' ]' if parameters else '[]'
    types = '[ ' + ', '.join(CORE_TYPES[ty] for ty in parameters) + ' ]' if parameters else '[]'
    source = f'run_source bits64 members constants functions fuel depth {number} {values}'
    mir = f'run_mir bits64 members constants functions mir fuel depth {number} {values}'
    said = f'({source} ≡ {mir})\n        × (fuel.faults ≡ true → Defined ({source}))' if loops else f'Agree ({source})\n        ({mir})'
    by = 'looping_agrees bits64 members constants functions fuel mir checked passes' if loops else \
        'function_agrees bits64 members constants functions fuel mir straight straight-passes'
    return f"""
  pub {name}-agrees : (fuel : Fuel) (depth : ℕ) → {count} ≤ depth →{binders + ' →' if binders else ''}
      {said}
  {name}-agrees fuel depth deep{''.join(f' x{k}' for k in range(len(parameters)))} =
      {by} {number} ({types}, {CORE_TYPES[result]})
        refl refl depth deep {values} grind
"""

def constant_claim(name, number, value):
    """The constant's text comes to this value, and so does what MIR has for it."""
    return f"""
  pub {name}-is : (constant_by_text bits64 members constants {number} ≡ {value}) × (constant_by_mir bits64 members constant-mir {number} ≡ {value})
  {name}-is = (refl, refl)
"""

def prove(work, library, functions, constants, everything, values):
    """Has AnTT admit a theorem for each of these, from an empty cache, and compares the terms with the compiler's. The
    crate's module is written again with the validated functions alone, which call only each other."""
    write(work, 'Crate', program(library, everything, functions))
    straight = never_loop(library, functions)
    write(work, 'Passes', PASSES + '-- Those that never come to a loop, about which more is said, and all.\nabbrev pub straight : List FunctionId\nstraight = [ '
          + ', '.join(str(library.number(n)) for n in straight) + ' ]\n\nabbrev pub checked : List FunctionId\nchecked = [ '
          + ', '.join(str(library.number(n)) for n in functions) + ' ]\n\n' + unfolded()
          + '\n  pub straight-passes : check_program bits64 members constants functions false mir straight ≡ true\n  straight-passes = refl\n'
          + '\n  pub passes : check_program bits64 members constants functions true mir checked ≡ true\n  passes = refl\n'
          # What all the claims together say of MIR's own semantics: in any program that has these functions, on any target
          # whose words have 64 bits, the tree of each checked function ends in what its text gives.
          + '\n  pub plain : all_plain mir ≡ true\n  plain = refl\n'
          + '\n  pub denoted : (program : Program) → program.declarations.target.pointer_size ≡ bits64 → Within program mir →\n'
          + '      Denoted program members constants functions mir straight bits64\n'
          + '  denoted program wide within = crate_denoted program members constants functions mir straight bits64 wide within plain\n'
          + '\n  pub loops-denoted : (program : Program) → program.declarations.target.pointer_size ≡ bits64 → Within program mir →\n'
          + '      LoopsDenoted program members constants functions mir checked bits64\n'
          + '  loops-denoted program wide within = crate_loops_denoted program members constants functions mir checked bits64 wide within plain\n'
          # The same of the constants, as the functions without parameters that MIR has for them.
          + '\n  pub constants-plain : all_plain constant-mir ≡ true\n  constants-plain = refl\n'
          + '\n  pub constants-denoted : (program : Program) → program.declarations.target.pointer_size ≡ bits64 → Within program constant-mir →\n'
          + '      (id : FunctionId) (f : Function) → function_of id constant-mir ≡ some f → (v : Value) → constant_by_mir bits64 members constant-mir id ≡ ok v →\n'
          + '      Ends program (enter program (call (record { id = id; generic_args = [] }) [] (result_type program f))) (ok v)\n'
          + '  constants-denoted program wide within = constant_denoted program members constant-mir bits64 wide within constants-plain\n')
    claims = [claim(n, library.number(n), library.term(n)[1], len(functions) if n not in straight else len(straight), n not in straight) for n in functions]
    claims += [constant_claim(n, library.number(n), values[n][0]) for n in constants]
    modules = [f'Claims{k}' for k in range(0, len(claims), SIZE)]
    for k, module in zip(range(0, len(claims), SIZE), modules):
        write(work, module, CLAIMS + unfolded() + ''.join(claims[k:k + SIZE]))
    write(work, 'Lib', ''.join(f'pub mod {it}\n' for it in ['Crate', 'Report', 'Passes', *modules]))
    cache = os.path.join(os.path.abspath(work), 'cache')
    if os.path.exists(cache): sys.exit(f'{cache} exists, and a verdict of record starts without a cache')
    done = antt(work, 'check', '--no-cache', '-j', '6', 'src')
    open(os.path.join(work, 'check.txt'), 'w', encoding='utf-8').write(done.stdout)
    if done.returncode: sys.exit('antt refused the claims:\n' + done.stdout[-4000:])
    admitted = sum(int(n) for n in re.findall(r'^src/Claims\d+\.antt: (\d+) declaration\(s\) admitted, 0 rejected, 0 with holes', done.stdout, re.M))
    if not re.search(r'^src/Passes\.antt: 9 declaration\(s\) admitted, 0 rejected, 0 with holes', done.stdout, re.M): sys.exit('not all of Passes was admitted')
    if admitted != len(claims): sys.exit(f'{admitted} claims admitted, not {len(claims)}')
    print(f'{admitted} of {len(claims)} claims admitted by antt, from an empty cache, at 64 bits, and three that tie them to MIR\'s own semantics: all {len(functions)} functions, {len(functions) - len(straight)} of them with loops, and all {len(constants)} constants')
    compare(work, library, functions + constants)

def compare(work, library, names):
    """Whether the functions of MIR that AnTT holds for the claims are the compiler's, and have its numbers."""
    antt(work, 'check', 'src/Report.antt')  # `--no-cache` leaves nothing to print; a module is kept once another imports it.
    shown = antt(work, 'print', os.path.join(os.path.abspath(work), 'cache', 'RattleCrate.Crate.oantt')).stdout
    mine = dict(re.findall(r'^"RattleCrate\.Crate\.([^"]+)" = (.*)$', shown, re.M))
    held = {}
    for number, x in canon_pairs(mine['mir']) + canon_pairs(mine['constant-mir']):
        if number in held: sys.exit(f'two functions of number {number}')
        held[number] = x
    for name in names:
        number, term = library.term(name)
        if canon(tree(mine[held[number]])) != canon(tree(term)): sys.exit(f'{name} is not as the compiler has it')
    own = sum(name in library.kernel.functions for name in names)
    print(f'{own} of {own} functions of MIR are the compiler\'s, by name and number, and {len(names) - own} constants by name')

def alone(name):
    """The name without the types that it has as words, and without the number of an `impl` among those of its name."""
    words = ['T' if it in PRIMITIVES else it for it in name.split('-')]
    return '-'.join(it for it in words if not it.isdigit())

def bare(text):
    return text[1:-1] if text.startswith('(') and text.endswith(')') else text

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
        if verdict == 'calls_differ': verdict = 'mismatch: the text and MIR call other functions'
        if verdict == 'types_differ': verdict = 'mismatch: the text and MIR have other types'
        if verdict is None: verdict = 'unvalidated: ' + (reason_of(why) if why else 'left out')
        elif verdict == 'text_not_covered':
            missing = [it for it in library.callees(name) if outcome.get(it) != 'validated']
            verdict = 'unvalidated: ' + ('calls a function that isn\'t validated' if missing else 'a form of the text that isn\'t covered')
        elif verdict not in ('validated',) and not verdict.startswith('mismatch'): verdict = 'unvalidated: ' + REASONS[verdict]
        lines.append(f'{name}: {verdict}')
        count[verdict if not verdict.startswith('mismatch') else 'mismatch'] += 1
    for name in constants:
        text, mir = values[name]
        lines.append(f'{name} (a constant): ' + ('unvalidated' if 'unsupported' in (text, mir) or text == mir == 'faulted' else
            'validated' if text == mir else f'mismatch: {text} by the text, {mir} in MIR'))
    with open(os.path.join(work, 'report.txt'), 'w', encoding='utf-8') as f: f.write('\n'.join(lines) + '\n')
    for verdict, n in count.most_common(): print(f'{n:6} {verdict}')
    total = sum(count.values())
    good, bad = count['validated'], count['mismatch']
    if total != len(library.kernel.functions): sys.exit('the numbers don\'t add up')
    print(f'{crate}: {good} validated + {bad} mismatch + {total - good - bad} unvalidated = {total} functions')
    print(f'{len({alone(n) for n in names if outcome.get(n) == "validated"})} of the validated ones are left if the copies for each integer type count as one')
    of = len(library.kernel.constants)
    same = sum(line.endswith('(a constant): validated') for line in lines)
    wrong = sum('(a constant): mismatch' in line for line in lines)
    print(f'{crate}: {same} validated + {wrong} mismatch + {of - same - wrong} unvalidated = {of} constants')
    if '--claims' in sys.argv:
        prove(work, library, [n for n in functions if outcome[n] == 'validated'],
              [line.split(' (a')[0] for line in lines if line.endswith('(a constant): validated')], constants, values)
    print(f'{time.time() - start:.0f} s')
    sys.exit(1 if bad or wrong else 0)

if __name__ == '__main__':
    main()
