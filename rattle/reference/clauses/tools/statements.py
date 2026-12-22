#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Reads the contract that the compiler gave AnTT for a function, from what `antt print` shows of a crate's contracts.

A library of the scripts beside it. It knows a fixed list of kernel forms and stops at any other one with Unknown,
which names it. So a statement is taken over whole, or not at all.
"""
import re
from collections import namedtuple

class Unknown(Exception):
    pass

TOKEN = re.compile(r'"[^"]*"|\(|\)|\[[^\]]*\]|[^\s()\[\]"]+')

def tree(text):
    stack = [[]]
    for token in TOKEN.findall(text):
        if token == '(':
            stack.append([])
        elif token == ')':
            done = stack.pop()
            stack[-1].append(done)
        else:
            stack[-1].append(token)
    if len(stack) != 1 or len(stack[0]) != 1:
        raise Unknown('unbalanced text')
    return stack[0][0]

PIECE = re.compile(r"^(Rattle-\w+-contracts)(?:-'\.piece'[\d_]+)?\.(.*)$")

class Contracts:
    """The contract definitions of one crate, by short name: `max2-ensures-as-written`."""
    def __init__(self, paths):
        self.types, self.bodies = {}, {}
        for path in paths:
            for line in open(path, encoding='utf-8'):
                m = re.match(r'"([^"]*)"(?: \{[^}]*\})? ([:=]) (.*)$', line)
                if m and (name := PIECE.match(m[1])):
                    into = self.types if m[2] == ':' else self.bodies
                    if into.setdefault(name[2], m[3]) != m[3]:
                        raise Unknown(f'two definitions of {name[2]}')

    def functions(self):
        return sorted(name[:-len('-total_if')] for name in self.bodies
                      if name.endswith('-total_if') and name[:-len('-total_if')] + '-ensures' in self.bodies)

def head(x):
    """A constant's name without its levels, or None."""
    if isinstance(x, list) and len(x) >= 2 and x[0] in ('def', 'data', 'record') and x[1][:1] == '"':
        return x[1].strip('"')
    return None

def spine(x):
    """The head and the arguments of nested applications. Every other form is a list with a word first."""
    arguments = []
    while isinstance(x, list) and len(x) == 2 and isinstance(x[0], list):
        arguments.insert(0, x[1])
        x = x[0]
    return x, arguments

def numeral(word):
    return sum(int(byte, 16) << 8 * k for k, byte in enumerate(word.strip('[]').split()))

SCALARS = {'Prim.Native.Nat.ℕ': 'ℕ', 'std.Bool.Bool': 'Bool', 'RattleGenerated.Prelude.⊤': '⊤'}
WRAPPERS = {
    'std.List.Defs.List': 'List', 'RattleGenerated.Logic.Types.Values.ListOf': 'List',
    'RattleOwnership.References.RefValue': 'RefValue', 'RattleOwnership.References.MutValue': 'MutValue',
}
SLICES = {'slice-RefSlice-Value': 'RefValue', 'slice-MutSlice-Value': 'MutValue'}
INFIX = {
    'Prim.Native.Nat.◌+◌': '+', 'Prim.Native.Nat.◌-◌': '-', 'Prim.Native.Nat.◌*◌': '*', 'Prim.Native.Nat.◌/◌': '/',
    'Prim.Native.Nat.◌%◌': '%', 'Prim.Native.Nat.◌^◌': '^', 'Prim.Native.Nat.◌<◌': '<', 'Prim.Native.Nat.◌≤◌': '≤',
    'RattleGenerated.Prelude.◌>◌': '>', 'RattleGenerated.Prelude.◌≥◌': '≥', 'std.Logic.◌⊎◌': '⊎',
}
PREFIX = {'Prim.Native.Nat.min': 'min', 'Prim.Native.Nat.max': 'max'}
PATHS = {'std.Path.◌≡◌': '◌≡◌', 'std.Logic.◌≢◌': '◌≢◌'}
CRATE = re.compile(r'^Rattle-\w+-crate-declarations\.(.*)$')

def type_text(x, known):
    if isinstance(x, str) and x in known:
        return known[x]
    function, arguments = spine(x)
    name = head(function)
    if not arguments and name in SCALARS:
        return SCALARS[name]
    if len(arguments) == 1 and name in WRAPPERS:
        return f'{WRAPPERS[name]} ({type_text(arguments[0], known)})'
    if name and (own := CRATE.match(name)):
        if len(arguments) == 1 and own[1] in SLICES:
            return f'{SLICES[own[1]]} (List ({type_text(arguments[0], known)}))'
        if not arguments and own[1] == 'str-RefStr-Value':
            return 'RefValue (List ℕ)'
    raise Unknown(f'type {name or (x if isinstance(x, str) else x[0])}')

def term_text(x, known):
    """AnTT source for a statement or a value in it, with every operation in parentheses."""
    if isinstance(x, str):
        name = x.split('@')[0]
        if x in known or name in known and x == name + '@0':
            return known[name]
        raise Unknown('variable not bound by the function')
    if x[0] == 'lit' and x[1] == 'nat':
        return f'{numeral(x[2])}'
    if x[0] == 'con' and x[1] == '"std.Bool.Bool"' and len(x) == 4:
        return {'"std.Bool.true"': 'true', '"std.Bool.false"': 'false'}[x[3]]
    if x[0] == '.' and len(x) == 3 and x[2] in ('now', 'old', 'new'):
        return f'({term_text(x[1], known)}).{x[2]}'
    if x[0] == 'Sg':
        if [part[0] for part in x[1:]] != [str(k) for k in range(len(x) - 1)]:
            raise Unknown('a labeled product inside a clause')
        return '(' + ' × '.join(term_text(part[1], known) for part in x[1:]) + ')'
    if x[0] == 'Pi' and x[1] == '_' and '_@0' not in str(x[3]):
        return f'({term_text(x[2], known)} → {term_text(x[3], known)})'
    function, arguments = spine(x)
    name = head(function)
    if name in INFIX and len(arguments) == 2:
        return f'({term_text(arguments[0], known)} {INFIX[name]} {term_text(arguments[1], known)})'
    if name in PREFIX and len(arguments) == 2:
        return f'({PREFIX[name]} ({term_text(arguments[0], known)}) ({term_text(arguments[1], known)}))'
    if name == 'native.List.length' and len(arguments) == 2:
        return f'(length {{A = {type_text(arguments[0], known)}}} ({term_text(arguments[1], known)}))'
    if name in PATHS and len(arguments) == 3:
        left, right = (term_text(it, known) for it in arguments[1:])
        return f'({PATHS[name]} {{A = {type_text(arguments[0], known)}}} ({left}) ({right}))'
    if name == 'RattleGenerated.Prelude.⊤' and not arguments:
        return '⊤'
    if x[0] == '⊥' or name and name.endswith('.⊥'):
        return '⊥'
    raise Unknown(f'term {name or x[0]}')

IGNORED = ('this_target', 'these-ghosts', 'this-call')

# binders: (name, type) without the three that no clause here may name. ends, panics: text of a type.
Statement = namedtuple('Statement', 'name binders result requires ensures ends panics')

def mentions(x, name):
    return x.split('@')[0] == name if isinstance(x, str) else any(mentions(it, name) for it in x)

def definition(contracts, name):
    """(binders, body) of a definition. What is before `this_target` is `NAME.@abbrev`'s."""
    body = contracts.bodies.get(name)
    if body is None:
        raise Unknown(f'no definition {name}')
    body, ty = tree(body), tree(contracts.types[name])
    names = []
    while body[0] == 'lam':
        names.append(body[1])
        body = body[2]
    function, arguments = spine(body)
    own = head(function)
    if own and names == ['this_target'] and not arguments and PIECE.match(own) and PIECE.match(own)[2] == name + '.@abbrev':
        return definition(contracts, name + '.@abbrev')
    types = []
    for binder in names:
        if ty[0] != 'Pi':
            raise Unknown('a definition with more binders than its type')
        types.append(ty[2])
        ty = ty[3]
    return list(zip(names, types)), body

def without_self(body):
    """`let Self : Type 0 = T in ..`, which every method has, where nothing uses it."""
    while body[0] == 'let' and body[1] == 'Self':
        if mentions(body[4], 'Self'):
            raise Unknown('Self in a clause')
        body = body[4]
    return body

def bound(binders):
    """The binders that count, each with its type as AnTT source. A type parameter's is `Type 0`."""
    known, kept = {}, []
    for name, ty in binders:
        if name in IGNORED:
            continue
        if name in known or not re.fullmatch(r'[A-Za-z_][\w-]*', name) or name == 'unnamed-variable':
            raise Unknown('a binder with no name of its own')
        text = 'Type 0' if ty == ['Type', '0'] else type_text(ty, known)
        known[name] = name
        kept.append((name, text))
    return kept, known

def cites(x, name, binders):
    """Whether x is the definition `name` at the function's own binders, in order."""
    function, arguments = spine(x)
    own = head(function)
    own = own and PIECE.match(own)
    return own and own[2] in (name, name + '.@abbrev') and \
        [it if isinstance(it, str) else None for it in arguments] == [it for it, _ in binders]

def clause(contracts, name, wanted):
    binders, body = definition(contracts, name)
    kept, known = bound(binders)
    if kept != wanted:
        raise Unknown(f'other binders in {name}')
    return term_text(without_self(body), known)

def clauses(contracts, function, keyword):
    """[(name, statement)] of a keyword, and the binders."""
    binders, body = definition(contracts, f'{function}-{keyword}')
    kept, _ = bound(binders)
    if head(body) == 'RattleOwnership.Formula.Forms.Trivial':
        return [], kept
    lifted, arguments = spine(body)
    written = f'{function}-{keyword}-as-written'
    if head(lifted) != 'RattleOwnership.Formula.Binders.Raised' or len(arguments) != 1 or \
            not cites(arguments[0], written, binders):
        raise Unknown(f'{keyword} that is not its clauses, raised')
    inner, whole = definition(contracts, written)
    if inner != binders and [n for n, _ in inner] != [n for n, _ in binders]:
        raise Unknown(f'other binders in {written}')
    whole = without_self(whole)
    if whole[0] == 'Sg' and whole[1][0] != '0':
        parts = []
        for label, part in whole[1:]:
            if not cites(part, f'{function}-{keyword}-{label}', inner):
                raise Unknown(f'field {label} that is not its clause')
            parts.append((label, clause(contracts, f'{function}-{keyword}-{label}', kept)))
        return parts, kept
    return [('', clause(contracts, written, kept))], kept

def limit(contracts, function, keyword, wanted):
    binders, body = definition(contracts, f'{function}-{keyword}')
    kept, _ = bound(binders)
    if kept != wanted:
        raise Unknown(f'other binders in {keyword}')
    by_mark, none = {'total_if': ('AllOf', 'Never'), 'panics_only_if': ('AnyOf', 'Trivial')}[keyword]
    if head(body) == f'RattleOwnership.Formula.Forms.{none}':
        return f'{none} {{0}}'
    applied, arguments = spine(body)
    name = head(applied)
    if name == f'RattleGenerated.Logic.Claims.{by_mark}' and len(arguments) == 1:
        if head(spine(arguments[0])[0]) != 'RattleGenerated.Logic.nil':
            raise Unknown('the ends of a bound\'s methods')
        return f'{by_mark} []'
    if name == 'RattleOwnership.Formula.Binders.Raised' and len(arguments) == 1 and \
            cites(arguments[0], f'{function}-{keyword}-as-written', binders):
        return clause(contracts, f'{function}-{keyword}-as-written', wanted)
    raise Unknown(f'{keyword} {name or body[0]}')

def statement(contracts, function):
    requires, inputs = clauses(contracts, function, 'requires')
    ensures, outputs = clauses(contracts, function, 'ensures')
    if outputs[:-1] != inputs or outputs[-1][0] != 'result':
        raise Unknown('an ensures with other binders')
    return Statement(function, inputs, outputs[-1][1], requires, ensures,
                     limit(contracts, function, 'total_if', inputs),
                     limit(contracts, function, 'panics_only_if', inputs))
