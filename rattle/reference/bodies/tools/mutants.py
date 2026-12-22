#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""usage: mutants.py CRATE SOURCE KERNEL WORK

After `report_bodies.py CRATE SOURCE KERNEL WORK --claims`: changes each validated function and constant in one place at a
time, and has the checker judge it again. Either the compiler's MIR is changed and the text stays, or the text is changed
and MIR stays. All that it calls stays as it is.

A mutant that is still validated is a survivor. WORK/survivors.txt lists them. Those for which
`is_alike` holds mean the same as the original; any other makes the exit status 1. A text that the
checker can't read is refused too, but it says nothing about the comparison, so those are counted apart.
"""
import collections, itertools, json, os, random, re, sys
from concurrent.futures import ThreadPoolExecutor
from crate import *
from items import CLAUSES, close, text_of, tokens
from report_bodies import elements_of, plain

PARTS = 5
MOST = 100000  # More than these are drawn at random, with a fixed seed.
OTHER = {'add': 'sub', 'sub': 'add', 'mul': 'add', 'div': 'rem', 'rem': 'div', 'shl': 'shr', 'shr': 'shl', 'min': 'max', 'max': 'min',
         'lt': 'le', 'le': 'lt', 'gt': 'ge', 'ge': 'gt', 'eq': 'ne', 'ne': 'eq', 'bit_and': 'bit_or', 'bit_or': 'bit_xor',
         'bit_xor': 'bit_and', 'rotate_left': 'rotate_right', 'rotate_right': 'rotate_left',
         'count_ones': 'leading_zeros', 'leading_zeros': 'trailing_zeros', 'trailing_zeros': 'count_ones',
         'swap_bytes': 'reverse_bits', 'reverse_bits': 'swap_bytes', 'not': 'neg', 'neg': 'not'}
MODES = ('strict', 'wrapping', 'saturating')

def shown(x):
    return x if isinstance(x, str) else '(' + ' '.join(map(shown, x)) + ')'

def listed(x):
    found = []
    while x != '[]': found.append(x[0]); x = x[2]
    return found

def as_list(xs):
    out = '[]'
    for x in reversed(xs): out = [x, '∷', out]
    return out

def other_type(ty):
    return ['Mir.int', 'Mir.u8'] if ty != ['Mir.int', 'Mir.u8'] else ['Mir.int', 'Mir.i8']

def of_mir(x, types, signatures):
    """(kind, a changed body), for each place in this part of a body."""
    if isinstance(x, str): return
    head = x[0]
    def others(local):
        if int(local) < len(types):
            for k, ty in enumerate(types):
                if ty == types[int(local)] and str(k) != local: yield str(k)
    if head == 'Mir.seq':
        first, rest = x[1], x[2]
        if first[0] in ('Mir.assign', 'Mir.call', 'Mir.cond'): yield f'a dropped `{first[0][4:]}`', rest
        if rest[0] == 'Mir.seq' and first[0] == rest[1][0] == 'Mir.call':
            yield 'two calls in the other order', ['Mir.seq', rest[1], ['Mir.seq', first, rest[2]]]
    if head in ('Mir.assign', 'Mir.call'):
        for new in others(x[1]): yield 'a result in another local', [head, new] + x[2:]
    if head == 'Mir.call':
        own, arguments = x[2][1], listed(x[3])
        for k in range(1, len(arguments)):
            if arguments[k] != arguments[k - 1]:
                yield 'swapped arguments', x[:3] + [as_list(arguments[:k - 1] + [arguments[k], arguments[k - 1]] + arguments[k + 1:])]
        for number, signature in signatures.items():
            if number != own and signature == signatures.get(own): yield 'another callee', x[:2] + [['Mir.function', number, '[]'], x[3]]
    if head in ('Mir.binary', 'Mir.unary'):
        op = x[1] if isinstance(x[1], str) else x[1][0]
        if other := OTHER.get(op[4:]):
            # The operators without a mode come alone, and those with one as (Mir.add Mir.strict).
            with_mode = {'add', 'sub', 'mul', 'div', 'rem', 'shl', 'shr', 'min', 'max'}
            mode = x[1][1] if not isinstance(x[1], str) else 'Mir.wrapping'
            yield 'another operator', [head, [f'Mir.{other}', mode] if other in with_mode else f'Mir.{other}'] + x[2:]
        if not isinstance(x[1], str):
            for mode in MODES:
                if x[1][1] != 'Mir.' + mode: yield 'another mode', [head, [op, 'Mir.' + mode]] + x[2:]
        yield 'an operator at another type', x[:2] + [other_type(x[2])] + x[3:]
        if head == 'Mir.binary' and x[3] != x[4]: yield 'swapped operands', x[:3] + [x[4], x[3]]
    if head in ('Mir.cast', 'Mir.truncating_cast', 'Mir.saturating_cast'):
        yield 'a cast from another type', x[:1] + [other_type(x[1])] + x[2:]
        yield 'a cast to another type', x[:2] + [other_type(x[2])] + x[3:]
        yield 'another cast', ['Mir.truncating_cast' if head != 'Mir.truncating_cast' else 'Mir.saturating_cast'] + x[1:]
    if head == 'Mir.constant':
        if re.fullmatch(r'\d+', str(x[2])): yield 'another constant', x[:2] + [str(int(x[2]) + 1)]
        elif x[2][0] == 'negative': yield 'another constant', x[:2] + [['negative', str(int(x[2][1]) + 1)]]
    if head == 'Mir.copy':
        for new in others(x[1]): yield 'another local read', [head, new]
    if head == 'Mir.cond' and x[2] != x[3]: yield 'swapped arms', x[:2] + [x[3], x[2]]
    if head == 'Mir.loop': yield 'a loop that runs once', ['Mir.block', x[1]]
    if head == 'Mir.exit': yield 'an exit from another block', [head, str(int(x[1]) + 1)]
    for k in range(isinstance(head, str), len(x)):
        for kind, new in of_mir(x[k], types, signatures): yield kind, x[:k] + [new] + x[k + 1:]

SWAP = {'+': '-', '-': '+', '*': '+', '/': '%', '%': '/', '<': '<=', '<=': '<', '>': '>=', '>=': '>', '==': '!=', '!=': '==',
        '&&': '||', '||': '&&', '&': '|', '|': '^', '^': '&', '<<': '>>', '>>': '<<', 'true': 'false', 'false': 'true'}

def body_start(toks, is_const):
    """Where the changed part of an item starts: its body, or a constant's value."""
    depth, starts = 0, []
    if is_const:
        return next(k for k, (_, t) in enumerate(toks) if t == '=') + 1
    k, at = 0, next(k for k, (_, t) in enumerate(toks) if t == 'fn')
    last = None
    k = at
    while k < len(toks):
        if toks[k][1] in ('{', '(', '['): last = k if toks[k][1] == '{' else last; k = close(toks, k)
        elif toks[k][1] == '}': break
        else: k += 1
    return last + 1

def of_text(text, is_const, names_of_type):
    """(kind, a changed text)"""
    toks = tokens(text)
    start = body_start(toks, is_const)
    def made(k, n, *new):
        return text_of(toks[:k] + [(toks[k][0] or ' ' * (j > 0), t) for j, t in enumerate(new)] + toks[k + n:])
    words = [t for _, t in toks]
    for k in range(start, len(toks)):
        t = words[k]
        if t in SWAP: yield 'the other truth value' if t[0] in 'tf' else '`&&` and `||`' if t in ('&&', '||') else 'another operator', made(k, 1, SWAP[t])
        if t == '!': yield 'a dropped `!`', made(k, 1)
        if t == '-' and (words[k - 1] in OPEN_WORDS): yield 'a dropped `-`', made(k, 1)
        if re.match(r'\d', t):
            if m := re.fullmatch(r'(0x[0-9a-fA-F_]*|0b[01_]*|0o[0-7_]*|[0-9][0-9_]*)(_?[ui](?:8|16|32|64|128|size))?', t):
                yield 'another literal', made(k, 1, str(int(m[1].rstrip('_'), 0 if m[1][:1] == '0' and len(m[1]) > 1 and m[1][1] in 'xbo' else 10) + 1) + (m[2] or ''))
        if t == 'if' and words[k - 1] != 'else':
            a = k + 1
            while words[a] != '{': a = close(toks, a) if words[a] in ('(', '[') else a + 1
            b = close(toks, a)
            if b < len(words) and words[b] == 'else' and words[b + 1] == '{':
                c = close(toks, b + 1)
                yield 'swapped arms', text_of(toks[:a] + toks[b + 1:c] + toks[b:b + 1] + toks[a:b] + toks[c:])
            if b < len(words) and words[b] != 'else': yield 'a dropped `if`', text_of(toks[:k] + toks[b:])
        if t == 'return': yield 'a dropped `return`', made(k, 1)
        if t == 'while': yield 'a loop that runs once', made(k, 1, 'if')
        if t == ';' and k + 1 < len(words) and words[k + 1] != '}':
            a = k - 1
            while a >= start and words[a] not in (';', '{', '}'): a -= 1
            if words[a + 1] != 'let': yield 'a dropped statement', text_of(toks[:a + 1] + toks[k + 1:])
        if t in names_of_type and words[k - 1] not in ('.', '::') and words[k + 1] not in ('::', '('):
            for new in names_of_type[t]: yield 'another variable', made(k, 1, new)
        if t in ('wrapping_add', 'wrapping_sub', 'wrapping_mul', 'min', 'max', 'saturating_add', 'saturating_sub'):
            head, _, op = t.rpartition('_')
            yield 'another intrinsic or method', made(k, 1, (head + '_' if head else '') + {'add': 'sub', 'sub': 'add', 'mul': 'add', 'min': 'max', 'max': 'min'}[op])
        if words[k - 1] == 'as' and t in PRIMITIVES: yield 'another type in a cast', made(k, 1, 'u8' if t != 'u8' else 'i8')

OPEN_WORDS = {'(', '{', ',', '=', 'return', '+', '*', '/', '==', '<', '>', '&&', '||', ';', '[', 'if', 'else', '<<', '>>', '<=', '>=', '!='}

def parameters_of_text(text):
    """{a parameter's name: the names of the others of its type}, read off the signature."""
    toks = tokens(text)
    words = [t for _, t in toks]
    if 'fn' not in words: return {}
    a = words.index('(', words.index('fn'))
    inner = words[a + 1:close(toks, a) - 1]
    them, k = {}, 0
    if 'self' in inner: them['self'] = 'Self'
    for k in range(1, len(inner) - 1):
        if inner[k] == ':': them[inner[k - 1]] = inner[k + 1]
    own = re.search(r'\bfor (\w+)|\bimpl (\w+) \{', text)
    own = own and (own[1] or own[2])
    them = {n: own if ty == 'Self' else ty for n, ty in them.items()}
    return {n: [m for m in them if m != n and them[m] == them[n]] for n in them}

def is_alike(side, kind, name, is_const, old, new):
    """Whether a surviving mutant is of one of the kinds that mean the same as the original."""
    if side == 'text': return False
    if is_const:  # Its value is compared, so an operation or a cast that loses nothing has the same one in each mode.
        return kind in ('another mode', 'another cast') or kind == 'swapped operands' and is_a_product(old, new)
    if kind == 'another local read':  # `x = copy y; return x` against `return y`
        for m in re.finditer(r'\(Mir\.seq \(Mir\.assign (\d+) \(Mir\.operand \(Mir\.copy (\d+)\)\)\) (\(Mir\.seq \(Mir\.return \(Mir\.copy )\1(?=\)\))', old):
            if old[:m.start(3)] + m[3] + m[2] + old[m.end():] == new: return True
        return same_reads(*(tree(text[text.index('body = ') + len('body = '):-2]) for text in (old, new)))
    if kind != 'an exit from another block': return False
    body = lambda text: outermost(tree(text[text.index('body = ') + len('body = '):-2]), [])
    return body(old) == body(new)

def same_reads(old, new):
    """Whether the two bodies differ only in which of two locals is read where one is a copy of the other. `held` has a number
    for each local, which two share if one was last set to a copy of the other and neither was set since."""
    fresh = itertools.count()
    def number(held, local): return held.setdefault(local, next(fresh))
    def reads(x, y, held):
        if isinstance(x, str) or isinstance(y, str): return x == y
        if x[0] == y[0] == 'Mir.copy': return number(held, x[1]) == number(held, y[1])
        return len(x) == len(y) and all(reads(a, b, held) for a, b in zip(x, y))
    def set_in(x):
        if isinstance(x, str): return set()
        return ({x[1]} if x[0] in ('Mir.assign', 'Mir.call') else set()).union(*map(set_in, x))
    def forget(held, x):
        for local in set_in(x): held[local] = next(fresh)
    def body(x, y, held):
        while x != 'Mir.skip':
            if y == 'Mir.skip' or not statement(x[1], y[1], held): return False
            x, y = x[2], y[2]
        return y == 'Mir.skip'
    def statement(x, y, held):
        if x[0] != y[0]: return False
        if x[0] in ('Mir.assign', 'Mir.call'):
            if x[1] != y[1] or not reads(x[2:], y[2:], held): return False
            is_copy = x[0] == 'Mir.assign' and x[2][0] == 'Mir.operand' and x[2][1][0] == 'Mir.copy'
            held[x[1]] = number(held, x[2][1][1]) if is_copy else next(fresh)
            return True
        if x[0] in ('Mir.block', 'Mir.loop'):
            if x[0] == 'Mir.loop': forget(held, x)  # A later round starts with what the one before left.
            good = body(x[1], y[1], dict(held)); forget(held, x)
            return good
        if x[0] == 'Mir.cond':
            for local in set_in(x): number(held, local)
            good = reads(x[1], y[1], held) and all(body(a, b, dict(held)) for a, b in zip(x[2:], y[2:])); forget(held, x)
            return good
        return reads(x, y, held)
    # A local that wasn't set yet has a number of its own.
    return body(old, new, {str(k): next(fresh) for k in range(1000)})

def is_a_product(old, new):
    """Whether the two differ in the operands of one `mul`."""
    def at(x, y):
        if x == y: return True
        if isinstance(x, str) or isinstance(y, str) or len(x) != len(y): return False
        if x[0] == 'Mir.binary' and x[3:] == [y[4], y[3]]: return x[:3] == y[:3] and x[1][0] == 'Mir.mul'
        return all(at(a, b) for a, b in zip(x, y))
    return at(*(tree(text[text.index('body = ') + len('body = '):-2]) for text in (old, new)))

def outermost(x, ends, direct=True):
    """A body in which each `exit` leaves the outermost of the blocks that end where its own does. `ends` says of each block
    around, the innermost first, whether the one outside it ends with it. A block in an arm of a `cond` isn't `direct`, and
    counts as one that doesn't."""
    if isinstance(x, str): return x
    if x[0] == 'Mir.exit':
        k = int(x[1])
        while k < len(ends) and ends[k]: k += 1
        return ['Mir.exit', str(k)]
    # To leave a loop's frame is to go round again, as at the end of its body.
    if x[0] == 'Mir.loop': return [x[0], outermost(x[1], [False] + ends)]
    if x[0] == 'Mir.seq' and x[1][0] == 'Mir.block':
        return [x[0], ['Mir.block', outermost(x[1][1], [bool(ends) and direct and x[2] == 'Mir.skip'] + ends)], outermost(x[2], ends, direct)]
    if x[0] == 'Mir.seq': return [x[0], outermost(x[1], ends, direct), outermost(x[2], ends, direct)]
    if x[0] == 'Mir.cond': return x[:2] + [outermost(it, ends, False) for it in x[2:]]
    return x

def fields_of(term):
    text = conv(tree(term))
    at = text.index('body = ') + len('body = ')
    fields = dict((it[0], it[1]) for it in tree(term)[1:])
    kinds = lambda it: [conv(one).strip('()').split('Mir.')[-1] for one in elements(it)]
    return text, at, kinds(fields['parameters']), kinds(fields['variables']), conv(fields['result'])

MODULE = '''use RattleLanguage.Syntax as Mir
from Prim.Native.Nat use suc
from Rattle.base.specs.Text use Text
from RattleBodies.Item use shape_in
from RattleBodies.Program use
    Entries, Entry, Functions, check_entry, constant_by_mir, constant_by_text, eq_result, function_of, is_listed, stage_of
from RattleBodies.Report use Verdict, judged, not_an_item, same_so_far, validated
from RattleCrate.Crate use constant-mir, constants, functions, mir
use RattleCrate.Crate as Crate
from RattleCrate.Passes use checked
from RattleIntegers.Integer use negative, negsuc, pos
from RattleBodies.Operators use Cast
from RattleBodies.Source use Members, converting, intrinsic, item, one, two
from RattleCalls.Types use c_bool, c_int, c_isize, c_usize
from RattleLanguage.Syntax use
    BinaryOp, Function, FunctionId, Mode, UnaryOp, i128, i16, i32, i64, i8, u128, u16, u32, u64, u8
from RattleLanguage.Target use bits64
from RattleLanguage.Value use Value
from RattleValidate.Result use Result, ok
from native.Bool use eqb
from native.List use length
from std.Bool use cond, not, true, ◌&&◌
from std.List use List, [], ◌++◌, ◌∷◌
from std.Option use Option, none, some

-- The methods that the mutants' texts name, before the crate's own.
abbrev members : Members
members = MORE ++ Crate.members

abbrev without : FunctionId → List FunctionId → List FunctionId
without id [] = []
without id (own ∷ rest) = cond (eqb id own) rest (own ∷ without id rest)

abbrev with_mir : FunctionId → Function → Functions → Functions
with_mir id f [] = []
with_mir id f ((own, g) ∷ rest) = cond (eqb id own) ((id, f) ∷ rest) ((own, g) ∷ with_mir id f rest)

abbrev with_text : FunctionId → Text → Entries → Entries
with_text id text [] = []
with_text id text (e ∷ rest) =
    cond (eqb id e.number) (record { number = id; scope = e.scope; shape = shape_in text } ∷ rest) (e ∷ with_text id text rest)

-- The same, where the new text uses other names.
abbrev with_entry : Entry → Entries → Entries
with_entry new [] = []
with_entry new (e ∷ rest) = cond (eqb new.number e.number) (new ∷ rest) (e ∷ with_entry new rest)

abbrev verdict : Entries → Functions → FunctionId → Verdict
verdict fns code id =
    cond (check_entry bits64 members constants fns true (without id checked) (RattleBodies.Program.entry_of id fns) (function_of id code))
      validated
      (judged bits64 members constants fns code [ pos 0, pos 1, pos 2, pos 7, pos 100, pos 200, negative 1 ] id (suc (length checked))
        (stage_of bits64 members constants fns true (without id checked) (RattleBodies.Program.entry_of id fns) (function_of id code)))

abbrev same_value : Entries → Functions → FunctionId → Verdict
same_value all code id =
    let a = constant_by_text bits64 members all id in let b = constant_by_mir bits64 members code id in
    cond (eq_result bits64 members a b) validated (differs a b) where
  differs : Result Value → Result Value → Verdict
  differs (ok v) b = RattleBodies.Report.mismatch [] (ok v) b
  differs _ _ = not_an_item

'''

def main():
    crate, source, kernel, work = sys.argv[1:]
    library = Library(Crate(source), Kernel(kernel, crate))
    if crate != 'core': library.source.is_core = False
    names = [line[:-len(': validated')] for line in open(os.path.join(work, 'report.txt'), encoding='utf-8').read().split('\n') if line.endswith(': validated')]
    constants = {n[:-len(' (a constant)')] for n in names if n.endswith(' (a constant)')}
    names = [n.removesuffix(' (a constant)') for n in names]
    signatures = {str(library.number(n)): fields_of(library.term(n)[1])[2:5:2] for n in names if n not in constants}
    made = []  # (side, kind, name, the changed function or text)
    for name in names:
        text, at, parameters, variables, _ = fields_of(library.term(name)[1])
        seen = {text}
        for kind, new in of_mir(tree(text[at:-2]), parameters + variables, signatures):
            changed = text[:at] + shown(new) + ' }'
            if changed not in seen: seen.add(changed); made.append(('MIR', kind, name, changed))
        own = library.entry(name)[0][0]
        seen = {own}
        for kind, new in of_text(own, name in constants, parameters_of_text(own)):
            if new not in seen: seen.add(new); made.append(('text', kind, name, new))
    everything = len(made)
    if len(made) > MOST: made = random.Random(1).sample(made, MOST)
    print(f'{len(made)} of {everything} mutants of {len(names)} functions and constants', flush=True)
    parts = [[k for k in range(len(made)) if k % PARTS == j] for j in range(PARTS)]
    def judge(j):
        out, rows, more = [], [], {}
        for k in parts[j]:
            side, _, name, new = made[k]
            number = library.number(name)
            if side == 'MIR': out.append(f'abbrev m{k} : Function\nm{k} = {new}\n\n')
            else: out.append(f'abbrev m{k} : Text\nm{k} = {as_text(new.encode())}\n\n')
            code, text = 'constant-mir' if name in constants else 'mir', f'with_text {number} m{k}'
            if side == 'text':
                scope, _, methods = library.names_in(library.source.items[name], tokens(new))
                if (scope, methods) != library.entry(name)[0][1::2]:
                    text = f'with_entry (record {{ number = {number}; scope = {scope_text(scope)}; shape = shape_in m{k} }})'
                    more.update({(ty, short): library.number(to) for ty, short, to in methods})
            if side == 'MIR': code = f'(with_mir {number} m{k} {code})'
            if name in constants: rows.append(f'({k}, same_value ' + (f'({text} constants)' if side == 'text' else 'constants') + f' {code} {number})')
            else: rows.append(f'({k}, verdict ' + (f'({text} functions)' if side == 'text' else 'functions') + f' {code} {number})')
        out.append('abbrev pub all : List (FunctionId × Verdict)\nall = [\n    ' + ',\n    '.join(rows) + ' ]\n')
        head = MODULE.replace('MORE', members_text([(*it, n) for it, n in more.items()]))
        write(work, f'Mutants{j}', head + ''.join(out))
        done = antt(work, 'nf', '--step-limit', '1000000000', f'src/Mutants{j}.antt', 'all')
        if done.returncode: sys.exit(f'Mutants{j}: {done.stdout[:3000]}')
        return dict((int(m[1]), m[2]) for it in elements_of(plain(done.stdout)) for m in [re.fullmatch(r'\((\d+), (.*)\)', it)])
    write(work, 'Lib', ''.join(f'pub mod {it}\n' for it in ['Crate', 'Passes', *(f'Mutants{j}' for j in range(PARTS))]))
    first = antt(work, 'check', 'src/Passes.antt')  # so that the parts find the crate in the cache
    if first.returncode: sys.exit(first.stdout[-3000:])
    found = {}
    with ThreadPoolExecutor(PARTS) as pool:
        for it in pool.map(judge, range(PARTS)): found.update(it)
    if set(found) != set(range(len(made))): sys.exit(f'{len(found)} verdicts for {len(made)} mutants')
    kinds, survivors, alike = collections.defaultdict(collections.Counter), [], []
    for k, (side, kind, name, new) in enumerate(made):
        kinds[side, kind][found[k].split()[0]] += 1
        if found[k] == 'validated':
            old = fields_of(library.term(name)[1])[0] if side == 'MIR' else ''
            (alike if is_alike(side, kind, name, name in constants, old, new) else survivors).append((side, kind, name, new))
    planted = collections.defaultdict(list)  # for controls.py: the first two of each kind with arguments, of two functions
    for k, (side, kind, name, new) in enumerate(made):
        them = planted[f'{side}: {kind}']
        if found[k].startswith('mismatch') and name not in constants and len(them) < 2 and name not in [it[0] for it in them]:
            them.append((name, new, found[k]))
    with open(os.path.join(work, 'planted.json'), 'w', encoding='utf-8') as f: json.dump(planted, f, indent=1)
    for (side, kind), count in sorted(kinds.items()):
        unread = sum(count[it] for it in ('not_an_item', 'types_not_covered', 'text_not_covered', 'mir_not_covered'))
        print(f'{sum(count.values()):6}  {side}: {kind}: {count["mismatch"]} with arguments, {count["same_so_far"] + count["types_differ"]} by another tree, '
              f'{unread} not read, {count["validated"]} validated')
    with open(os.path.join(work, 'survivors.txt'), 'w', encoding='utf-8') as f:
        for side, kind, name, new in survivors + alike:
            f.write('alike: ' * ((side, kind, name, new) in alike) + f'{side}: {kind}: {name}: {new[new.index("body = "):] if side == "MIR" else new}\n')
    unread = sum(count[it] for count in kinds.values() for it in ('not_an_item', 'types_not_covered', 'text_not_covered', 'mir_not_covered'))
    refused = len(made) - len(survivors) - len(alike)
    print(f'{refused} of {len(made)} refused, {len(alike)} mean the same, {len(survivors)} survivors; {refused - unread} of the refused ones '
          f'by comparing the two sides, and {unread} as ill-typed or unreadable')
    sys.exit(1 if survivors else 0)

if __name__ == '__main__':
    main()
