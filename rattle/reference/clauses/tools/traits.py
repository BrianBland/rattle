#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Cuts out what the source says of a trait's method in an `impl`: the trait, and then the `impl`.

A library of report.py. Each of the two has the one method, and all of its members that aren't a function or a constant:
types and ghosts. The rest is as it is written, after the crate's macros are expanded by ../../bodies/tools/items.py.
"""
import collections, os, re, sys
sys.dont_write_bytecode = True
sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), '../../bodies/tools')]
import items
from items import OPEN, close, slug, text_of

# What src/Clauses.antt gives a meaning by its name alone. An operator is a name with `◌` where it is defined.
MEANT = ('None', 'false', 'length', 'max', 'min', 'result', 'specs', 'true', 'usize_bits', '⊤', '⊥')
OTHER_CRATES = ('alloc', 'core', 'std')

def renamed(toks):
    """The first of these names that a file gives a meaning of its own in a `ghost { … }`, and the first that is a ghost."""
    words, ghost = [t for _, t in toks], None
    for k in range(len(words) - 1):
        if words[k] != 'ghost': continue
        if words[k + 1] in MEANT: ghost = ghost or words[k + 1]
        if words[k + 1] == '{':
            inner = ' '.join(words[k + 2:close(toks, k + 1) - 1])
            for name in re.sub(r'(?<!\S)from [\w .]+ use ', '', inner).split():
                if name in MEANT or '◌' in name: return name, ghost
    return None, ghost

class Crate(items.Crate):
    def __init__(self, root):
        self.traits, self.impls, self.renaming = {}, {}, {}
        super().__init__(root)

    def read(self, toks, path, counts, is_macro, own=None):
        if any(names := renamed(toks)): self.renaming['-'.join(path)] = names
        super().read(toks, path, counts, is_macro, own)

    def renames(self, function, is_method):
        """A name with a meaning of its own in the file of this function, or in one around it. What the ghosts of a trait and
        its `impl` mean for a method is read in src/Functions.antt."""
        return next((block or ghost for path, (block, ghost) in self.renaming.items()
                     if (block or ghost and not is_method) and (not path or function.startswith(path + '-'))), None)

    def trait_of(self, function):
        """The path of the trait in the head of the function's `impl`, as words, or None if the `impl` is of no trait."""
        found = self.impls.get(function.rpartition('-')[0])
        if not found: return None
        words = [t for _, t in found[0]]
        words = words[words.index('impl') + 1:]
        depth, path = 0, []
        for k, word in enumerate(words):
            if word == 'for' and not depth: return path
            before = depth
            depth += (word in ('<', '(', '[')) - (word in ('>', ')', ']')) - 2 * (word == '>>')
            if not before and not depth and re.match(r'\w+$|::$', word): path.append(word)
        return None

    def doubt(self, function, method):
        """Why the text's trait may not be the one that the compiler took, or None. Only the last name of a path is compared,
        so there has to be one trait of this name, and no other name for a trait."""
        path, name = self.trait_of(function), method.split('-')[-2]
        if path is None: return "a trait or an `impl` that isn't found"
        if path[-1] != name or sum(it.rpartition('-')[2] == name for it in self.traits) != 1:
            return 'several traits of this name'
        if path[0] in OTHER_CRATES: return "another crate's trait"
        for module in self.modules.values():
            for words in module.uses:
                if any(a == 'as' and b == name for a, b in zip(words, words[1:])): return 'another name for a trait'
                if words[0] in OTHER_CRATES and name in words: return "another crate's trait"
        return None

    def clauses_of_trait(self, function):
        """The keywords of the clauses that the trait has for a method of an `impl`, and why they aren't known, or None."""
        path = self.trait_of(function)
        if path is None: return [], None
        named = [it for it in self.traits if it.rpartition('-')[2] == path[-1]]
        if len(named) != 1: return None, "a trait that isn't found" if not named else 'several traits of this name'
        text, why = self.with_one(self.traits[named[0]], function.rpartition('-')[2])
        if why: return None, why
        header = re.split(r'\bfn ', re.sub(r'//.*', '', text), maxsplit=1)[1]
        return re.findall(r'(?<![\w-])(requires\*?|ensures\*?)(?=[^\w-][^{};]*\{)', header), None

    def with_clause(self, known, clauses_in):
        """The functions of the text that have a clause and aren't known, and whether each is public."""
        found = []
        for name, it in self.items.items():
            if it is None or it.kind != 'fn' or name in known: continue
            text = text_of(it.toks)
            if clauses_in(text): found.append((name, bool(re.search(r'^ *pub (?:[a-z]+ )*fn ', text, re.M))))
        return sorted(found)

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
