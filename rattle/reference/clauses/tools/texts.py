#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""usage: texts.py OUT.antt

Writes the text of each function of src/Readings.antt as its bytes in UTF-8, cut from the library or from crates/shapes.
Nothing of a text is changed, except that a macro's `$T` becomes the type of the copy that the name says, and that an
`impl` keeps only the one function. This script is trusted for that. The layout is that of `rustfmt`: a function starts
at its attributes and comments, and ends at the first `}` of its own indentation.
"""
import os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, '..', '..', '..')
NUMBER = r'num-unsigned-(\w+)-impl-(\w+)-(\w+)'
MODULES = {
    'array-impl-T-N-as_slice': ('array', 'impl<T, const N: usize> [T; N] {', 'as_slice'),
    'char-impl-char-from_u32_unchecked': ('char', 'impl char {', 'from_u32_unchecked'),
    'convert-identity': ('convert', '', 'identity'),
    'hint-assert_unchecked': ('hint', '', 'assert_unchecked'),
    'hint-unreachable_unchecked': ('hint', '', 'unreachable_unchecked'),
    'mem-swap': ('mem', '', 'swap'),
    'ops-shl-shift_amount': ('ops/shl', '', 'shift_amount'),
    'slice-views-impl-MutSlice-a-T-as_mut': ('slice/views', "impl<'a, T> MutSlice<'a, T> {", 'as_mut'),
}

def place(name):
    """The file, the line that starts the `impl`, the function, and the type that `$T` stands for."""
    if name in MODULES:
        module, owner, function = MODULES[name]
        return f'library/core/src/{module}.rt', owner, function, None
    if m := re.fullmatch(NUMBER, name):
        return f'library/core/src/num/unsigned/{m[1]}.rt', 'impl $T {', m[3], m[2]
    if m := re.fullmatch(r'cmp-impl-(\w+)-(\w+)', name):
        return 'library/core/src/cmp.rt', 'impl $T {', m[2], m[1]
    return 'reference/clauses/crates/shapes/src/lib.rt', '', name, None

def indent(line):
    return len(line) - len(line.lstrip(' '))

def without_comments(text):
    """The text with each `/* … */`, which may be nested, blanked out, and its lines kept. Strings aren't told apart: a
    `/*` in one blanks more than it should, which can only lose a function, so that it isn't validated."""
    out, depth, at = [], 0, 0
    while at < len(text):
        two = text[at:at + 2]
        if two == '//' and not depth:
            end = text.find('\n', at)
            end = len(text) if end < 0 else end
            out.append(text[at:end])
            at = end
        elif two == '/*' or two == '*/' and depth:
            depth += 1 if two == '/*' else -1
            out.append('  ')
            at += 2
        else:
            out.append(text[at] if not depth or text[at] == '\n' else ' ')
            at += 1
    return ''.join(out)

def cut(name):
    path, owner, function, ty = place(name)
    lines = without_comments(open(os.path.join(ROOT, path), encoding='utf-8').read()).split('\n')
    found = []
    for at, line in enumerate(lines):
        if not re.match(rf'\s*(pub )?(const )?(unsafe )?fn {re.escape(function)}\b', line):
            continue
        above = next((it for it in reversed(lines[:at]) if it and indent(it) < indent(line)), '')
        if above.strip() != owner:
            continue
        start = at
        while re.match(r'\s*(#\[|///)', lines[start - 1]):
            start -= 1
        if owner and re.match(r'\s*(#\[|///)', lines[lines.index(above) - 1]):
            sys.exit(f'the impl of {name} has an attribute or a comment, which would be lost')
        end = next(k for k in range(at, len(lines)) if lines[k] == ' ' * indent(line) + '}')
        text = '\n'.join(lines[start:end + 1]) + '\n'
        found.append(above + '\n' + text + ' ' * indent(above) + '}\n' if owner else text)
    if len(found) != 1:
        sys.exit(f'{len(found)} functions for {name}')
    text = found[0].replace('$T', ty) if ty else found[0]
    return path, text

def names():
    readings = open(os.path.join(HERE, '../src/Readings.antt'), encoding='utf-8').read()
    return re.findall(r'^(\S+) = record \{$', readings, re.M)

def as_antt(text):
    lines, line = [], ' '
    for byte in text.encode():
        if len(line) > 112:
            lines.append(line)
            line = ' '
        line += f' {byte},'
    return '[\n' + '\n'.join(lines + [line]) + '\n]'

def main():
    out = ['-- Copyright 2026 Open Rattle contributors\n-- SPDX-License-Identifier: Apache-2.0\n\n'
           '-- Written by tools/texts.py: the text of each function, in UTF-8, as it stands in the source. Don\'t edit it.\n'
           'from RattleClauses.Words use Text\nfrom std.List use [], ◌∷◌\n']
    for name in names():
        path, text = cut(name)
        shown = ''.join(f'-- {line}'.rstrip() + '\n' for line in [f'{path}:'] + text.rstrip('\n').split('\n'))
        out.append(f'{shown}abbrev pub {name} : Text\n{name} = {as_antt(text)}\n')
    with open(sys.argv[1], 'w', encoding='utf-8', newline='\n') as f:
        f.write('\n'.join(out))

if __name__ == '__main__':
    main()
