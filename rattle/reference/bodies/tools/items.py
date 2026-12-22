# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""The functions and constants of a crate's source, by the names that the compiler gives them, and what the names in each
one's text stand for.

This file is trusted for three things: that a text is that of the function of its name, that a macro's copy is what Rattle
makes of it, and that a path stands for the item that it is said to. A text outside macros is cut from the file and
nothing of it is changed.

What it can't read it leaves out, so that the function has no text and isn't validated.
"""
import os, re
from collections import defaultdict

TOKEN = re.compile(r'''(?P<space>(?:\s+|//[^\n]*)+)|(?P<string>b?r(?P<h>\#*)".*?"(?P=h)|b?"(?:[^"\\]|\\.)*")
    |(?P<char>b?'(?:[^'\\\n]|\\(?:x[0-9a-fA-F]{2}|u\{[^}]*\}|.))')|(?P<life>'\w+)|(?P<word>\w+)
    |(?P<punct>\.\.=|\.\.\.|<<=|>>=|::|->|=>|==|!=|<=|>=|&&|\|\||\+=|-=|\*=|/=|%=|\^=|&=|\|=|<<|>>|\.\.|.)''', re.X | re.S)
OPEN = {'(': ')', '[': ']', '{': '}'}
PRIMITIVES = ['u8', 'u16', 'u32', 'u64', 'u128', 'usize', 'i8', 'i16', 'i32', 'i64', 'i128', 'isize', 'bool']
CLAUSES = {'ensures', 'requires', 'panics_only_if', 'panics_if', 'panics', 'total_if', 'total', 'decreases', 'ghost', 'spec'}

BEFORE_NOT = {'return', 'if', 'in', 'else', 'match', 'while', 'break'}  # `return !(a)` calls no macro

class Unread(Exception):
    pass

def tokens(text):
    """[(space before, token)]; a block comment counts as space."""
    out, space, at = [], '', 0
    while at < len(text):
        if text.startswith('/*', at):
            depth, end = 0, at
            while end < len(text):
                if text.startswith('/*', end): depth += 1; end += 2
                elif text.startswith('*/', end):
                    depth -= 1; end += 2
                    if not depth: break
                else: end += 1
            space += text[at:end]
            at = end
            continue
        m = TOKEN.match(text, at)
        got = m[0]
        if m['space'] is not None:
            if '/*' in got:  # `///* x` stays a line comment; only one that starts between comments matters.
                cut = next((k for k in range(len(got)) if got.startswith('/*', k) and '//' not in got[got.rfind('\n', 0, k) + 1:k]), None)
                got = got[:cut] if cut else got
            space += got
        else:
            out.append((space, got))
            space = ''
        at += len(got)
    return out

def text_of(toks):
    return ''.join(s + t for s, t in toks)

def close(toks, at):
    """The place after the bracket that closes the one at `at`."""
    stack = []
    for k in range(at, len(toks)):
        t = toks[k][1]
        if t in OPEN: stack.append(OPEN[t])
        elif t in OPEN.values():
            if not stack or stack.pop() != t: raise Unread('brackets')
            if not stack: return k + 1
    raise Unread('an open bracket')

# Macros

def split_rules(toks):
    """[(pattern, body)] of the inside of a `macro_rules!`."""
    rules, at = [], 0
    while at < len(toks):
        a = close(toks, at)
        if toks[a][1] != '=>': raise Unread('a rule')
        b = close(toks, a + 1)
        rules.append((toks[at + 1:a - 1], toks[a + 2:b - 1]))
        at = b + 1 if b < len(toks) and toks[b][1] == ';' else b
    return rules

def fragment(toks, at, kind, stop):
    """The place after one fragment of this kind."""
    if at >= len(toks): raise Unread('nothing left')
    if kind in ('ident', 'lifetime'):
        if not re.fullmatch(r"'?[A-Za-z_]\w*", toks[at][1]): raise Unread(kind)
        return at + 1
    if kind == 'tt':
        return close(toks, at) if toks[at][1] in OPEN else at + 1
    if kind == 'literal':
        k = at + (toks[at][1] == '-')
        if not re.match(r'''\d|b?['"]|b?r[#"]|true$|false$''', toks[k][1]): raise Unread(kind)
        return k + 1
    if kind == 'block':
        if toks[at][1] != '{': raise Unread(kind)
        return close(toks, at)
    if kind == 'path':
        k = at + (toks[at][1] == '::')
        while True:
            if not re.fullmatch(r'\w+', toks[k][1]): raise Unread(kind)
            k += 1
            if k < len(toks) and toks[k][1] == '<': k = fragment(toks, k, 'ty', None)
            if k + 1 < len(toks) and toks[k][1] == '::' and re.fullmatch(r'\w+', toks[k + 1][1]): k += 1
            else: return k
    if kind in ('expr', 'ty', 'pat'):
        k, angle = at, 0
        while k < len(toks):
            t = toks[k][1]
            if not angle and t in ((',', ';', '=>') if kind != 'ty' else (',', ';', '=>', '=', '{', ')')): break
            if stop and not angle and t == stop: break
            if kind == 'ty':
                angle += (t == '<') - (t == '>') - 2 * (t == '>>')
            k = close(toks, k) if t in OPEN else k + 1
        if k == at: raise Unread(kind)
        return k
    raise Unread(f'a macro fragment `{kind}`')

def match(pattern, toks):
    """{name: (kind, tokens), or a list of them} if the whole of toks is of the pattern."""
    found, at = prefix(pattern, toks, 0, None)
    if at != len(toks): raise Unread('more than the pattern')
    return found

def names_in(pattern):
    return [pattern[k + 1][1] for k in range(len(pattern) - 2) if pattern[k][1] == '$' and pattern[k + 1][1] != '(' and pattern[k + 2][1] == ':']

def prefix(pattern, toks, at, after):
    """What the pattern's variables are at this place, and the place after it. `after` is the token that follows it."""
    found, p = {}, 0
    while p < len(pattern):
        t = pattern[p][1]
        if t == '$' and pattern[p + 1][1] == '(':
            end = close(pattern, p + 1)
            inner, sep = pattern[p + 2:end - 1], None
            if pattern[end][1] not in ('*', '+', '?'):
                sep = pattern[end][1]; end += 1
            once = pattern[end][1] == '?'
            follows = sep or (pattern[end + 1][1] if end + 1 < len(pattern) else after)
            rounds, here = [], at
            while here < len(toks):
                try: one, there = prefix(inner, toks, here, follows)
                except (Unread, IndexError): break
                if there == here: break
                rounds.append(one); at = here = there
                if once: break
                if sep is not None:
                    if at < len(toks) and toks[at][1] == sep: here = at + 1
                    else: break
            for name in names_in(inner): found[name] = [r[name] for r in rounds]
            p = end + 1
        elif t == '$':
            name, kind = pattern[p + 1][1], pattern[p + 3][1]
            stop = pattern[p + 4][1] if p + 4 < len(pattern) else after
            end = fragment(toks, at, kind, None if stop == '$' else stop)
            found[name] = (kind, toks[at:end]); at = end; p += 4
        else:
            if at >= len(toks) or toks[at][1] != t: raise Unread('another token')
            if t in OPEN:
                pe, te = close(pattern, p), close(toks, at)
                found.update(match(pattern[p + 1:pe - 1], toks[at + 1:te - 1])); at, p = te, pe
            else: at += 1; p += 1
    return found, at

def substitute(body, found):
    out, k = [], 0
    while k < len(body):
        space, t = body[k]
        if t != '$':
            out.append((space, t)); k += 1
            continue
        after = body[k + 1][1]
        if after == '(':
            end = close(body, k + 1)
            inner, sep = body[k + 2:end - 1], None
            if body[end][1] not in ('*', '+', '?'):
                sep = body[end][1]; end += 1
            used = {inner[j + 1][1] for j in range(len(inner) - 1) if inner[j][1] == '$'} & set(found)
            lists = {n for n in used if isinstance(found[n], list)}
            if not lists: raise Unread('a repetition of nothing')
            lengths = {len(found[n]) for n in lists}
            if len(lengths) != 1: raise Unread('repetitions of two lengths')
            for r in range(lengths.pop()):
                if r and sep: out.append(('', sep))
                out += substitute(inner, {**found, **{n: found[n][r] for n in lists}})
            k = end + 1
        elif after in found:
            if isinstance(found[after], list): raise Unread('a list outside a repetition')
            kind, toks = found[after]
            if kind == 'expr' and len(toks) > 1:  # An expression stays one, whatever stands next to it.
                toks = [('', '(')] + toks + [('', ')')]
            if kind == 'literal' and len(toks) > 1 and k + 2 < len(body) and body[k + 2][1] in ('.', '?'):
                raise Unread('a method of a negative literal')  # `$x.abs()` is `(-1).abs()`
            out += [(space + toks[0][0].lstrip(), toks[0][1])] + toks[1:] if toks else []
            k += 2
        elif after == 'crate':
            out.append((space, 'crate')); k += 2
        else:
            raise Unread(f'no macro variable `{after}`')
    return out

def bound(toks):
    """The words that may be variables which this text binds: parameters, and what follows `let` up to its `=`."""
    words, found = [t for _, t in toks], set()
    for k, t in enumerate(words):
        if t == 'let':
            while k < len(words) and words[k] not in ('=', ';'): found.add(words[k]); k += 1
        elif t in (':', '|', '@', 'for') and k: found |= {words[k - 1], *words[k + 1:k + 2]} if t != ':' else {words[k - 1]}
    return {t for t in found if re.fullmatch(r'[a-z_]\w*', t) and t not in ('let', 'mut', 'ref', *PRIMITIVES)}

def expand(rules, toks):
    for pattern, body in rules:
        try:
            found = match(pattern, toks)
        except (Unread, IndexError):
            continue
        return substitute(body, found)
    raise Unread('no rule fits')

# Items

def slug(head):
    """`MutSlice-a-T` for the tokens of `<'a, T> MutSlice<'a, T>`."""
    toks = list(head)
    if toks and toks[0][1] == '<':
        depth = 0
        for k, (_, t) in enumerate(toks):
            depth += (t == '<') - (t == '>') - 2 * (t == '>>')
            if not depth: toks = toks[k + 1:]; break
    words = []
    for _, t in toks:
        if t == 'where': break
        words += re.findall(r'\w+', t)
    return '-'.join(words)

class Item:
    def __init__(self, name, short, kind, module, owner, toks, start, end, head, is_macro):
        self.name, self.short, self.kind, self.module, self.owner = name, short, kind, module, owner
        body = toks[start:end]
        body = [(re.sub(r'^.*\n(?=[^\n]*$)', '', body[0][0], flags=re.S), body[0][1])] + body[1:] if body else body
        self.toks, self.head = body, head
        self.is_macro = is_macro
        self.intrinsic = None

    def render(self, toks):
        """The item's text with these tokens, inside the head of its `impl` if it has one."""
        text = text_of(toks).strip('\n')
        return (text_of([('', self.head[0][1])] + self.head[1:]).rstrip() + ' {\n' + text + '\n}\n') if self.head else text + '\n'

class Module:
    def __init__(self, path):
        self.path, self.items, self.uses, self.modules, self.types = path, {}, [], {}, set()
        self.twice = set()  # the names of two types, or of one with a `cfg`
        self.unsure = []  # the `use` lines with a `cfg`
        self.others = set()  # the names of a `static`, a trait, a type and a module under a `cfg`
        self.has_unread = False  # an item that isn't read, which may have any name

HIDDEN = object()  # a name that may be an item's which isn't read

class Crate:
    def __init__(self, root):
        self.items, self.modules, self.macros, self.waiting = {}, {}, defaultdict(list), []
        self.unread = defaultdict(int)
        files = sorted(os.path.join(f, it) for f, _, them in os.walk(root) for it in them if it.endswith('.rt'))
        read = []
        for path in files:
            rel = os.path.relpath(path, root)[:-3]
            parts = [it for it in rel.split(os.sep)]
            if parts[-1] in ('lib', 'mod'): parts.pop()
            read.append((tuple(parts), tokens(open(path, encoding='utf-8').read())))
        for parts, toks in read:
            words = [t for _, t in toks]
            # In that dialect `+` panics, and other things mean something else too.
            if any(words[k:k + 4] == ['#', '!', '[', 'dialect'] for k in range(len(words))): raise Unread('a crate in another dialect')
        for parts, toks in read: self.find_macros(toks)
        # A `cfg` decides which macros there are, wherever it stands. Without one, a name with one `macro_rules!` is that one.
        if any(self.has_cfg_in(toks) for _, toks in read): self.no_macros = True
        for parts, toks in read: self.read(toks, parts, defaultdict(int), False)
        self.members = defaultdict(list)
        for it in self.items.values():
            if it.owner and it.owner[0] == '' and it.owner[1] in PRIMITIVES:
                self.members[it.owner[1], it.short].append(it)

    def module(self, path):
        if path not in self.modules:
            self.modules[path] = Module(path)
            if path: self.module(path[:-1]).modules[path[-1]] = path
        return self.modules[path]

    no_macros = False

    def has_cfg_in(self, toks):
        words = [t for _, t in toks]
        for k, t in enumerate(words):
            if t == '#' and k + 2 < len(words) and (words[k + 1] == '[' and words[k + 2] or words[k + 1] == '!' and words[k + 3:k + 4] and words[k + 3]) in ('cfg', 'cfg_attr'):
                return True
        return False

    def find_macros(self, toks):
        """Every `macro_rules!`, also those in a function or a macro. Of two with one name neither is read, nor is one whose
        name another crate's item may have here."""
        for k, (_, t) in enumerate(toks):
            if t == 'use' and k + 1 < len(toks):
                end = next((j for j in range(k, len(toks)) if toks[j][1] == ';'), len(toks))
                words = [t for _, t in toks[k + 1:end]]
                if words and words[0] not in ('crate', 'self', 'super', '{') and len(words) > 1:
                    for word in words: self.macros[word].append(None)
        for k in range(len(toks) - 3):
            if toks[k][1] == 'macro_rules' and toks[k + 1][1] == '!':
                if toks[k + 2][1] == '$': self.no_macros = True  # another macro gives the name
                try:
                    self.macros[toks[k + 2][1]].append(split_rules(toks[k + 4:close(toks, k + 3) - 1]))
                except (Unread, IndexError):
                    self.macros[toks[k + 2][1]].append(None)

    def macro(self, name, own):
        if self.no_macros: return None
        if name in own: return own[name]
        them = self.macros.get(name, [])
        return them[0] if len(them) == 1 else None

    def read(self, toks, path, counts, is_macro, own=None):
        """The items of a module. The compiler counts the `impl`s that stand there before those that macros make."""
        waiting = []
        self.read_items(toks, path, counts, is_macro, own, waiting)
        while waiting:
            rules, inside, them = waiting.pop(0)
            try: made = expand(rules, inside)
            except (Unread, IndexError) as e:
                self.unread[str(e)] += 1
                self.module(path).has_unread = True
                continue
            self.read(made, path, counts, True, them)

    def read_items(self, toks, path, counts, is_macro, own, waiting):
        own, here = dict(own or {}), set()
        module, at = self.module(path), 0
        while at < len(toks):
            start = at
            try:
                at = self.item(toks, at, path, module, counts, is_macro, own, waiting, here)
            except (Unread, IndexError) as e:
                self.unread[str(e)] += 1
                module.has_unread = True
                at = start + 1
                while at < len(toks) and toks[at][1] not in (';', '{'): at += 1
                try: at = close(toks, at) if at < len(toks) and toks[at][1] == '{' else at + 1
                except Unread: return

    def attributes(self, toks, at):
        found = []
        while toks[at][1] == '#':
            k = at + 1 + (toks[at + 1][1] == '!')
            end = close(toks, k)
            found.append(text_of(toks[k + 1:end - 1]).strip()); at = end
        return found, at

    def item(self, toks, start, path, module, counts, is_macro, own, waiting, here):
        attributes, at = self.attributes(toks, start)
        if at >= len(toks): return at
        # The attributes of the file, or of the module around, are not the first item's.
        while toks[start][1] == '#' and toks[start + 1][1] == '!': start = close(toks, start + 2)
        if toks[at][1] == 'macro_rules':
            end = close(toks, at + 3)
            # Of two in one place the text between them decides which is meant, and a `cfg` which there is.
            name = toks[at + 2][1]
            own[name] = None if name in here or any(a.startswith('cfg') for a in attributes) else split_rules(toks[at + 4:end - 1])
            here.add(name)
            return end + (end < len(toks) and toks[end][1] == ';')
        k = at
        if toks[k][1] == 'pub':
            k += 1
            if k < len(toks) and toks[k][1] == '(': k = close(toks, k)
        if toks[k][1] == 'use':
            end = next(j for j in range(k, len(toks)) if toks[j][1] == ';')
            module.uses.append([t for _, t in toks[k + 1:end]])
            if any(a.startswith('cfg') for a in attributes): module.unsure.append(module.uses[-1])
            return end + 1
        if toks[k][1] == 'mod':
            name = toks[k + 1][1]
            if toks[k + 2][1] == ';':
                self.module(path + (name,)); return k + 3
            end = close(toks, k + 2)
            if any('cfg' in a for a in attributes): module.others.add(name)
            else: self.read(toks[k + 3:end - 1], path + (name,), defaultdict(int), is_macro, own)
            return end
        word = next((j for j in range(k, len(toks)) if toks[j][1] not in ('const', 'unsafe', 'async', 'extern', 'final') or
                     toks[j][1] == 'const' and re.match(r'\w', toks[j + 1][1]) and toks[j + 1][1] not in ('fn', 'unsafe', 'async', 'extern', 'const')), None)
        kind = toks[word][1]
        if kind == 'impl':
            return self.impl(toks, start, word, path, module, counts, is_macro or bool(attributes), own, attributes)
        if kind == 'fn':
            end = self.end_of_fn(toks, word)
            self.add(toks, start, end, toks[word + 1][1], 'fn', path, None, None, is_macro, attributes)
            return end
        if kind == 'const':
            end = self.end_of_const(toks, word)
            self.add(toks, start, end, toks[word + 1][1], 'const', path, None, None, is_macro, attributes)
            return end
        if re.match(r'\w', kind):  # a macro's call, or another item
            j = word
            while j + 1 < len(toks) and toks[j + 1][1] == '::': j += 2
            if j + 1 < len(toks) and toks[j + 1][1] == '!':
                end = close(toks, j + 2)
                inside = toks[j + 3:end - 1]
                rules = self.macro(toks[j][1], own)
                after = end + (end < len(toks) and toks[end][1] == ';')
                if rules is None:
                    self.unread[f'macro {toks[j][1]}'] += 1
                    module.has_unread = True
                else:
                    waiting.append((rules, inside, dict(own)))
                return after
        if kind in ('struct', 'enum', 'type', 'trait', 'union'):
            name = toks[word + 1][1]
            if name in module.types or any(a.startswith('cfg') for a in attributes): module.twice.add(name)
            module.types.add(name)
        elif kind == 'static': module.others.add(toks[word + 1 + (toks[word + 1][1] == 'mut')][1])
        elif kind not in ('ghost', ';'): module.has_unread = True  # such as an `extern` block
        j = word
        while toks[j][1] not in (';', '{'):
            j = close(toks, j) if toks[j][1] in OPEN else j + 1
        return j + 1 if toks[j][1] == ';' else close(toks, j)

    def end_of_fn(self, toks, at):
        k = at + 2
        while toks[k][1] != '(':  # the generics
            k += 1
        k = close(toks, k)
        clause = False
        while True:
            t = toks[k][1]
            if t == ';': return k + 1
            if t in CLAUSES or t == 'spec': clause = True
            if t == '{':
                end = close(toks, k)
                if not clause: return end
                clause, k = False, end
            elif t in OPEN: k = close(toks, k)
            else: k += 1

    def end_of_const(self, toks, at):
        k = at
        while toks[k][1] != ';': k = close(toks, k) if toks[k][1] in OPEN else k + 1
        return k + 1

    def impl(self, toks, start, at, path, module, counts, is_macro, own, attributes):
        k = at + 1
        while toks[k][1] != '{': k = close(toks, k) if toks[k][1] in ('(', '[') else k + 1
        end = close(toks, k)
        head = toks[at + 1:k]
        name = slug(head)
        counts[name] += 1
        full = f'impl-{name}' + (f'-{counts[name]}' if counts[name] > 1 else '')
        words = [t for _, t in head]
        # Its own type if it is for a type of one name, without generics, bounds or attributes.
        if 'for' in words:
            f = words.index('for')
            owner = (' '.join(words[:f]), ' '.join(words[f + 1:]))
        else:
            owner = ('', ' '.join(words))
        is_plain = words and words[0] != '<' and 'where' not in words and not attributes
        inner = toks[k + 1:end - 1]
        j = 0
        while j < len(inner):
            begin = j
            them, j = self.attributes(inner, j)
            if j >= len(inner): break
            if inner[j][1] == 'pub':
                j += 1
                if inner[j][1] == '(': j = close(inner, j)
            w = j
            while inner[w][1] in ('const', 'unsafe', 'async', 'extern', 'final') and not (inner[w][1] == 'const' and inner[w + 1][1] not in ('fn', 'unsafe', 'async', 'extern')): w += 1
            if inner[w][1] in ('fn', 'const'):
                stop = self.end_of_fn(inner, w) if inner[w][1] == 'fn' else self.end_of_const(inner, w)
                if not (inner[stop - 1][1] == ';' and inner[w][1] == 'fn'):
                    self.add(inner, begin, stop, inner[w + 1][1], inner[w][1], path, (full, owner),
                             [('', 'impl')] + head if is_plain else None, is_macro, them, not is_plain)
                j = stop
            else:
                while j < len(inner) and inner[j][1] not in (';', '{'): j = close(inner, j) if inner[j][1] in OPEN else j + 1
                if j < len(inner): j = close(inner, j) if inner[j][1] == '{' else j + 1
        return end

    def add(self, toks, start, end, short, kind, path, owner, head, is_macro, attributes, is_unplain=False):
        name = '-'.join([*path, *([owner[0]] if owner else []), short])
        it = Item(name, short, kind, path, owner[1] if owner else None, toks, start, end, head, is_macro)
        it.is_unplain = is_unplain
        for a in attributes:
            if m := re.fullmatch(r'intrinsic\s*=\s*"(\w+)"', a): it.intrinsic = m[1]
        it.has_cfg = any(a.startswith('cfg') for a in attributes)
        it.is_twice = name in self.items
        if it.is_twice: it.is_unplain = self.items[name].is_unplain = True  # two of one name
        self.items[name] = it
        if not owner: self.module(path).items[short] = it

    # Names

    def imports(self, module):
        """{name: path} for the module's `use`, and the paths of those that end in `*`. A name has None for its path if two
        lines bring it from two places, or one line does under a `cfg`."""
        found, stars = {}, []
        def bring(name, path): found[name] = path if found.get(name, path) == path and not unsure else None
        def tree(ts, prefix):
            if not ts: return
            if ts[0] == '{':
                depth, part = 0, []
                for t in ts[1:-1]:
                    if t == ',' and not depth: tree(part, prefix); part = []
                    else:
                        depth += (t == '{') - (t == '}'); part.append(t)
                tree(part, prefix); return
            if ts[0] == '::': return
            if len(ts) > 1 and ts[1] == '::': tree(ts[2:], prefix + [ts[0]]); return
            if ts[0] == '*': stars.append(tuple(prefix)); return
            name = ts[2] if len(ts) == 3 and ts[1] == 'as' else ts[0]
            if ts[0] == 'self': bring(prefix[-1] if name == 'self' else name, tuple(prefix))
            else: bring(name, tuple(prefix + [ts[0]]))
        for ts in module.uses:
            unsure = ts in module.unsure
            tree(ts, [])
        return found, stars

    def resolve(self, path, names, depth=0):
        """The item or the module's path that these names stand for in the module, or None."""
        if depth > 12: return None
        module, first, rest = self.modules.get(path), names[0], names[1:]
        if module is None: return None
        if first in ('crate', 'core', '$crate') and (first != 'core' or self.is_core): here = ()
        elif first == 'super': here = path[:-1]
        elif first == 'self': here = path
        else:
            it = self.within(path, first, depth)
            if it is None or it is HIDDEN: return None
            if isinstance(it, Item): return it if not rest else None
            here = it
        if not rest: return here
        if rest[0] == 'super': return self.resolve(here, rest, depth + 1)
        it = self.within(here, rest[0], depth)
        for name in rest[1:]:
            if not isinstance(it, tuple): return None
            it = self.within(it, name, depth)
        return None if it is HIDDEN else it

    def within(self, path, name, depth):
        """What the name is in the module: an item, a module's path, None, or HIDDEN. A module's own item hides what a `*`
        brings, so one that isn't read here may be what the name means."""
        module = self.modules.get(path)
        if module is None: return None
        if name in module.items: return module.items[name]
        if name in module.modules: return module.modules[name]
        found, stars = self.imports(module)
        if name in found:
            return self.resolve(path, list(found[name]), depth + 1) if found[name] not in (None, (name,)) else None
        if module.has_unread or name in module.others or name in module.types: return HIDDEN
        for star in stars:
            there = self.resolve(path, list(star), depth + 1) if star else None
            if isinstance(there, tuple) and there != path:
                it = self.within(there, name, depth + 1) if depth < 12 else None
                if it is not None: return it
        return None

    is_core = True

    # Types and traits

    def type_within(self, path, name, depth=0):
        """The module and the name of the type or the trait that a name is in a module, None if it is none there, or HIDDEN if
        that isn't known."""
        module = self.modules.get(path)
        if module is None: return None
        if name in module.twice: return HIDDEN
        if name in module.types: return path, name
        found, stars = self.imports(module)
        if name in found:
            return HIDDEN if depth > 12 or found[name] in (None, (name,)) else self.type_of(path, found[name], depth + 1) or HIDDEN
        if module.has_unread or name in module.others or depth > 12: return HIDDEN
        for star in stars:
            there = self.resolve(path, list(star), depth + 1) if star else None
            if isinstance(there, tuple) and there != path:
                if it := self.type_within(there, name, depth + 1): return it
            elif not isinstance(there, tuple) and not (star and star[-1][:1].isupper()): return HIDDEN  # not an enum's variants
        return None

    def type_of(self, path, names, depth=0):
        """The same for a path with these names. A single name may also be the prelude's."""
        if len(names) == 1 and names[0] not in ('crate', 'self', 'super'):
            return self.type_within(path, names[0], depth) or (self.type_within(('prelude',), names[0], depth) if self.is_core else None)
        there = self.resolve(path, list(names[:-1]), depth)
        return self.type_within(there, names[-1], depth) if isinstance(there, tuple) else HIDDEN

    def hides_types(self, module, seen=()):
        """Whether the module may give a primitive type's name to something else: itself, by `use`, or by a `*`."""
        if module.path in seen: return False
        if module.has_unread: return True
        found, stars = self.imports(module)
        if any(name in PRIMITIVES for name in [*found, *module.types, *module.modules]): return True
        for star in stars:
            there = self.resolve(module.path, list(star)) if star else None
            if isinstance(there, tuple) and there in self.modules:
                if self.hides_types(self.modules[there], (*seen, module.path)): return True
            elif not star or not star[-1][:1].isupper(): return True  # not an enum's variants, and not a module read here
        return False

    def expanded(self, it):
        """The item's text with the macros that its body calls written out, or why it can't be."""
        toks, k, out, rounds = it.toks, 0, [], 0
        while k < len(toks):
            if k + 2 < len(toks) and toks[k + 1][1] == '!' and re.match(r'[A-Za-z_]\w*$', toks[k][1]) and toks[k][1] not in BEFORE_NOT and toks[k + 2][1] in OPEN:
                if k and toks[k - 1][1] == '::': return None
                rules = self.macro(toks[k][1], {})
                rounds += 1
                if rules is None or rounds > 40: return None
                end = close(toks, k + 2)
                given = toks[k + 3:end - 1]
                try: new = expand(rules, given)
                except (Unread, IndexError): return None
                # What a macro binds is another variable than the caller's of that name, and the text can't say so.
                if bound(new) & {t for _, t in given} or bound(it.toks) & {t for _, body in rules for _, t in body}: return None
                # A macro in an expression gives one expression.
                toks = [(toks[k][0], '(')] + new + [('', ')')] + toks[end:]; k = 0
                continue
            out.append(toks[k]); k += 1
        return out
