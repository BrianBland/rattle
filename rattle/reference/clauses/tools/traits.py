#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Cuts out of the source what it says of a function: the function in its `impl`, and for a trait's method in an `impl` the
trait before that.

A library of report.py. A trait and an `impl` each have the one method, and all of their members that aren't a function or a
constant: types and ghosts. The rest is as it is written, after the crate's macros are expanded by
../../bodies/tools/items.py. src/Functions.antt takes a type and a clause's word by its name alone. So a function is left out
here if one of these names may be something else where it stands.
"""
import os, re, sys
sys.dont_write_bytecode = True
sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), '../../bodies/tools')]
import items
from items import HIDDEN, OPEN, PRIMITIVES, close, slug, text_of, tokens

# What src/Clauses.antt gives a meaning by its name alone. An operator is a name with `◌` where it is defined.
MEANT = ('Bool', 'None', 'Some', 'eqb', 'false', 'leb', 'length', 'ltb', 'max', 'min', 'negsuc', 'none', 'pos', 'result', 'some',
         'specs', 'true', 'usize_bits', 'ℕ', 'ℤ', '⊤', '⊥')
# The same for src/Functions.antt and types: where core has the type that it means.
TYPES = {'Option': ('option',), 'NonZero': ('num', 'nonzero'), 'Wrapping': ('num', 'wrappers'), 'Saturating': ('num', 'wrappers'),
         'RefSlice': ('slice',), 'MutSlice': ('slice',)}
# A record of src/Sorts.antt has one field, as this has.
RECORDS = {it: f'struct {it} < T > ( pub T ) ;' for it in ('Wrapping', 'Saturating')}
KEYWORDS = ('requires', 'ensures', 'total_if', 'panics_only_if', 'spec')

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

def header(toks):
    """The keywords of a function's clauses, with the star of a starred one, and where its body or its `;` is."""
    k, found, is_clause = next(k for k, (_, t) in enumerate(toks) if t == 'fn'), [], False
    while k < len(toks):
        t = toks[k][1]
        if t == ';' or t == '{' and not is_clause: break
        if t in KEYWORDS:
            # In a type or a clause's name such a word has no block of its own.
            star = toks[k + 1][1] == '*'
            after = k + 1 + star
            while after < len(toks) and re.match(r'\w|-$', toks[after][1]) and toks[after][1] not in KEYWORDS: after += 1
            if toks[after][1] == '{':
                found.append(t + '*' * star)
                k = after
                is_clause = True
                continue
        if t in items.CLAUSES: is_clause = True  # such as a ghost parameter, which has a block too
        if t == '{': is_clause = False
        k = close(toks, k) if t in OPEN else k + 1
    # What is taken for the body has to be the last of the function, or a clause was.
    if k >= len(toks) or (close(toks, k) if toks[k][1] == '{' else k + 1) != len(toks): raise items.Unread('a function without a body')
    return found, k

def clauses_in(text):
    """The keywords of the clauses that a function's text has in its header."""
    return header(tokens(text))[0]

class Crate(items.Crate):
    def __init__(self, root, is_core=True):
        self.traits, self.impls, self.renaming, self.places, self.records, self.meanings = {}, {}, {}, {}, {}, {}
        self.is_core = is_core
        super().__init__(root)

    def read(self, toks, path, counts, is_macro, own=None):
        if any(names := renamed(toks)):
            # Of two parts of a module, such as its file and what a macro makes of it, both count.
            before = self.renaming.get(path, (None, None))
            self.renaming[path] = (before[0] or names[0], before[1] or names[1])
        super().read(toks, path, counts, is_macro, own)

    def renames(self, path, is_method):
        """A name with a meaning of its own in this module, or in one around it. What the ghosts of a trait and its `impl`
        mean for a method is read in src/Functions.antt."""
        return next((block or ghost for at, (block, ghost) in self.renaming.items()
                     if (block or ghost and not is_method) and path[:len(at)] == at), None)

    def trait_of(self, function):
        """The path of the trait in the head of the function's `impl`, as words, or None if the `impl` is of no trait."""
        found = self.impls.get(function.rpartition('-')[0])
        if not found: return None
        words = [t for _, t in found[0]]
        words = words[words.index('impl') + 1:]
        depth, path = 0, []
        for k, word in enumerate(words):
            if word == 'for' and not depth: return [it for it in path if it != '::']
            before = depth
            depth += (word in ('<', '(', '[')) - (word in ('>', ')', ']')) - 2 * (word == '>>')
            if not before and not depth and re.match(r'\w+$|::$|\$crate$', word): path.append(word)
        return None

    def meaning(self, path, names):
        """What a type's path is in a module, as in items.py."""
        key = path, tuple(names)
        if key not in self.meanings: self.meanings[key] = self.type_of(path, names)
        return self.meanings[key]

    def other_type(self, path, toks):
        """The first name of a type in these tokens that isn't what src/Functions.antt takes it for, or None."""
        words = [t for _, t in toks]
        for k, word in enumerate(words):
            if word not in PRIMITIVES and word not in ('char', 'f32', 'f64') and word not in TYPES: continue
            if words[k + 1:k + 2] == ['::'] or words[k - 1:k] == ['.']: continue
            names, at = [word], k
            while at > 1 and words[at - 1] == '::' and re.match(r'\$?\w', words[at - 2]):
                names.insert(0, words[at - 2])
                at -= 2
            if names[0] == 'specs': continue
            found = self.meaning(path, names)
            if word not in TYPES:
                if found is not None or len(names) > 1: return word
            elif found != (TYPES[word], word) and not (found is None and word == 'Option' and not self.is_core): return word
            if word in RECORDS and self.records.get((TYPES[word], word)) != RECORDS[word]: return word
        return None

    def doubt(self, function, method):
        """Why the text may not mean what src/Functions.antt reads in it, or not be the one that the compiler took, or None."""
        owner, it = function.rpartition('-')[0], self.items.get(function)
        path = self.places.get(owner) if self.impls.get(owner) else it and it.module
        if path is None: return "a trait or an `impl` that isn't found" if method else None
        if self.modules[path].has_unread: return "a module with an item that isn't read"
        if word := self.renames(path, bool(method)): return f'a module that gives `{word}` another meaning'
        toks = (self.impls[owner][0] if self.impls.get(owner) else [])
        if it: toks = toks + it.toks[:header(it.toks)[1]]
        if word := self.other_type(path, toks): return f'a module in which `{word}` may be another type'
        if not method: return None
        trait, of = method.rpartition('-')[0], self.trait_of(function)
        if of is None or not self.traits.get(trait): return "a trait or an `impl` that isn't found"
        there = self.places[trait]
        if self.meaning(path, of) != (there, trait.rpartition('-')[2]): return 'a trait that may be another one'
        if self.modules[there].has_unread: return "a module with an item that isn't read"
        if word := self.renames(there, True): return f'a module that gives `{word}` another meaning'
        if any(ghost and at != there and at != path for at, (_, ghost) in self.renaming.items()): return 'a ghost of another trait'
        if word := self.other_type(there, self.traits[trait][0]): return f'a module in which `{word}` may be another type'
        return None

    def clauses_of_trait(self, function):
        """The keywords of the clauses that the trait has for a method of an `impl`, and why they aren't known, or None."""
        path = self.trait_of(function)
        if path is None: return [], None
        found = self.meaning(self.places[function.rpartition('-')[0]], path)
        trait = None if found in (None, HIDDEN) else self.traits.get('-'.join([*found[0], found[1]]))
        if trait is None: return None, "a trait that isn't found"
        method = function.rpartition('-')[2]
        why = self.with_one(trait, method)[1]
        if why: return None, why
        toks = next(toks for kind, name, toks, _ in self.parts_of(trait[1]) if kind == 'fn' and name == method)
        return [it for it in header(toks)[0] if it[:3] in ('req', 'ens')], None

    def with_clause(self, known):
        """The functions of the text that have a clause and aren't known, and whether each is public."""
        found = []
        for name, it in self.items.items():
            if it.kind != 'fn' or name in known: continue
            words = [t for _, t in it.toks[self.attributes(it.toks, 0)[1]:]]
            if header(it.toks)[0]: found.append((name, words[0] == 'pub' and words[1] != '('))
        return sorted(found)

    def others(self, name):
        """The functions that differ from this one only in the number of their `impl`."""
        plain = lambda it: re.sub(r'-\d+(-\w+)$', r'\1', it)
        return [it for it in self.items if plain(it) == plain(name)] if plain(name) != name else []

    def clauses_of(self, name):
        """The keywords of the clauses that a function has in its own header, where its text is known."""
        return header(self.items[name if name in self.items else self.others(name)[0]].toks)[0]

    def text_of_function(self, name):
        """The text of a function, in its `impl` if it has one, or None and why. The compiler numbers the second `impl` of one
        head, `impl-usize-2-to_le`, and doesn't always count as items.py does. Then all of these have to have one text."""
        it = self.items.get(name)
        if it is None:
            texts = {self.text_of_function(other) for other in self.others(name)}
            return texts.pop() if len(texts) == 1 else (None, 'several functions of this name' if texts else 'no function of this name')
        if it.kind != 'fn': return None, 'no function of this name'
        if it.is_twice: return None, 'several functions of this name'
        text = text_of(it.toks).strip('\n') + '\n'
        if not it.owner: return text, None
        found = self.impls.get(name.rpartition('-')[0])
        if not found: return None, "a trait or an `impl` that isn't found"
        return text_of(found[0]).strip() + '\n' + text + '}\n', None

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
            self.places[name] = tuple(path)
            self.traits[name] = (toks[start:opening + 1], toks[opening + 1:end - 1]) if known else None
        if at < end and toks[at][1] == 'struct':
            key = tuple(path), toks[at + 1][1]
            self.records[key] = ' '.join(t for _, t in toks[at:end]) if key not in self.records else None
        return end

    def impl(self, toks, start, at, path, module, counts, is_macro, own, attributes):
        end = super().impl(toks, start, at, path, module, counts, is_macro, own, attributes)
        k = at + 1
        while toks[k][1] != '{': k = close(toks, k) if toks[k][1] in ('(', '[') else k + 1
        name = slug(toks[at + 1:k])
        full = '-'.join([*path, f'impl-{name}' + (f'-{counts[name]}' if counts[name] > 1 else '')])
        self.places[full] = tuple(path)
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
