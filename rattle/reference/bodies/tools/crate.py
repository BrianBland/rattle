# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""What the other tools here share: the compiler's functions of a crate, a program for the checker, and running AnTT."""
import glob, json, os, re, subprocess, sys
sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, '../../clauses/tools'), os.path.join(HERE, '../../validate/tools'), HERE]
sys.setrecursionlimit(100000)
from items import Crate, PRIMITIVES, Unread
from kernel_to_antt import conv, nat
from statements import tree

HEAD = '-- Written by reference/bodies/tools.\n'

def elements(x):
    """The elements of a list, which the compiler and std.List each build with constructors of their own."""
    found = []
    while True:
        if x[0] == 'con':
            args = x[4:] if x[2] == '.' else x[3:]
            if not args: return found
            head, x = args
        elif len(x) == 2 and x[0][0] == 'def' and x[0][1].endswith('.nil"'): return found
        else:
            assert x[0][0][0][1].endswith('.cons"'), x[0][0][0]
            head, x = x[0][1], x[1]
        found.append(head)

class Kernel:
    """The compiler's functions, printed by `antt print` from the terms of the crate: {name: (number, term's text)}."""
    def __init__(self, folder, crate):
        self.terms, self.functions = {}, {}
        code = None
        for path in sorted(glob.glob(os.path.join(folder, '*.txt'))):
            for line in open(path, encoding='utf-8'):
                if m := re.match(r'"([^"]+)" = (.*)$', line):
                    if m[1] == f'Rattle-{crate}-crate-code.code': code = m[2]
                    elif '-crate-src.' in m[1]: self.terms[m[1]] = m[2]
        # The list is long, so its pairs are read off the text: (rec (0 (lit nat N)) (1 (def "NAME" 0))).
        fields = dict((it[0], it[1]) for it in tree(code)[1:])
        for pair in elements(fields['functions']):
            it = dict((k[0], k[1]) for k in pair[1:])
            full = it['1'][1].strip('"')
            name = re.sub(r"^piece'\d+\.", '', full.split('-crate-src.', 1)[1])
            if name in self.functions: sys.exit(f'two functions named {name}')
            self.functions[name] = (int(nat(it['0'][2])), self.terms[full])
        # The list has no constants. Each has a function without parameters among the terms, and gets a number here.
        listed = {name for name in self.functions}
        self.constants = {}
        for full, term in self.terms.items():
            name = re.sub(r"^piece'\d+\.", '', full.split('-crate-src.', 1)[1])
            if name not in listed and '(variables ' in term and '(body ' in term: self.constants[name] = (len(self.constants), term)
        if {n for n, _ in self.functions.values()} & {n for n, _ in self.constants.values()}: sys.exit('a number of two items')

def canon(x):
    """A term with its lists as Python's, its numbers as numbers and its names without their modules. The compiler builds a
    list with functions of `RattleGenerated`, which are std.List's constructors, and AnTT prints the type for these only."""
    if isinstance(x, str): return x
    if x[0] == 'lit': return int(nat(x[2]))
    if x[0] == 'rec': return {it[0]: canon(it[1]) for it in x[1:]}
    if x[0] == 'def': return ('def', x[1].strip('"').split('.')[-1])
    if x[0] == 'con' and x[1] == '"std.List.Defs.List"' or isinstance(x[0], list) and re.search(r'RattleGenerated\.\w+\.(cons|nil)"', str(x)[:400]):
        return [canon(it) for it in elements(x)]
    if x[0] != 'con': sys.exit(f'a term of another form: {str(x)[:200]}')
    parts = [it for it in x[1:] if it != '.']
    return ('con', parts[0], parts[1], *map(canon, parts[2:]))

def canon_pairs(term):
    """[(number, name)] of a printed list of functions."""
    return [(it['0'], it['1'][1]) for it in canon(tree(term))]

COVERED = {
    'Statement': {'assign', 'call', 'cond', 'return', 'block', 'exit', 'loop'},
    'Rvalue': {'operand', 'binary', 'unary', 'cast', 'truncating_cast', 'saturating_cast'},
    'Ty': {'int', 'bool', 'usize', 'isize', 'unit', 'non_null', 'raw_pointer'},  # The last three are of variables for unwinding.
    'Operand': {'copy', 'constant'},
}

def uncovered(term):
    """The forms of MIR in a function that the checker doesn't cover, each `Statement loop` or the like."""
    found = set()
    for sort, name in re.findall(r'\(con "RattleLanguage\.Syntax\.(\w+)"\."RattleLanguage\.Syntax\.(\w+)"', term):
        if sort in COVERED and name not in COVERED[sort]: found.add(f'{sort} {name}')
    return sorted(found)

def as_text(data):
    return '[ ' + ', '.join(map(str, data)) + ' ]' if data else '[]'

INTRINSICS = {
    **{f'wrapping_{op}': f'two (BinaryOp.{op} Mode.wrapping)' for op in ('add', 'sub', 'mul', 'shl', 'shr')},
    **{f'saturating_{op}': f'two (BinaryOp.{op} Mode.saturating)' for op in ('add', 'sub', 'mul')},
    'min': 'two (BinaryOp.min Mode.strict)', 'max': 'two (BinaryOp.max Mode.strict)',
    'rotate_left': 'two BinaryOp.rotate_left', 'rotate_right': 'two BinaryOp.rotate_right',
    'wrapping_abs': 'one (UnaryOp.abs Mode.wrapping)',
    **{name: f'one UnaryOp.{name}' for name in ('count_ones', 'leading_zeros', 'trailing_zeros', 'swap_bytes', 'reverse_bits')},
    'truncating_cast': 'converting Cast.truncating', 'saturating_cast': 'converting Cast.saturating',
}
CORE_TYPES = {'bool': 'c_bool', 'usize': 'c_usize', 'isize': 'c_isize', **{f'{s}{w}': f'(c_int {s}{w})' for s in 'ui' for w in (8, 16, 32, 64, 128)}}

IMPORTS = '''from Rattle.base.specs.Text use Text
from RattleBodies.Item use shape_in
from RattleBodies.Operators use Cast
from RattleBodies.Program use Entries, Functions
from RattleBodies.Source use Members, converting, intrinsic, item, one, two
from RattleCalls.Types use c_bool, c_int, c_isize, c_usize
from RattleLanguage.Syntax use BinaryOp, Mode, UnaryOp, i128, i16, i32, i64, i8, u128, u16, u32, u64, u8
use RattleLanguage.Syntax as Mir
from std.List use List, [], ◌∷◌
'''

class Library:
    """A crate's source and the compiler's terms of it, side by side."""
    def __init__(self, source, kernel):
        self.source, self.kernel = source, kernel
        self.why = {}
        self.cache = {}

    def term(self, name):
        """(number, term) of a function or a constant, or None."""
        return self.kernel.functions.get(name) or self.kernel.constants.get(name)

    def number(self, name):
        return self.term(name)[0]

    def target(self, it):
        if it.intrinsic: return f'intrinsic ({INTRINSICS[it.intrinsic]})' if it.intrinsic in INTRINSICS else None
        return f'item {self.number(it.name)}' if self.term(it.name) else None

    def entry(self, name):
        """(text, scope, the names of the functions and constants that it uses, the methods' names), or None and why."""
        if name not in self.cache: self.cache[name] = self.make(name)
        return self.cache[name]

    def make(self, name):
        if self.term(name) and (forms := uncovered(self.term(name)[1])): return None, 'MIR: ' + ', '.join(forms)
        it = self.source.items.get(name)
        if it is None: return None, 'no text'
        if it.is_unplain or it.has_cfg: return None, 'an impl with parameters, bounds or attributes'
        if it.intrinsic: return None, 'an intrinsic'
        if self.source.hides_types(self.source.modules[it.module]): return None, 'a type of its file has a primitive name'
        toks = self.source.expanded(it)
        if toks is None: return None, 'a macro in the body'
        return (it.render(toks), *self.names_in(it, toks)), None

    def names_in(self, it, toks):
        """(scope, the names of the functions and constants that it uses, the methods' names) for these tokens of the item."""
        scope, uses, methods, k = {}, [], set(), 0
        own = it.owner[1] if it.owner else None
        words = [t for _, t in toks]
        while k < len(words):
            t = words[k]
            if re.match(r'[A-Za-z_]\w*$', t) and not (k and words[k - 1] in ('.', '::')):
                path = [t]
                while k + 2 < len(words) and words[k + 1] == '::' and re.match(r'[A-Za-z_]\w*$', words[k + 2]):
                    path.append(words[k + 2]); k += 2
                if len(path) == 2 and (path[0] in PRIMITIVES or path[0] == 'Self'):
                    methods.add((own if path[0] == 'Self' else path[0], path[1]))
                else:
                    found = self.source.resolve(it.module, path)
                    # A function's name hides nothing, so it is there only where it is called.
                    if hasattr(found, 'kind') and found is not it and (found.kind == 'const' or k + 1 < len(words) and words[k + 1] in ('(', '::')):
                        if to := self.target(found):
                            scope[tuple(path)] = to
                            if to.startswith('item'): uses.append(found.name)
            elif t == '>' and k + 2 < len(words) and words[k + 1] == '::' and k > 1 and words[k - 2] == '<':
                methods.add((own if words[k - 1] == 'Self' else words[k - 1], words[k + 2]))
            if t == '.' and k + 1 < len(words) and re.match(r'[a-z_]\w*$', words[k + 1]): methods.add((None, words[k + 1]))
            k += 1
        # A method's name stands for one function for each type, whether or not the compiler's function calls it.
        members = []
        for ty, short in sorted(methods, key=str):
            for one in PRIMITIVES if ty is None else [ty]:
                them = self.source.members.get((one, short), [])
                if len(them) == 1 and not them[0].is_unplain and (to := self.target(them[0])): members.append((one, short, them[0].name))
        return scope, uses, members

    def callees(self, name):
        """The functions that its MIR calls, by name."""
        if not hasattr(self, 'by_number'): self.by_number = {n: k for k, (n, _) in self.kernel.functions.items()}
        return [self.by_number[int(n)] for n in dict.fromkeys(called(self.term(name)[1])) if int(n) in self.by_number]

def never_loop(library, names):
    """Those of the names that have no loop and call only such ones."""
    held, left = {}, set(names)
    def visit(name):
        if name not in held:
            held[name] = False
            held[name] = name in left and 'Syntax.loop"' not in library.term(name)[1] and all(visit(it) for it in library.callees(name))
        return held[name]
    return [name for name in names if visit(name)]

def called(term):
    # A number is printed in base 2 ^ 32 or so as `(lit nat [a b])`; `nat` reads it.
    return [nat(tree(m)) if False else str(int(nat(tree(m)[2]))) for m in re.findall(r'"RattleLanguage\.Syntax\.function" (\(lit nat \[[^\]]*\]\))', term)]

def scope_text(scope):
    pairs = ', '.join('([ ' + ', '.join(as_text(p.encode()) for p in path) + f' ], {to})' for path, to in scope.items())
    return f'[ {pairs} ]' if pairs else '[]'

def members_text(rows):
    rows = ', '.join(f'({CORE_TYPES[ty]}, {as_text(short.encode())}, item {n})' for ty, short, n in rows)
    return f'[ {rows} ]' if rows else '[]'

def program(library, constants, functions):
    """The module with the texts, the compiler's functions and the entries. Users come before what they use."""
    out, members = [IMPORTS], {}
    ident = {name: f'x{k}' for k, name in enumerate([*constants, *functions])}
    for name, x in ident.items():
        (text, scope, uses, them), _ = library.entry(name)
        for m in them: members[m] = library.number(m[2])
        out.append(f'\n-- {name}\nabbrev pub {x}-text : Text\n{x}-text = {as_text(text.encode())}\n')
        out.append(f'\nabbrev pub {x} : Mir.Function\n{x} = {conv(tree(library.term(name)[1]))}\n')
    def entries(names):
        rows = [f'    record {{ number = {library.number(name)}; scope = {scope_text(library.entry(name)[0][1])}; shape = shape_in {ident[name]}-text }}' for name in names]
        return '[\n' + ',\n'.join(rows) + ' ]' if rows else '[]'
    out.append(f'\nabbrev pub constants : Entries\nconstants = {entries(constants)}\n')
    out.append(f'\nabbrev pub functions : Entries\nfunctions = {entries(functions)}\n')
    out.append('\nabbrev pub members : Members\nmembers = ' + members_text([(ty, short, n) for (ty, short, _), n in members.items()]) + '\n')
    # The constants' numbers are of this tool's making, so what a constant is in MIR is kept apart from the functions.
    for own, names in (('mir', functions), ('constant-mir', constants)):
        rows = ', '.join(f'({library.number(name)}, {ident[name]})' for name in names)
        out.append(f'\nabbrev pub {own} : Functions\n{own} = ' + (f'[ {rows} ]' if rows else '[]') + '\n')
    ids = ', '.join(str(library.number(name)) for name in functions)
    out.append(f'\nabbrev pub ids : List Mir.FunctionId\nids = ' + (f'[ {ids} ]' if ids else '[]') + '\n')
    return ''.join(out)

def project(work, name):
    os.makedirs(os.path.join(work, 'src'), exist_ok=True)
    folder = os.path.realpath(os.path.join(HERE, '..'))
    own = json.load(open(os.path.join(folder, 'antt-project.json'), encoding='utf-8'))
    mounts = {key: os.path.normpath(os.path.join(folder, path)) for key, path in own['mounts'].items()}
    own.update(name=name, mounts={'RattleBodies': folder, **mounts})
    json.dump(own, open(os.path.join(work, 'antt-project.json'), 'w', encoding='utf-8'), indent=2)

def write(work, module, text):
    with open(os.path.join(work, 'src', f'{module}.antt'), 'w', encoding='utf-8', newline='\n') as f:
        f.write(HEAD + text)

def antt(work, *arguments, cache=None):
    env = dict(os.environ, ANTT_NO_PROJECT_YAML='1', ANTT_CACHE_DIR=cache or os.path.join(os.path.abspath(work), 'cache'))
    return subprocess.run([os.environ.get('ANTT', 'antt'), *arguments], cwd=work, env=env, text=True,
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
