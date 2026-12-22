#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Cuts out what the source says of a trait's method in an `impl`: the trait, and then the `impl`.

A library of report.py. Each of the two has the one method, and all of its members that aren't a function or a constant:
types and ghosts. The rest is as it is written, after the crate's macros are expanded by ../../bodies/tools/items.py.
"""
import os, sys
sys.dont_write_bytecode = True
sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), '../../bodies/tools')]
import items
from items import OPEN, close, slug, text_of

class Crate(items.Crate):
    def __init__(self, root):
        self.traits, self.impls = {}, {}
        super().__init__(root)

    def item(self, toks, start, path, *rest):
        end = super().item(toks, start, path, *rest)
        attributes, at = self.attributes(toks, start)
        while at < end and toks[at][1] in ('pub', 'unsafe', '('):
            at = close(toks, at) if toks[at][1] == '(' else at + 1
        if at < end and toks[at][1] == 'trait':
            name = '-'.join([*path, toks[at + 1][1]])
            opening = next((k for k in range(at, end) if toks[k][1] == '{'), None)
            # Two of one name, or one that a `cfg` decides on, are no trait here.
            known = name not in self.traits and opening and not any(a.startswith('cfg') for a in attributes)
            self.traits[name] = (toks[start:opening + 1], toks[opening + 1:end - 1]) if known else None
        return end

    def impl(self, toks, start, at, path, module, counts, is_macro, own, attributes):
        end = super().impl(toks, start, at, path, module, counts, is_macro, own, attributes)
        k = at + 1
        while toks[k][1] != '{': k = close(toks, k) if toks[k][1] in ('(', '[') else k + 1
        name = slug(toks[at + 1:k])
        full = '-'.join([*path, f'impl-{name}' + (f'-{counts[name]}' if counts[name] > 1 else '')])
        self.impls[full] = (toks[start:k + 1], toks[k + 1:end - 1]) if full not in self.impls else None
        return end

    def parts_of(self, inner):
        """(kind, name, tokens, attributes) of each member."""
        j = 0
        while j < len(inner):
            begin = j
            attributes, j = self.attributes(inner, j)
            if j >= len(inner): return
            if inner[j][1] == 'pub':
                j += 1
                if inner[j][1] == '(': j = close(inner, j)
            w = j
            while inner[w][1] in ('const', 'unsafe', 'async', 'extern', 'final') and not (inner[w][1] == 'const' and inner[w + 1][1] not in ('fn', 'unsafe', 'async', 'extern')): w += 1
            kind = inner[w][1]
            if kind == 'fn': j = self.end_of_fn(inner, w)
            elif kind == 'const': j = self.end_of_const(inner, w)
            else:
                while inner[j][1] != ';': j = close(inner, j) if inner[j][1] in OPEN else j + 1
                j += 1
            yield kind, inner[w + 1][1], inner[begin:j], attributes

    def with_one(self, found, method):
        """The text of a trait or an `impl` with that method alone, or None and why."""
        if not found: return None, "a trait or an `impl` that isn't found"
        head, inner = found
        kept, count = [], 0
        for kind, name, toks, attributes in self.parts_of(inner):
            if any(a.startswith('cfg') for a in attributes): return None, 'a member that a `cfg` decides on'
            if kind == 'fn' and name == method: count += 1
            if kind == 'fn' and name != method or kind == 'const': continue
            kept += toks
        if count != 1: return None, 'a method that the `impl` or the trait leaves out'
        return text_of(head).strip() + '\n' + text_of(kept).strip('\n') + '\n}\n', None

    def text_of_method(self, function, method):
        """`function` is an `impl`'s, and `method` the trait's, each by the compiler's name."""
        try:
            theirs, why = self.with_one(self.traits.get(method.rpartition('-')[0]), method.rpartition('-')[2])
            if why: return None, why
            own, why = self.with_one(self.impls.get(function.rpartition('-')[0]), function.rpartition('-')[2])
            return (None, why) if why else (theirs + '\n' + own, None)
        except (items.Unread, IndexError):
            return None, "a trait or an `impl` that isn't read"
