#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""usage: crate.py CRATE SOURCE.rt KERNEL.txt WORK

Checks every function of a crate of one file against the MIR that the compiler made of it, with the checker in src/.
KERNEL.txt is what `antt print` shows of the crate's modules `src` and `code`, and WORK a new folder for the project that
this writes. Prints the outcome of each function, and then the counts.

A function is `validated` only if AnTT admits the claim about it in WORK/src/Claims.antt, for the file's whole text and
the compiler's list of functions. What this writes of the compiler's terms is compared with KERNEL.txt afterwards; that
KERNEL.txt is of this source is for tools/print_crate.sh to check. Exit status 0 if no function is a mismatch and the
compiler's list has each function of the file, and 1 otherwise.
"""
import json, os, re, subprocess, sys
sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '../../clauses/tools'))
sys.path.insert(0, os.path.join(HERE, '../../validate/tools'))
sys.setrecursionlimit(100000)
from chain import unfolding
from kernel_to_antt import conv, nat
from statements import tree

HEAD = '-- Written by tools/crate.py.\n'
BASE = '''use RattleLanguage.Syntax as Mir
from Rattle.base.specs.Text use Text
from RattleCalls.Program use Functions, Names
from std.List use [], ◌∷◌
'''

def bodies(path):
    """{name: tree} for the lines `"NAME" = TERM`."""
    found = {}
    for line in open(path, encoding='utf-8'):
        if m := re.match(r'"([^"]+)" = (.*)$', line):
            found[m[1]] = tree(m[2])
    return found

def elements(x):
    """The elements of a list, which the compiler and std.List each build with constructors of their own."""
    found = []
    while True:
        if x[0] == 'con':  # (con "List" . "◌∷◌" head tail)
            args = x[4:] if x[2] == '.' else x[3:]
            if not args:
                return found
            head, x = args
        elif len(x) == 2 and x[0][0] == 'def' and x[0][1].endswith('.nil"'):
            return found
        else:  # ((((def "….cons" 0) TYPE) head) tail)
            assert x[0][0][0][1].endswith('.cons"'), x[0][0][0]
            head, x = x[0][1], x[1]
        found.append(head)

def functions_of(crate, found):
    """[(name, number, body)] in the order of the compiler's own list, which says which number is which function."""
    code = dict((it[0], it[1]) for it in found[f'Rattle-{crate}-crate-code.code'][1:])
    out = []
    for pair in elements(code['functions']):
        fields = dict((it[0], it[1]) for it in pair[1:])
        full = fields['1'][1].strip('"')
        out.append((full.split('crate-src.', 1)[1], int(nat(fields['0'][2])), found[full]))
    return out

def callers_first(functions):
    """The names in an order in which each function comes before those that it calls. AnTT checks that it does."""
    text = {name: conv(body) for name, _, body in functions}
    numbers = {number: name for name, number, _ in functions}
    done, order = set(), []
    def visit(name):
        if name not in done:
            done.add(name)
            for number in re.findall(r'\(Mir\.function (\d+)', text[name]):
                if int(number) in numbers:
                    visit(numbers[int(number)])
            order.append(name)
    for name, *_ in functions:
        visit(name)
    return order[::-1]

def canon(x):
    """A term with its lists as Python's, its numbers as numbers and its names without their modules. The compiler builds a
    list with functions of `RattleGenerated`, which are std.List's constructors, and AnTT prints the type for these only."""
    if isinstance(x, str):
        return x
    if x[0] == 'lit':
        return int(nat(x[2]))
    if x[0] == 'rec':
        return {it[0]: canon(it[1]) for it in x[1:]}
    if x[0] == 'def':
        return ('def', re.split(r'crate-src\.|RattleCrate\.Crate\.', x[1].strip('"'))[-1])
    is_list = x[0] == 'con' and x[1] == '"std.List.Defs.List"' or \
        isinstance(x[0], list) and re.search(r'RattleGenerated\.\w+\.(cons|nil)"', str(x))
    if is_list:
        return [canon(it) for it in elements(x)]
    if x[0] != 'con':
        raise SystemExit(f'a term of another form: {str(x)[:200]}')
    parts = [it for it in x[1:] if it != '.']
    return ('con', parts[0], parts[1], *map(canon, parts[2:]))

def compare(crate, source, theirs, mine):
    """What of my module AnTT holds as the compiler does: {name: is it the same}."""
    code = dict((it[0], it[1]) for it in theirs[f'Rattle-{crate}-crate-code.code'][1:])
    numbers = canon(code['functions'])
    prefix = 'RattleCrate.Crate.'
    names = {bytes(it['0']).decode(): it['1'] for it in canon(mine[prefix + 'names'])}
    same = {'the text': bytes(canon(mine[prefix + 'text'])) == source,
            'the list of functions': canon(mine[prefix + 'functions']) == numbers,
            'the names': names == {it['1'][1]: it['0'] for it in numbers} and len(names) == len(canon(mine[prefix + 'names']))}
    for it in numbers:
        name = it['1'][1]
        same[name] = canon(theirs[f'Rattle-{crate}-crate-src.{name}']) == canon(mine[prefix + name])
    return same

def as_text(data):
    return '[ ' + ', '.join(map(str, data)) + ' ]'

def project(work, name):
    os.makedirs(os.path.join(work, 'src'))
    folder = os.path.realpath(os.path.join(HERE, '..'))
    own = json.load(open(os.path.join(folder, 'antt-project.json'), encoding='utf-8'))
    mounts = {key: os.path.normpath(os.path.join(folder, path)) for key, path in own['mounts'].items()}
    own.update(name=name, mounts={'RattleCalls': folder, **mounts})
    with open(os.path.join(work, 'antt-project.json'), 'w', encoding='utf-8') as f:
        json.dump(own, f, indent=2)

def write(work, module, text):
    with open(os.path.join(work, 'src', f'{module}.antt'), 'w', encoding='utf-8', newline='\n') as f:
        f.write(HEAD + text)

def antt(work, *arguments):
    # Every verdict is made with a cache folder of its own, which starts empty.
    env = dict(os.environ, ANTT_NO_PROJECT_YAML='1', ANTT_CACHE_DIR=os.path.join(os.path.abspath(work), 'cache'))
    return subprocess.run([os.environ.get('ANTT', 'antt'), *arguments], cwd=work, env=env, text=True,
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

def crate_module(source, functions):
    """The file's text, the compiler's functions and the names to check, as AnTT terms."""
    order = callers_first(functions)
    number = {name: n for name, n, _ in functions}
    return (BASE + f'\nabbrev pub text : Text\ntext = {as_text(source)}\n'
            + ''.join(f'\nabbrev pub {name} : Mir.Function\n{name} = {conv(body)}\n' for name, _, body in functions)
            + '\nabbrev pub functions : Functions\nfunctions = [ ' + ', '.join(f'({n}, {name})' for name, n, _ in functions) + ' ]\n'
            + '\nabbrev pub names : Names\nnames = [ ' + ', '.join(f'({as_text(name.encode())}, {number[name]})' for name in order) + ' ]\n')

REPORT = '''from RattleCalls.Program use unlisted_in
from RattleCalls.Report use Verdict, report
from RattleIntegers.Integer use negative, pos
from RattleLanguage.Target use bits64
from Rattle.base.specs.Text use Text
from {module} use functions, names, text
from std.List use List, [], ◌∷◌
from std.Option use Option

abbrev pub all : List (Text × Verdict)
all = report bits64 text functions names [ pos 0, pos 1, pos 2, pos 7, pos 100, negative 1 ]

-- The functions of the text that the compiler's list doesn't have, or none if the text isn't covered.
abbrev pub missing : Option (List Text)
missing = unlisted_in text names
'''

TYPES = {'bool': ('Bool', 'bool {}', 'c_bool'), 'usize': ('ℤ', 'int u64 {}', 'c_usize'), 'isize': ('ℤ', 'int i64 {}', 'c_isize')}
TYPES.update({f'{sign}{width}': ('ℤ', f'int {sign}{width} {{}}', f'c_int {sign}{width}') for sign in 'ui' for width in (8, 16, 32, 64, 128)})

CLAIMS = '''from Prim.Native.Nat use ℕ, ◌≤◌
from RattleCalls.Program use Names, check_text, run_mir, run_text, text_agrees, unlisted_in
from RattleCalls.Types use c_bool, c_int, c_isize, c_usize
from RattleIntegers.Integer use ℤ
from RattleLanguage.Syntax use i128, i16, i32, i64, i8, u128, u16, u32, u64, u8
from RattleLanguage.Target use bits64
from RattleLanguage.Value use bool, int
from RattleCrate.Crate use functions, names, text
from RattleValidate.Check use Agree
from std.Bool use Bool, true
from std.List use List, [], ◌∷◌
from std.Option use some
from std.Path use refl, ◌≡◌

'''

def types_of(body):
    """The names of a function's types in Rust, of the parameters and of the result."""
    fields = dict((it[0], it[1]) for it in body[1:])
    return [conv(it).strip('()').split('Mir.')[-1] for it in elements(fields['parameters']) + [fields['result']]]

def claims(functions, order, is_complete):
    """A claim for each function in `order`: at all arguments its text and its MIR give the same value or both fault."""
    found = {name: (number, body) for name, number, body in functions}
    out = [CLAIMS, 'abbrev pub checked : Names\nchecked = [ '
           + ', '.join(f'({as_text(name.encode())}, {found[name][0]})' for name in order) + ' ]\n\nmod _ where\n  unfolding\n'
           + ''.join(f'    {it}\n' for it in unfolding())
           + '\n  pub passes : check_text bits64 text functions checked ≡ true\n  passes = refl\n'
           + is_complete * '\n  pub all-are-listed : unlisted_in text names ≡ some []\n  all-are-listed = refl\n']
    for name in order:
        number, body = found[name]
        *parameters, result = types_of(body)
        binders = ''.join(f' (x{k} : {TYPES[ty][0]})' for k, ty in enumerate(parameters))
        values = '[ ' + ', '.join(TYPES[ty][1].format(f'x{k}') for k, ty in enumerate(parameters)) + ' ]'
        types = '[ ' + ', '.join(TYPES[ty][2] for ty in parameters) + ' ]'
        written = as_text(name.encode())
        out.append(f'''
  pub {name}-agrees : (depth : ℕ) → {len(order)} ≤ depth →{binders + ' →' if binders else ''}
      Agree (run_text bits64 text depth {written} {values})
        (run_mir bits64 functions depth {number} {values})
  {name}-agrees depth deep{''.join(f' x{k}' for k in range(len(parameters)))} =
      text_agrees bits64 text functions checked passes {written} {number} ({types}, {TYPES[result][2]}) refl refl depth
        deep {values} grind
''')
    return ''.join(out)

def verdicts(work, module, asked):
    """{name: words} as antt computes them."""
    done = antt(work, 'nf', f'src/{module}.antt', 'all')
    text = re.sub(r'\b(?:[A-Z]\w*\.)+(?=\w)', '', re.sub(r'\s+', ' ', done.stdout))
    found = {}
    for m in re.finditer(r'\((\[[\d, ]+\]|(?:\d+ ∷ )+\[\]), (validated|unvalidated|mismatch (?:(?!\) ∷ \((?:\[|\d+ ∷)|\) ∷ \[\]$|\) ∷ \[\] ).)*)', text):
        name = bytes(int(it) for it in re.findall(r'\d+', m[1])).decode()
        found[name] = m[2]
    if set(found) != set(asked):
        sys.exit(f'antt gave {len(found)} of {len(asked)} verdicts:\n{done.stdout[:3000]}')
    return found

def missing(work):
    """The names of the functions that the text has and the compiler's list hasn't, or None if the text isn't covered."""
    out = re.sub(r'\b(?:[A-Z]\w*\.)+(?=\w)', '', re.sub(r'\s+', ' ', antt(work, 'nf', 'src/Report.antt', 'missing').stdout))
    if re.search(r'\bnone\b', out):
        return None
    if not (m := re.search(r'\bsome (.*)', out)):
        sys.exit(f'antt gave no list of the missing functions:\n{out[:2000]}')
    if m[1].strip().startswith('[]'):
        return []
    names = [bytes(map(int, re.findall(r'\d+', it))).decode() for it in re.findall(r'\[[\d, ]+\]|(?:\d+ ∷ )+\[\]', m[1])]
    return names or sys.exit(f'a list of missing functions that this can\'t read:\n{out[:2000]}')

def main():
    crate, source_file, kernel, work = sys.argv[1:]
    theirs, source = bodies(kernel), open(source_file, 'rb').read()
    functions = functions_of(crate, theirs)
    project(work, 'RattleCrate')
    write(work, 'Crate', crate_module(source, functions))
    write(work, 'Report', REPORT.replace('{module}', 'RattleCrate.Crate'))
    write(work, 'Lib', 'pub mod Crate\npub mod Report\n')
    outcome = verdicts(work, 'Report', [it[0] for it in functions])
    lost = missing(work)
    good = [name for name in callers_first(functions) if outcome[name] == 'validated']
    if good:
        write(work, 'Claims', claims(functions, good, lost == []))
        write(work, 'Lib', 'pub mod Crate\npub mod Report\npub mod Claims\n')
    done = antt(work, 'check', '--no-cache', '-j', '2', 'src')
    if done.returncode:
        sys.exit('antt refused the claims:\n' + done.stdout[-4000:])
    admitted = re.search(r'^src/Claims\.antt: (\d+) declaration\(s\) admitted, 0 rejected, 0 with holes', done.stdout, re.M)
    expected = len(good) + 2 + (lost == [])  # `checked`, `passes` and `all-are-listed` are more.
    if good and (not admitted or int(admitted[1]) != expected):
        sys.exit(f'{admitted and admitted[1]} claims admitted, not {expected}')

    antt(work, 'check', 'src/Crate.antt')
    printed = os.path.join(work, 'printed.txt')
    with open(printed, 'w', encoding='utf-8') as f:
        f.write(antt(work, 'print', os.path.join(os.path.abspath(work), 'cache', 'RattleCrate.Crate.oantt')).stdout)
    same = compare(crate, source, theirs, bodies(printed))
    if not all(same.values()):
        sys.exit('not as the compiler has it: ' + ', '.join(it for it, yes in same.items() if not yes))
    for name, *_ in functions:
        print(f'{name}: {outcome[name]}')
    count = {kind: sum(it.split()[0] == kind for it in outcome.values()) for kind in ('validated', 'mismatch', 'unvalidated')}
    print(f'{crate}: ' + ' + '.join(f'{n} {kind}' for kind, n in count.items()) + f' = {len(functions)}')
    print(f'{len(functions)} of {len(functions)} functions are those of {os.path.basename(kernel)}, and so are their numbers; the text is the file\'s')
    if lost is None:
        print(f'{os.path.basename(source_file)}: not covered, since it doesn\'t parse, has an item that is no function, or has two of one name')
    for name in lost or []:
        print(f'{name}: the compiler\'s list has no such function')
    sys.exit(1 if count['mismatch'] or lost else 0)

if __name__ == '__main__':
    main()
