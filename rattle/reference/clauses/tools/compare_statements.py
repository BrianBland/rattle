#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""usage: compare_statements.py MINE.txt MODULE KERNEL.txt...

Compares each `Statement` of MODULE, as `antt print` shows the checked module, with the compiler's terms. Both are
trees of the kernel, and nothing here knows what an operator means: the same constants have to stand in the same
places. It shares only the reading of parentheses, and rewrite 8, with the script that wrote the module. These rewrites are
made on the compiler's side, and no others:

1. The binders `this_target`, `these-ghosts` and `this-call`, and a method's `let Self`, go away. Each has to be unused.
2. A level variable is 0. A definition's `.@abbrev` stands for it, and the definition has to be just that one under
   `this_target`.
3. `NAME-ensures` has to lift `NAME-ensures-as-written` at its own binders. Each labeled field of that has to cite
   `NAME-ensures-LABEL` at the same binders, and becomes the pair of the label and that definition's body.
4. The empty list of a mark (`AllOf []`, `AnyOf []`) is the logic's in one and the library's in the other.
5. The names that the compiler has for a list, a slice, a string's reference, an `Option` and a `NonZero` are written out.
   `Wrapping` and `Saturating` are the records of src/Sorts.antt. tools/names_test.py compares its definitions with that.
6. A macro's variable, `let $at = At32 in …`, is replaced by the closed definition that it stands for.
7. The target's `usize_bits` is the statement's first argument, if it has one of that name.
8. A trait's method in an `impl` has what tools/unfold.py makes of the trait's definitions and the members of the `impl`. That
   is trusted too. What the compiler has for the `impl` itself has to be the trait's definitions at one list of arguments.
9. Core's own `specs` have the name of the library here that is made of links to its files, `ClausesCore`.

A line of the compiler's terms that no statement uses is a difference too, but for the members of an `impl` whose trait has a
method without a clause.

Bodies and the types of binders are compared. The type that the kernel gives a definition as a whole isn't: a body has one
type up to conversion, and `antt print` shows the terms of a library that the kernel has admitted.

Exit status 0 if all are the same, and otherwise 1.
"""
import os, re, sys
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.setrecursionlimit(10000)
from statements import tree
from unfold import Stuck, Unfolding, text_of as shown

class Different(Exception):
    pass

def need(it, why):
    if not it:
        raise Different(why)

UNUSED = ('this_target', 'these-ghosts', 'this-call')
THIS_TARGET = '(record "RattleSpecs.ThisTarget.ThisTarget")'
NAT = ['data', '"Prim.Native.Nat.ℕ"']
LIST = lambda ty: [['data', '"std.List.Defs.List"', '0'], ty]
ONE_FIELD = {f'"Rattle-core-crate-declarations.num-wrappers-{it}-Value"': f'"RattleClauses.Sorts.{it}"' for it in ('Wrapping', 'Saturating')}
OPTION = lambda ty: [['data', '"std.Option.Option"', '0'], ty]
REF = lambda kind, ty: [['record', f'"RattleOwnership.References.{kind}Value"'], ty]

WORD = [['def', '"RattleSpecs.ThisTarget.usize_bits"'], 'this_target']

def without_macros(x, given):
    """Rewrites 6 and 7."""
    if isinstance(x, str):
        name, _, at = x.partition('@')
        need(not name.startswith('$') or at in ('', '0'), f'{x}, which is not the nearest of its name')
        need(not name.startswith('$') or name in given, f'{x}, which nothing binds')
        return given.get(name, x)
    if x == WORD:
        return 'usize_bits'
    if x[0] == 'let' and isinstance(x[1], str) and x[1].startswith('$'):
        value = x[3]
        need(value[0] == 'def' and len(value) in (2, 3) and value[2:] in ([], ['𝓁'], ['0']), f'{x[1]} is no definition')
        return without_macros(x[4], {**given, x[1]: value})
    return [without_macros(it, given) for it in x]

def plain(x):
    """Rewrites 2, 5 and 9."""
    if isinstance(x, str):
        return x.replace('"Rattle-core-specs.', '"ClausesCore.', 1)
    x = [plain(it) for it in x]
    if len(x) == 2 and isinstance(x[0], list) and x[0][0] == 'def':
        if x[0][1] == '"RattleGenerated.Logic.Types.Values.ListOf"':
            return LIST(x[1])
        if x[0][1] == '"Rattle-core-crate-declarations.slice-RefSlice-Value"':
            return REF('Ref', LIST(x[1]))
        if x[0][1] == '"Rattle-core-crate-declarations.slice-MutSlice-Value"':
            return REF('Mut', LIST(x[1]))
        if x[0][1] == '"Rattle-core-crate-declarations.option-Option-Value"':
            return OPTION(x[1])
        if x[0][1] in ONE_FIELD:
            return [['record', ONE_FIELD[x[0][1]]], x[1]]
    if len(x) == 2 and isinstance(x[0], list) and len(x[0]) == 2 and x[0][0] == ['def', '"Rattle-core-crate-declarations.num-nonzero-NonZero-Value"']:
        return x[0][1]
    if x[0] == 'def' and x[1] == '"Rattle-core-crate-declarations.str-RefStr-Value"':
        return REF('Ref', LIST(NAT))
    if x == ['def', '"RattleGenerated.Logic.nil"', '𝓁', '+', '1']:
        return x
    if x[0] in ('def', 'data', 'record') and '𝓁' in x[2:]:
        need(x[2:] in (['𝓁'], ['0', '𝓁'], ['𝓁', '𝓁']), f'levels {x[2:]}')
        return x[:2] + ['0' if it == '𝓁' else it for it in x[2:]]
    return x

def uses(x, name):
    return x == name or x.startswith(name + '@') if isinstance(x, str) else any(uses(it, name) for it in x)

def without_unused(ty):
    """A function type without the binders that go away, of which each has its own check. The type of one may name another."""
    if ty[0] != 'Pi':
        return ty
    later = without_unused(ty[3])
    return later if ty[1] in UNUSED and not uses(later, ty[1]) else [*ty[:3], later]

class Theirs:
    def __init__(self, paths):
        self.lines, self.full, self.used, self.starts = {}, {}, set(), {}
        for path in paths:
            for line in open(path, encoding='utf-8'):
                m = re.match(r'"(Rattle-\w+-contracts(?:-\'\.piece\'[\d_]+)?)\.([^"]*)"(?: \{[^}]*\})? ([:=]) (.*)$', line)
                need(m, f'a line of {path} that is no definition')
                key = (m[2], m[3])
                need(self.lines.setdefault(key, m[4]) == m[4], f'two of {key}')
                need(self.full.setdefault(m[2], m[1]) == m[1], f'two modules with {m[2]}')

    def adopt(self, function):
        """Rewrite 8. Each definition of the trait and of the `impl` that it looks at counts as used."""
        def look(sign):
            def go(name):
                need((name, sign) in self.lines, f'the compiler has no {name}')
                self.used.add(name)
                return tree(self.lines[name, sign])
            return go
        def short(name):
            m = re.match(r"Rattle-\w+-contracts(?:-'\.piece'[\d_]+)?\.(.*)$", name)
            return m and m[1] if m and f'{self.full.get(m[1])}.{m[1]}' == name else None
        unfolding = Unfolding(look('='), look(':'), short)
        method = unfolding.of_trait(function)
        if not method:
            return
        if not self.starts:
            for name, sign in self.lines:
                for m in re.finditer(r'-(?:requires|ensures|total_if|panics_only_if)-', name):
                    self.starts.setdefault(name[:m.end()], set()).add(name.removesuffix('.@abbrev'))
        found = unfolding.unfolded(function, lambda start: sorted(self.starts.get(start, ())))
        for name, (body, ty) in found.items():
            of = method + name[len(function):]
            self.full[name] = self.full[of] if of in self.full else self.full[name]
            self.lines.pop((name + '.@abbrev', '='), None), self.lines.pop((name + '.@abbrev', ':'), None)
            self.lines[name, '='], self.lines[name, ':'] = shown(body), shown(ty)

    def body(self, name):
        """[(binder, type)] and the body, with rewrites 1, 2 and 5."""
        need((name, '=') in self.lines and (name, ':') in self.lines, f'the compiler has no {name}')
        self.used.add(name)
        short = name + '.@abbrev'
        if (short, '=') in self.lines:
            self.used.add(short)
            need(self.lines[name, '='] == f'(lam this_target (def "{self.full[short]}.{short}" 𝓁))'
                 and self.lines[name, ':'] == f'(Pi this_target {THIS_TARGET} {self.lines[short, ":"]})',
                 f'{name} is not its .@abbrev under this_target')
            name = short
        body, ty = (plain(without_macros(tree(self.lines[name, sign]), {})) for sign in '=:')
        binders = []
        while body[0] == 'lam':
            need(ty[0] == 'Pi', f'the type of {name}')
            if body[1] in UNUSED:
                need(not uses(without_unused(ty[3]), body[1]) and (not uses(body[2], body[1]) or self.cited(body[2])), f'{body[1]} in {name}')
            need(body[1] != 'usize_bits', f'a binder usize_bits in {name}')
            binders.append((body[1], ty[2]))
            body, ty = body[2], ty[3]
        while body[0] == 'let' and body[1] == 'Self':
            need(not uses(body[4], 'Self'), f'Self in {name}')
            body = body[4]
        return binders, body

    def cited(self, body):
        """A body that only passes the binders on, which `cite` compares."""
        while body[0] in ('lam', 'let'):
            body = body[-1]
        return body[0] == 'Sg' and body[1][0] != '0' or body[0][:2] == ['def', '"RattleOwnership.Formula.Binders.Raised"']

    def cite(self, x, name, binders):
        arguments = []
        while isinstance(x[0], list):
            arguments.insert(0, x[1])
            x = x[0]
        need(x[1] in [f'"{self.full.get(it)}.{it}"' for it in (name, name + '.@abbrev')],
             f'{x[1]} instead of {name}')
        need(arguments == [it for it, _ in binders], f'the arguments of {name}')

    def written(self, function, part, binders):
        """The body of `NAME-ensures-as-written` under `NAME-ensures`, which has these binders."""
        inner, body = self.body(f'{function}-{part}')
        need(inner == binders, f'the binders of {function}-{part}')
        return body

    def clauses(self, function, keyword):
        binders, body = self.body(f'{function}-{keyword}')
        if body[:2] == ['def', '"RattleOwnership.Formula.Forms.Trivial"']:
            return binders, []
        need(body[0] == ['def', '"RattleOwnership.Formula.Binders.Raised"', '0', '0'], f'{function}-{keyword}')
        self.cite(body[1], f'{function}-{keyword}-as-written', binders)
        whole = self.written(function, f'{keyword}-as-written', binders)
        if whole[0] == 'Sg' and whole[1][0] != '0':
            parts = []
            for label, part in whole[1:]:
                self.cite(part, f'{function}-{keyword}-{label}', binders)
                parts.append((label, self.written(function, f'{keyword}-{label}', binders)))
            return binders, parts
        return binders, [('', whole)]

    def limit(self, function, keyword):
        binders, body = self.body(f'{function}-{keyword}')
        if body[0] == ['def', '"RattleOwnership.Formula.Binders.Raised"', '0', '0']:
            self.cite(body[1], f'{function}-{keyword}-as-written', binders)
            return binders, self.written(function, f'{keyword}-as-written', binders)
        if isinstance(body[1], list) and body[1][0] == ['def', '"RattleGenerated.Logic.nil"', '𝓁', '+', '1']:
            need(body[1][1] in (['Type', '𝓁'], ['Type', '0']), f'the type of the empty list of {function}-{keyword}')
            body = [body[0], 'nil']
        return binders, body

    def statement(self, function):
        kept = lambda binders: [it for it in binders if it[0] not in UNUSED]
        inputs, requires = self.clauses(function, 'requires')
        outputs, ensures = self.clauses(function, 'ensures')
        need(kept(outputs)[:-1] == kept(inputs) and outputs[-1][0] == 'result', f'the binders of {function}')
        found = {'requires': requires, 'ensures': ensures}
        for keyword, field in (('total_if', 'ends'), ('panics_only_if', 'panics')):
            binders, found[field] = self.limit(function, keyword)
            need(kept(binders) == kept(inputs), f'the binders of {function}-{keyword}')
        return kept(outputs), found

def text_of(x):
    need(x[:2] == ['lit', 'string'], 'a name that is no literal')
    return bytes(int(it, 16) for it in x[2].strip('[]').split()).decode()

def listed(x):
    found = []
    while x[3] == '"std.List.Defs.◌∷◌"':
        pair, x = x[4], x[5]
        need(pair[0] == 'rec' and [it[0] for it in pair[1:]] == ['0', '1'], 'a clause that is no pair')
        found.append((text_of(pair[1][1]), pair[2][1]))
    need(x[3] == '"std.List.Defs.[]"', 'a list that is no literal')
    return found

def mine(ty, body):
    binders = []
    while body[0] == 'lam':
        binders.append((body[1], ty[2]))
        body, ty = body[2], ty[3]
    if binders[:1] == [('usize_bits', NAT)]:
        binders.pop(0)
    need(body[0] == 'rec' and [it[0] for it in body[1:]] == ['requires', 'ensures', 'ends', 'panics'], 'no Statement')
    fields = {name: it for name, it in body[1:]}
    limit = lambda x: [x[0], 'nil'] if isinstance(x[1], list) and x[1][:1] == ['con'] and x[1][3] == '"std.List.Defs.[]"' else x
    return binders, {'requires': listed(fields['requires']), 'ensures': listed(fields['ensures']),
                     'ends': limit(fields['ends']), 'panics': limit(fields['panics'])}

def main():
    printed, module, kernels = sys.argv[1], sys.argv[2], sys.argv[3:]
    lines = {}
    for line in open(printed, encoding='utf-8'):
        if m := re.match('"' + re.escape(module) + r'\.([^"]*)" ([:=]) (.*)$', line):
            lines[m[1], m[2]] = tree(m[3])
    count = failed = 0
    seen = set()
    for path in kernels:
        theirs = Theirs([path])
        functions = sorted(name[:-len('-total_if')] for name in {n.removesuffix('.@abbrev') for n, _ in theirs.lines}
                           if name.endswith('-total_if'))
        for function in functions:
            count += 1
            seen.add(function)
            try:
                need((function, '=') in lines, 'it is not in the module')
                theirs.adopt(function)
                left, right = theirs.statement(function), mine(lines[function, ':'], lines[function, '='])
                need(left[0] == right[0], f'binders: {left[0]} and {right[0]}')
                for field in left[1]:
                    need(left[1][field] == right[1][field], f'{field}: {left[1][field]} and {right[1][field]}')
            except (Different, Stuck) as difference:
                failed += 1
                print(f'DIFFERENT {function}: {difference}')
        for unused in sorted(name for name in {name for name, _ in theirs.lines} - theirs.used if not name.endswith('-members')):
            failed += 1
            print(f'DIFFERENT {unused}: no statement uses it')
    for extra in sorted({name for name, _ in lines} - seen):
        failed += 1
        print(f'DIFFERENT {extra}: the compiler has no such contract')
    print(f'{count - failed} of {count} statements are the compiler\'s' if not failed else f'{failed} DIFFERENT')
    sys.exit(1 if failed or not count else 0)

main()
