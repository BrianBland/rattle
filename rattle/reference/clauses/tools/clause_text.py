#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Finds the contract clauses in the text of a `.rt` file.

A library of the other scripts, and no checker: it decides what the census counts, not what is validated. The braces
of a clause are matched as `compiler/syntax/specs/AnttText.antt` matches them (`close_antt`).
"""
import re
from collections import namedtuple

KEYWORDS = ('requires', 'ensures', 'total_if', 'spec')
# These start other AnTT text, which may hold the words above.
OTHERS = ('ghost', 'prove', 'panics_only_if', 'always', 'canceled')

# function: the name after `fn`, or None for a closure, an `async` block or a macro's loose clause.
# owner: a number that all clauses of one header share. text is None if no brace closes it.
Clause = namedtuple('Clause', 'path line keyword star name text function owner')

LITERAL = re.compile(r"b'(?:[ -&(-\[\]-~]|\\[\\\"'nrt0])'(?=[ \n(){}.;,@\"«»⦃⦄]|$)")

def close_antt(text, start):
    """The index past the brace that closes the one at `start`, or None."""
    depth, i, gap = 0, start, False
    while i < len(text):
        c = text[i]
        if gap and text.startswith('--', i):
            end = text.find('\n', i)
            if end < 0:
                return None
            i, gap = end + 1, True
            continue
        if text.startswith('{-', i):
            outer, i = 1, i + 2
            while outer:
                if i >= len(text):
                    return None
                if text.startswith('{-', i):
                    outer, i = outer + 1, i + 2
                elif text.startswith('-}', i):
                    outer, i = outer - 1, i + 2
                else:
                    i += 1
            gap = True
            continue
        if gap and (m := LITERAL.match(text, i)):
            i, gap = m.end(), False
            continue
        if c == '"' or c == '«':
            last = '"' if c == '"' else '»'
            i += 1
            while i < len(text) and text[i] not in (last, '\n'):
                i += 2 if c == '"' and text[i] == '\\' and text[i + 1:i + 2] != '\n' else 1
            i, gap = i + 1, True
            continue
        if c == '{':
            depth += 1
        elif c == '}':
            depth -= 1
            if depth == 0:
                return i + 1
        gap = c in ' \n(){}.;,@⦃⦄'
        i += 1
    return None

TOKEN = re.compile(r'''
    (?P<space>\s+|//[^\n]*)
  | (?P<comment>/\*)
  | (?P<raw>(?:b|c)?r(?P<marks>\#*)")
  | (?P<string>(?:b|c)?"(?:[^"\\]|\\.)*")
  | (?P<char>b?'(?:[^'\\]|\\(?:x[0-9a-fA-F]{2}|u\{[^}]*\}|.))')
  | (?P<lifetime>'\w+)
  | (?P<word>\w+)
  | (?P<mark>.)
''', re.X | re.S)

def tokens(text):
    """(kind, start, end) of each token but spaces and comments. A caller moves on by sending an index."""
    i = 0
    while i < len(text):
        m = TOKEN.match(text, i)
        kind, end = m.lastgroup, m.end()
        if m.group('raw') is not None:
            close = text.find('"' + m.group('marks'), end)
            kind, end = 'string', len(text) if close < 0 else close + 1 + len(m.group('marks'))
        elif kind == 'comment':
            depth = 1
            while depth and end < len(text):
                if text.startswith('/*', end):
                    depth, end = depth + 1, end + 2
                elif text.startswith('*/', end):
                    depth, end = depth - 1, end + 2
                else:
                    end += 1
        if kind not in ('space', 'comment'):
            moved = yield kind, i, end
            if moved is not None:
                end = moved
                yield None
        i = end

HEADER = re.compile(r'\s*(\*)?\s*([\w-]+)?\s*:?\s*(?=\{)')

def clauses_of(path, text):
    """Every clause of the file, in order."""
    found, stream, owner = [], tokens(text), 0
    function, depth, in_header, previous = None, 0, False, ''
    fresh = True  # whether the next clause starts a new header
    for kind, start, end in stream:
        word = text[start:end]
        if kind == 'word' and word in KEYWORDS + OTHERS and previous not in ('.', '::', 'fn', 'let', '$'):
            tail = text[end:]
            if word == 'prove':
                tail = tail.lstrip()
                tail = tail[1:] if tail.startswith('!') else ''
            m = HEADER.match(tail)
            if m:
                brace = len(text) - len(tail) + m.end()
                close = close_antt(text, brace)
                if word in KEYWORDS:
                    if fresh and not in_header:
                        owner, function = owner + 1, None
                    fresh = False
                    found.append(Clause(path, text.count('\n', 0, start) + 1, word, bool(m[1]), m[2],
                                        None if close is None else text[brace + 1:close - 1], function, owner))
                stream.send(close if close is not None else brace + 1)
                previous = '}'
                continue
        if kind == 'word' and word == 'fn':
            m = re.match(r'\s+(\$?\w+)', text[end:])
            if m:
                function, in_header, depth, fresh, owner = m[1], True, 0, True, owner + 1
        elif in_header and word in '([':
            depth += 1
        elif in_header and word in ')]':
            depth -= 1
        elif in_header and depth <= 0 and word in ('{', ';'):
            # a const argument, as in `[u8; { N }]` or `Simd<{ N }>`, is no body
            if word == ';' or previous not in ('<', ','):
                in_header = False
        elif kind != 'mark' or word not in ',':
            pass
        if not in_header:
            fresh = True
        previous = '::' if word == ':' and previous == ':' else word
    return found
