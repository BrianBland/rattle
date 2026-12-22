#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Reads the contract that the compiler gave AnTT for a function, from what `antt print` shows of a crate's contracts.

A library of the scripts beside it. It knows a fixed list of kernel forms and stops at any other one with Unknown,
which names it. So a statement is taken over whole, or not at all.
"""
import os, re
from collections import namedtuple
from unfold import Stuck, Unfolding, text_of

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
        self.types, self.bodies, self.of_traits = {}, {}, {}  # and the trait's method of each that `adopt` has changed
        for path in paths:
            for line in open(path, encoding='utf-8'):
                m = re.match(r'"([^"]*)"(?: \{[^}]*\})? ([:=]) (.*)$', line)
                if m and (name := PIECE.match(m[1])):
                    into = self.types if m[2] == ':' else self.bodies
                    if into.setdefault(name[2], m[3]) != m[3]:
                        raise Unknown(f'two definitions of {name[2]}')

    def adopt(self, function):
        """Gives a trait's method in an `impl` the trait's clauses, as tools/unfold.py works them out. True if it is one."""
        if not hasattr(self, 'starts'):
            self.starts = {}
            for name in self.bodies:
                if m := re.match(r'(.*-(?:requires|ensures|total_if|panics_only_if)-)[\w-]+(?:\.@abbrev)?$', name):
                    for k in re.finditer(r'-(?:requires|ensures|total_if|panics_only_if)-', name):
                        self.starts.setdefault(name[:k.end()], set()).add(name.removesuffix('.@abbrev'))
        short = lambda name: (m := PIECE.match(name)) and m[2]
        unfolding = Unfolding(lambda it: tree(self.bodies[it]), lambda it: tree(self.types[it]), short)
        try:
            if not unfolding.of_trait(function):
                return False
            found = unfolding.unfolded(function, lambda start: sorted(self.starts.get(start, ())))
        except (Stuck, KeyError) as stuck:
            raise Unknown(f'a trait\'s clause that stays as it is: {stuck}')
        self.of_traits[function] = unfolding.of_trait(function)
        for name, (body, ty) in found.items():
            self.bodies.pop(name + '.@abbrev', None)
            self.bodies[name], self.types[name] = text_of(body), text_of(ty)
        return True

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

WORD = [['def', '"RattleSpecs.ThisTarget.usize_bits"'], 'this_target']

def without_macros(x, given=()):
    """The term with the macro's variables (`let $at = At32 in …`) replaced by what they stand for, and with the target's
    word width as the variable `usize_bits`."""
    if isinstance(x, str):
        name, _, at = x.partition('@')
        if name.startswith('$') and at not in ('', '0'):
            raise Unknown(f'{x}, which is not the nearest of its name')
        return dict(given).get(name, x) if name.startswith('$') else x
    if x == WORD:
        return 'usize_bits'
    if x[:1] == ['let'] and x[1].startswith('$'):
        return without_macros(x[4], [*given, (x[1], without_macros(x[3], given))])
    return [without_macros(it, given) for it in x]

SCALARS = {'RattleIntegers.Integer.ℤ': 'ℤ', 'Prim.Native.Nat.ℕ': 'ℕ', 'std.Bool.Bool': 'Bool', 'RattleGenerated.Prelude.⊤': '⊤'}
WRAPPERS = {
    'std.List.Defs.List': 'List', 'RattleGenerated.Logic.Types.Values.ListOf': 'List',
    'RattleOwnership.References.RefValue': 'RefValue', 'RattleOwnership.References.MutValue': 'MutValue',
}
ONE_FIELD = {'num-wrappers-Wrapping-Value': 'Wrapping', 'num-wrappers-Saturating-Value': 'Saturating'}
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
    if name == 'RattleGenerated.Logic.Types.Values.TupleOf' and len(arguments) == 1:
        return f'TupleOf ({types_text(arguments[0], known)})'
    if name and (own := CRATE.match(name)):
        if len(arguments) == 1 and own[1] in SLICES:
            return f'{SLICES[own[1]]} (List ({type_text(arguments[0], known)}))'
        if len(arguments) == 1 and own[1] in ONE_FIELD:
            return f'{ONE_FIELD[own[1]]} ({type_text(arguments[0], known)})'
        if len(arguments) == 1 and own[1] == 'option-Option-Value':
            return f'Option ({type_text(arguments[0], known)})'
        if len(arguments) == 2 and own[1] == 'num-nonzero-NonZero-Value':
            return type_text(arguments[0], known)
        if not arguments and own[1] == 'str-RefStr-Value':
            return 'RefValue (List ℕ)'
    raise Unknown(f'type {name or (x if isinstance(x, str) else x[0])}')

def types_text(x, known):
    """The list of types that a tuple has."""
    function, arguments = spine(x)
    if head(function) == 'RattleGenerated.Logic.cons' and len(arguments) == 3:
        return f'cons ({type_text(arguments[1], known)}) ({types_text(arguments[2], known)})'
    if head(function) == 'RattleGenerated.Logic.nil':
        return 'nil'
    raise Unknown('a tuple')

class Row:
    """A row of src/Operations.antt: its number, and the sorts of what it takes and gives if they are fixed."""
    def __init__(self, number, takes, gives):
        self.number, self.takes, self.gives = number, takes, gives

ALIASES = {'Int.magnitude': 'magnitude', 'Int.negated': 'neg_ℤ', 'Int.is_below': 'ltb_ℤ'}

def rows():
    """The two tables, by what each row means."""
    found = []
    text = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '../src/Operations.antt'), encoding='utf-8').read()
    for table in ('operations', 'relations'):
        body = re.search(rf'^{table} = \[\n(.*?)^\]$', text, re.M | re.S)[1]
        entries = re.findall(r'^  (fixed|holding) \[ .*? \] \[ (.*?) \] (.*?)λ T v\. (.*),$|^  record \{\n    written = \[ "([^"]*)" \]', body, re.M)
        them = {}
        for number, (_, takes, gives, means, written) in enumerate(entries):
            name = written.split('.')[-1] if written else \
                f'◌{means.split()[1]}◌' if means.startswith('v.') else means.split()[0]
            if written:
                them['Int.' + name if name == 'SomeIf' else name] = Row(number, None, None)
            else:
                them[ALIASES.get(name, name)] = Row(number, [it.strip('() ') for it in takes.split(',')], gives.strip().strip('()'))
        found.append(them)
    return found

OPERATIONS, RELATIONS = rows()
AT = {'Int.At8': 'w8', 'Int.At16': 'w16', 'Int.At32': 'w32', 'Int.At64': 'w64', 'Int.At128': 'w128', 'Int.AtWord': 'word'}
SPECS = re.compile(r'^Rattle-core-specs\.Numbers\.(.*)$')

def short(name):
    """How the tables name a constant of the kernel, or None."""
    if m := SPECS.match(name or ''):
        return m[1].replace('Int.Widths.', 'Widths.').replace('Int.Operators.', 'Operators.')
    if m := re.match(r'^(?:RattleIntegers\.Integer|native\.Bool)\.(.*)$', name or ''):
        return m[1]
    return None

INTEGERS = ('"RattleIntegers.Integer.pos"', '"RattleIntegers.Integer.negsuc"')
OPTIONS = ('"std.Option.some"', '"std.Option.none"')

def outside(name, known):
    """A name that AnTT has to look up outside the function, unless a binder hides it."""
    if name.split('.')[0] in known:
        raise Unknown(f'a binder named {name}')
    return name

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
    if x[0] == 'con' and x[3] in INTEGERS + OPTIONS[:1] and len(x) == 5:
        return f'({outside(x[3].strip(chr(34)).split(".")[-1], known)} ({term_text(x[4], known)}))'
    if x[0] == 'con' and x[3] == OPTIONS[1] and len(x) == 4:
        return outside('none', known)
    if x[0] == 'let' and re.fullmatch(r'[a-z_]\w*', x[1]) and x[1] not in known:
        type_text(x[2], known)
        return f'(let {x[1]} = {term_text(x[3], known)} in {term_text(x[4], {**known, x[1]: x[1]})})'
    if x[0] == '.' and len(x) == 3 and x[2] in ('now', 'old', 'new', '0', '1', 'field-0'):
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
    if name == 'Prim.¬◌' and len(arguments) == 1:
        return f'(¬ {term_text(arguments[0], known)})'
    own = short(name)
    if own:
        outside(own, known)
    if own in AT and len(arguments) == 2 and arguments[0] == 'usize_bits' and arguments[1][0] == 'lam' and arguments[1][1] not in known:
        bits = arguments[1][1]
        return f'({own} usize_bits λ {bits}. {term_text(arguments[1][2], {**known, bits: bits, "usize_bits": "usize_bits"})})'
    if own == 'Int.SomeIf' and len(arguments) == 4:
        return f'({own} {{A = {type_text(arguments[0], known)}}} ' + ' '.join(f'({term_text(it, known)})' for it in arguments[1:]) + ')'
    row = own and (OPERATIONS.get(own) or RELATIONS.get(own))
    if row and row.takes and len(arguments) == len(row.takes):
        if own[0] == '◌':
            return f'({term_text(arguments[0], known)} {own[1:-1]} {term_text(arguments[1], known)})'
        return f'({own} ' + ' '.join(f'({term_text(it, known)})' for it in arguments) + ')'
    if name in PREFIX and len(arguments) == 2:
        return f'({outside(PREFIX[name], known)} ({term_text(arguments[0], known)}) ({term_text(arguments[1], known)}))'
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
    body, ty = without_macros(tree(body)), without_macros(tree(contracts.types[name]))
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
        if name in known or name == 'usize_bits' or not re.fullmatch(r'[A-Za-z_][\w-]*', name) or name == 'unnamed-variable':
            raise Unknown('a binder with no name of its own')
        text = 'Type 0' if ty == ['Type', '0'] else type_text(ty, known)
        known[name] = name
        kept.append((name, text))
    known['usize_bits'] = 'usize_bits'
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
    ends, panics = limit(contracts, function, 'total_if', inputs), limit(contracts, function, 'panics_only_if', inputs)
    said = ' '.join([it for _, it in requires + ensures] + [ends, panics])
    if re.search(r'(?<![\w-])usize_bits(?![\w-])', said):
        inputs = [('usize_bits', 'ℕ')] + inputs
    return Statement(function, inputs, outputs[-1][1], requires, ensures, ends, panics)

# The same as a `Contract` of src/Syntax.antt. Not trusted: what is written here is claimed equal to the `Statement`.

DEEP = {
    'Prim.Native.Nat.◌+◌': 'plus', 'Prim.Native.Nat.◌-◌': 'minus', 'Prim.Native.Nat.◌*◌': 'times',
    'Prim.Native.Nat.◌/◌': 'over', 'Prim.Native.Nat.◌%◌': 'rest', 'Prim.Native.Nat.◌^◌': 'power',
    'Prim.Native.Nat.min': 'least', 'Prim.Native.Nat.max': 'greatest', 'Prim.Native.Nat.◌<◌': 'less',
    'Prim.Native.Nat.◌≤◌': 'at_most', 'RattleGenerated.Prelude.◌>◌': 'greater',
    'RattleGenerated.Prelude.◌≥◌': 'at_least', 'std.Logic.◌⊎◌': 'either',
}
PRODUCTS = {2: 'both', 3: 'three', 4: 'four'}

def sort_text(text, parameters):
    """The sort of a type that `type_text` wrote."""
    def go(x):
        while isinstance(x, list) and len(x) == 1:
            x = x[0]
        if isinstance(x, str):
            return {'ℕ': 'nat', 'ℤ': 'integer', 'Bool': 'bool', '⊤': 'unit'}.get(x) or f'parameter {parameters.index(x)}'
        if x[0] == 'TupleOf':
            them = []
            x = x[1]
            while x[0] == 'cons':
                them.append(go(x[1]))
                x = x[2]
            if len(them) != 2:
                raise Unknown('a tuple of more than two')
            return f'pair ({them[0]}) ({them[1]})'
        return f'{({"List": "list", "RefValue": "shared", "MutValue": "unique", "Option": "option", "Wrapping": "wrapping", "Saturating": "saturating"})[x[0]]} ({go(x[1])})'
    return go(tree('(' + text + ')'))

class Deep:
    """Writes a `Term` or a `Clause` for what `term_text` can read. `env` has the binders, the innermost first, with sorts."""
    def __init__(self, known, parameters):
        self.known, self.parameters = known, parameters

    def sort(self, x):
        return sort_text(type_text(x, self.known), self.parameters)

    def sort_of(self, x, env):
        """The sort of a term, or None if its place has to say."""
        if isinstance(x, str):
            return 'nat' if x == 'usize_bits' else dict(reversed(env)).get(x.split('@')[0])
        if x[0] == 'lit':
            return 'nat'
        if x[0] == 'con':
            if x[3] in INTEGERS:
                return 'integer'
            if x[3] in OPTIONS:
                inner = self.sort_of(x[4], env) if len(x) == 5 else None
                return inner and f'option ({inner})'
            return 'bool'
        if x[0] == '.':
            of = self.sort_of(x[1], env)
            parts = tree('(' + of + ')') if of else None
            show = lambda it: it if isinstance(it, str) else ' '.join(i if isinstance(i, str) else '(' + show(i) + ')' for i in it)
            return parts and show(parts[1 + (x[2] == '1')])
        own = short(head(spine(x)[0]))
        return OPERATIONS[own].gives if own in OPERATIONS and OPERATIONS[own].gives else 'nat'

    def text(self, x, env, wanted=None):
        go = lambda it, wanted=None: f'({self.text(it, env, wanted)})'
        if isinstance(x, str):
            name = x.split('@')[0]
            if name == 'usize_bits':
                return 'word_bits'
            k = [it for it, _ in env].index(name)
            return 'variable ' + ('(next ' * k + 'here' + ')' * k if k else 'here')
        if x[0] == 'lit':
            return f'number {numeral(x[2])}'
        if x[0] == 'con' and x[3] in INTEGERS:
            return f'called {OPERATIONS[x[3].strip(chr(34)).split(".")[-1]].number} unit (and_term {go(x[4])} no_terms)'
        if x[0] == 'con' and x[3] in OPTIONS:
            inner = wanted[len('option '):].strip() if wanted and wanted.startswith('option ') else \
                self.sort_of(x[4], env) if len(x) == 5 else None
            if not inner:
                raise Unknown('an option of no known sort')
            inner = inner if inner.startswith('(') else f'({inner})'
            return f'none_of {inner}' if len(x) == 4 else f'called {OPERATIONS["Some"].number} {inner} (and_term {go(x[4])} no_terms)'
        if x[0] == 'con':
            return 'truth true' if x[3] == '"std.Bool.true"' else 'truth false'
        if x[0] == 'let':
            sort = self.sort(x[2])
            return f'where_is ({sort}) {go(x[3], sort)} ({self.text(x[4], [(x[1], sort)] + env)})'
        if x[0] == '.':
            if x[2] == 'field-0':
                return f'in_{tree("(" + (self.sort_of(x[1], env) or "unknown") + ")")[0]} {go(x[1])}'
            return f'{({"0": "first", "1": "second"}).get(x[2], x[2])}_of {go(x[1])}'
        if x[0] == 'Sg':
            if len(x) - 1 not in PRODUCTS:
                raise Unknown('a product of more than four')
            return PRODUCTS[len(x) - 1] + ''.join(f' {go(part[1])}' for part in x[1:])
        if x[0] == 'Pi':
            return f'implies {go(x[2])} {go(x[3])}'
        function, arguments = spine(x)
        name = head(function)
        if name in DEEP and len(arguments) == 2:
            return f'{DEEP[name]} {go(arguments[0])} {go(arguments[1])}'
        if name == 'native.List.length':
            return f'length_of {go(arguments[1])}'
        if name in PATHS:
            sort = self.sort(arguments[0])
            return f'{"equal" if PATHS[name] == "◌≡◌" else "differ"} ({sort}) {go(arguments[1], sort)} {go(arguments[2], sort)}'
        if name == 'RattleGenerated.Prelude.⊤':
            return 'always'
        if name == 'Prim.¬◌':
            return f'fails {go(arguments[0])}'
        if x[0] == '⊥' or name and name.endswith('.⊥'):
            return 'never'
        own = short(name)
        if own in AT:
            return f'at_bits {AT[own]} ({self.text(arguments[1][2], [(arguments[1][1], "nat")] + env)})'
        if own == 'Int.SomeIf':
            sort = self.sort(arguments[0])
            return (f'stated {RELATIONS[own].number} ({sort}) (and_value {go(arguments[1], f"option ({sort})")} (and_clause {go(arguments[2])} '
                    f'(and_value {go(arguments[3], sort)} no_more)))')
        if own in OPERATIONS:
            row = OPERATIONS[own]
            return f'called {row.number} unit ' + ''.join(f'(and_term {go(it, s)} ' for it, s in zip(arguments, row.takes)) + 'no_terms' + ')' * len(arguments)
        if own in RELATIONS:
            row = RELATIONS[own]
            return f'stated {row.number} unit ' + ''.join(
                f'(and_clause {go(it)} ' if s == 'clause' else f'(and_value {go(it, s.removeprefix("of ").strip("()"))} '
                for it, s in zip(arguments, row.takes)) + 'no_more' + ')' * len(arguments)
        raise Unknown(f'term {name or x[0]}')

def deep_clause(contracts, name):
    binders, body = definition(contracts, name)
    kept, known = bound(binders)
    parameters = [it for it, text in kept if text == 'Type 0']
    values = [(it, sort_text(text, parameters)) for it, text in kept if text != 'Type 0']
    if values[-1:] and values[-1][0] == 'result':
        values = values[-1:] + values[:-1]
    return Deep(known, parameters).text(without_self(body), values)

def deep_contract(contracts, it):
    """(the sorts of the binders, the sort of the result, the `Contract`) of a function that `statement` has read."""
    parameters = [name for name, text in it.binders if text == 'Type 0']
    sorts = [sort_text(text, parameters) for name, text in it.binders if text != 'Type 0' and name != 'usize_bits']
    def named(keyword, parts):
        return '[ ' + ', '.join(
            'record { name = "%s"; states = %s }' % (label, deep_clause(contracts, f'{it.name}-{keyword}-{label or "as-written"}'))
            for label, _ in parts) + ' ]' if parts else '[]'
    def marked(keyword, text):
        if text.startswith(('Never', 'Trivial')):
            return 'unsaid'
        if text.endswith('Of []'):
            return 'by_mark'
        return f'by_clause ({deep_clause(contracts, f"{it.name}-{keyword}-as-written")})'
    contract = (f'record {{ requires = {named("requires", it.requires)}; ensures = {named("ensures", it.ensures)}; '
                f'ends = {marked("total_if", it.ends)}; panics = {marked("panics_only_if", it.panics)} }}')
    return ('[ ' + ', '.join(sorts) + ' ]' if sorts else '[]'), sort_text(it.result, parameters), contract
