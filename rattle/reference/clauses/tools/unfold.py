#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Works out what the compiler states of a trait's method in an `impl`.

For such a function the compiler doesn't repeat the trait's clauses. `NAME-ensures` is the trait's own definition at the
types of the `impl` and at `IMPL-members`, a record in which the ghosts are what the `impl` says:

    ops-add-impl-Add-for-u8-add-ensures = λ this_target. ops-add-Add-add-ensures this_target ℕ ℕ ℕ (…-members this_target)

`unfolded` gives the definitions that `NAME` would have if the compiler wrote the trait's clauses there: it puts the arguments
in the trait's definitions, takes each `Self-Add.gives` from the record, and applies a function to its arguments. These are steps
that AnTT takes too, and there are no others. Where a step would let a binder catch another's name, or a term has a
form that this doesn't know, there is no result.

This module is trusted, since compare_statements.py compares with what it gives.
"""
import re

class Stuck(Exception):
    pass

CONSTANTS = ('def', 'data', 'record', 'lit', 'con', 'Type')
KEYWORDS = ('requires', 'ensures')
LIMITS = ('total_if', 'panics_only_if')

def need(it, why):
    if not it:
        raise Stuck(why)

def variable(x):
    """The name of a variable: `x`, or `x@0` for one that a `let` binds."""
    name, at, place = x.partition('@')
    need(not at or place == '0', f'the variable {x}')
    return name

def free(x):
    """The names in a term that nothing in it binds."""
    if isinstance(x, str):
        return {variable(x)} if x[:1] not in '"[' else set()
    if x[0] in ('def', 'data', 'record', 'lit', 'Type'):
        return set()
    if x[0] == 'con':
        return set().union(*map(free, x[4:]))
    if x[0] == 'lam':
        return free(x[2]) - {x[1]}
    if x[0] == 'Pi':
        return free(x[2]) | free(x[3]) - {x[1]}
    if x[0] == 'let':
        return free(x[2]) | free(x[3]) | free(x[4]) - {x[1]}
    if x[0] == '.':
        return free(x[1])
    if x[0] in ('rec', 'Sg'):
        return set().union(*(free(part[1]) for part in x[1:]))
    need(len(x) == 2 or x[0] == '⊥', f'the form {x[0]}')
    return set() if x[0] == '⊥' else free(x[0]) | free(x[1])

def put(x, name, value, inside):
    """x with `value` for the variable `name`. `inside` has the free names of the value."""
    go = lambda it: put(it, name, value, inside)
    def below(binder, it):
        if binder == name:
            need(name == '_', f'two binders of the name {name}')
            return it
        need(binder not in inside or binder == '_', f'a binder that would catch {binder}')
        return go(it)
    if isinstance(x, str):
        return value if x[:1] not in '"[' and variable(x) == name else x
    if x[0] in ('def', 'data', 'record', 'lit', 'Type', '⊥'):
        return x
    if x[0] == 'con':
        return x[:4] + [go(it) for it in x[4:]]
    if x[0] == 'lam':
        return ['lam', x[1], below(x[1], x[2])]
    if x[0] == 'Pi':
        return ['Pi', x[1], go(x[2]), below(x[1], x[3])]
    if x[0] == 'let':
        return ['let', x[1], go(x[2]), go(x[3]), below(x[1], x[4])]
    if x[0] == '.':
        return ['.', go(x[1]), x[2]]
    if x[0] in ('rec', 'Sg'):
        return [x[0]] + [[part[0], go(part[1])] for part in x[1:]]
    need(len(x) == 2, f'the form {x[0]}')
    return [go(x[0]), go(x[1])]

def spine(x):
    arguments = []
    while isinstance(x, list) and len(x) == 2 and isinstance(x[0], list):
        arguments.insert(0, x[1])
        x = x[0]
    return x, arguments

def applied(function, arguments, form='lam'):
    """A function at its arguments, or with 'Pi' the type of one. An argument may have the name of a later parameter."""
    marks = [f'%{k}' for k in range(len(arguments))]  # names that no term has
    for mark in marks:
        while function[0] == 'let':
            function = put(function[4], function[1], function[3], free(function[3]))
        need(function[0] == form, 'arguments for what is no function')
        function = put(function[-1], function[1], mark, {mark}) if function[1] != '_' else function[-1]
    for mark, it in zip(marks, arguments):
        function = put(function, mark, it, free(it))
    return function

def text_of(x):
    return x if isinstance(x, str) else '(' + ' '.join(map(text_of, x)) + ')'

class Unfolding:
    """`body_of` and `type_of` give the tree of a definition by its short name, `short` the short name of a constant."""
    def __init__(self, body_of, type_of, short):
        self.body_of, self.type_of, self.short = body_of, type_of, short

    def constant(self, x):
        return self.short(x[1].strip('"')) if isinstance(x, list) and x[0] == 'def' else None

    def is_record(self, x):
        """Whether x is the members of an `impl`, a constant at its arguments."""
        return (self.constant(spine(x)[0]) or '').endswith('-members')

    def field(self, x, field):
        """What the members of an `impl` have for a field: `λ parameters. let … in rec (field value) …` at the arguments."""
        function, arguments = spine(x)
        name, steps = self.constant(function), []
        def done(it):
            for step in steps:
                it = put(it, *step)
            return it
        body = self.body_of(name)
        for k in range(len(arguments)):
            need(body[0] == 'lam', f'arguments for {name}')
            steps.append((body[1], f'%{k}', {f'%{k}'}))
            body = body[2]
            need(body[0] != 'lam' or body[1] not in [it for it, *_ in steps], f'two parameters of one name in {name}')
        steps += [(f'%{k}', it, free(it)) for k, it in enumerate(arguments)]
        parameters = {it for it, *_ in steps}.union(*(free(it) for it in arguments))
        while body[0] == 'let':
            need(body[1] not in parameters, f'a binder {body[1]} in {name} that would catch another')
            value = done(body[3])
            steps.append((body[1], value, free(value)))
            parameters |= {body[1]} | free(value)
            body = body[4]
        need(body[0] == 'rec', f'{name} is no record')
        fields = {it: value for it, value in body[1:]}
        need(field in fields, f'no field {field}')
        return done(fields[field])

    def settled(self, x):
        """x without a function at an argument, or a field of a record that is known."""
        go = self.settled
        if isinstance(x, str) or x[0] in ('def', 'data', 'record', 'lit', 'Type', '⊥'):
            return x
        if x[0] == 'con':
            return x[:4] + [go(it) for it in x[4:]]
        if x[0] == '.':
            return go(self.field(x[1], x[2])) if self.is_record(x[1]) else ['.', go(x[1]), x[2]]
        if x[0] == 'let':
            # `let gives = Self-Add.gives in …`, which the compiler writes for each ghost, used or not.
            if x[3][0] == '.' and self.is_record(x[3][1]):
                return go(put(x[4], x[1], x[3], free(x[3])))
            return ['let', x[1], x[2], go(x[3]), go(x[4])]
        if x[0] == 'lam':
            return ['lam', x[1], go(x[2])]
        if x[0] == 'Pi':
            return ['Pi', x[1], go(x[2]), go(x[3])]
        if x[0] in ('rec', 'Sg'):
            return [x[0]] + [[part[0], go(part[1])] for part in x[1:]]
        need(len(x) == 2, f'the form {x[0]}')
        function = go(x[0])
        while function[0] == 'let':
            function = put(function[4], function[1], function[3], free(function[3]))
        if function[0] == 'lam':
            return go(put(function[2], function[1], x[1], free(x[1])))
        return [function, go(x[1])]

    def of_trait(self, function):
        """The trait's method that the function's clauses are from, or None."""
        body = self.body_of(f'{function}-requires')
        while body[0] == 'lam':
            body = body[2]
        name = self.cited(body)[0]
        method = name.removesuffix('-requires')
        return method if name.endswith('-requires') and method != function else None

    def cited(self, x):
        """The constant that x is at its arguments, and these. For `NAME.@abbrev` they are those of `NAME`, which is that one
        under `this_target`."""
        head, arguments = spine(x)
        name = self.constant(head) or ''
        if name.endswith('.@abbrev'):
            whole = self.body_of(name.removesuffix('.@abbrev'))
            need(whole[:2] == ['lam', 'this_target'] and self.constant(whole[2]) == name, f'{name} of another definition')
            return name.removesuffix('.@abbrev'), ['this_target', *arguments]
        return name, arguments

    def unfolded(self, function, parts_of):
        """{short name: (body, type)} as if the trait's clauses stood in the `impl`. `parts_of` lists a definition's labeled clauses
        and its `-as-written`: the short names that start with `METHOD-KEYWORD-`."""
        method, found = self.of_trait(function), {}
        need(method, f'{function} is of no trait')
        for keyword in KEYWORDS:
            cited, binders, ty = self.body_of(f'{function}-{keyword}'), [], self.type_of(f'{function}-{keyword}')
            while cited[0] == 'lam':
                binders.append((cited[1], ty[2]))
                cited, ty = cited[2], ty[3]
            head, arguments = self.cited(cited)
            need(head == f'{method}-{keyword}', f'{keyword} of another trait')
            need(binders[0][0] == 'this_target' and arguments[0] == 'this_target', 'no target')
            own = [it for it, _ in binders]
            # What the compiler has for the `impl` itself only cites the trait's.
            for part in parts_of(f'{function}-{keyword}-'):
                body = self.body_of(part)
                for name in own:
                    need(body[0] == 'lam' and body[1] == name, f'the binders of {part}')
                    body = body[2]
                need(self.cited(body) == (method + part[len(function):], arguments), f'{part} is not the trait\'s')
            for part in [f'{method}-{keyword}', *parts_of(f'{method}-{keyword}-')]:
                body, kind = self.whole(part)
                body, kind = applied(body, arguments), applied(kind, arguments, 'Pi')
                body = self.renamed(body, method, function, arguments, own)
                if part != f'{method}-{keyword}':
                    body = self.settled(body)
                for name, binder in reversed(binders):
                    need(name not in self.bound(body), f'two binders of the name {name}')
                    body, kind = ['lam', name, body], ['Pi', name, binder, kind]
                found[function + part[len(method):]] = (body, kind)
        # An `impl`'s own `total_if` and `panics_only_if` may have other names for the parameters, and here have the trait's.
        names = self.bound(found[f'{function}-requires'][0])
        names = names[names.index('this-call') + 1:]
        for keyword in LIMITS:
            for part in [f'{function}-{keyword}', *parts_of(f'{function}-{keyword}-')]:
                body, kind = self.whole(part)
                own = self.bound(body)
                need('this-call' in own, f'a {keyword} of no call')
                count = own.index('this-call') + 1
                need(len(own) - count == len(names), f'the parameters of {part}')
                if own[count:] != names:
                    body, kind = self.with_names(body, kind, count, names)
                found[part] = (body, kind)
        return found

    def with_names(self, body, kind, count, names):
        """A definition with other names for the binders after the first `count`."""
        if count:
            inner = self.with_names(body[2], kind[3], count - 1, names)
            return [*body[:2], inner[0]], [*kind[:3], inner[1]]
        binders = []
        while body[0] == 'lam':
            need(body[1] not in [it for it, _ in binders], 'two parameters of one name')
            binders.append((body[1], kind[2]))
            body, kind = body[2], kind[3]
        # By names that no term has, so that two may change places.
        for k, (name, _) in enumerate(binders):
            body = put(body, name, f'%{k}', {f'%{k}'})
        for k, name in enumerate(names):
            body = put(body, f'%{k}', name, {name})
        for (_, ty), name in zip(reversed(binders), reversed(names)):
            body, kind = ['lam', name, body], ['Pi', name, ty, kind]
        return body, kind

    def whole(self, part):
        """The body and the type of a definition, with what stands in its `.@abbrev`."""
        body, kind = self.body_of(part), self.type_of(part)
        if body[0] == 'lam' and body[1] == 'this_target' and self.constant(body[2]) == part + '.@abbrev':
            return ['lam', 'this_target', self.body_of(part + '.@abbrev')], ['Pi', 'this_target', kind[2], self.type_of(part + '.@abbrev')]
        return body, kind

    def bound(self, x):
        """The binders at the start of a definition."""
        names = []
        while x[0] == 'lam':
            names.append(x[1])
            x = x[2]
        return names

    def renamed(self, x, method, function, arguments, own):
        """x with `METHOD-KEYWORD-… ARGUMENTS` as `FUNCTION-KEYWORD-…` at the `impl`'s own binders."""
        if isinstance(x, str) or x[0] in CONSTANTS and x[0] != 'con':
            return x
        head, them = spine(x)
        name = self.constant(head) or ''
        if re.match(re.escape(method) + r'-(requires|ensures)-', name):
            need(them[:len(arguments)] == arguments, f'{name} at other arguments')
            x = ['def', '"' + head[1].strip('"').replace(name, function + name[len(method):]) + '"'] + head[2:]
            for it in own + them[len(arguments):]:
                x = [x, it]
            return x
        if x[0] in ('rec', 'Sg'):
            return [x[0]] + [[part[0], self.renamed(part[1], method, function, arguments, own)] for part in x[1:]]
        return [self.renamed(it, method, function, arguments, own) if isinstance(it, list) else it for it in x]
