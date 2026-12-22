#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""usage: names_test.py TERMS.txt...

Checks what src/Operations.antt and compare_statements.py take for granted about names, against the files that decide it:
1. Each name that a row or a width is written with is the constant that the row means, with its arguments in order. The
   short names (`specs.int`) are looked up in library/core/specs/Lib.antt and the paths (`specs::Numbers::Int`) in the folders.
2. The library that Operations.antt means it from, mounts/core, is made of links to core's own files.
3. The compiler's names for `Option`, `NonZero`, a slice and a string's reference stand for what compare_statements.py writes
   for them, in TERMS (`antt print` of the crate's declarations and types).
Then it plants mistakes in the table, each of which has to be found.
"""
import os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
SPECS = os.path.join(HERE, '../../../library/core/specs')
MOUNT = os.path.join(HERE, '../mounts/core/src')
LINKS = ('Numbers/Unsigned', 'Numbers/Bits', 'Numbers/BitOrder', 'Numbers/Int', 'Numbers/Int/Widths', 'Numbers/Int/Operators', 'Numbers/Wrappers')
OF_THE_COMPILER = {
    'Rattle-core-crate-declarations.option-Option-Value': '(lam T ((def "Rattle-core-types.option-Option") T))',
    'Rattle-core-types.option-Option': '(lam T ((data "std.Option.Option" 0) T))',
    'Rattle-core-crate-declarations.num-nonzero-NonZero-Value': '(lam T (lam T-Inner T))',
    'Rattle-core-crate-declarations.num-wrappers-Wrapping-Value': '(lam T ((record "Rattle-core-types.num-wrappers-Wrapping") T))',
    'Rattle-core-crate-declarations.num-wrappers-Saturating-Value': '(lam T ((record "Rattle-core-types.num-wrappers-Saturating") T))',
    'Rattle-core-crate-declarations.slice-RefSlice-Value': '(lam T ((def "RattleGenerated.Logic.Types.Values.ref_slice-Value") T))',
    'Rattle-core-crate-declarations.slice-MutSlice-Value': '(lam T ((def "RattleGenerated.Logic.Types.Values.mut_slice-Value") T))',
    'Rattle-core-crate-declarations.str-RefStr-Value':
        '((record "RattleOwnership.References.RefValue") ((data "std.List.Defs.List" 0) (data "Prim.Native.Nat.ℕ")))',
}
# A record with this one field and no other, for the compiler, in src/Sorts.antt and in core's source.
RECORDS = {
    it: (f'record "Rattle-core-types.num-wrappers-{it}" (T : (Type 0)) : Type 0 where\n  field-0 : T\n\n',
         f'pub record {it} (A : Type 0) : Type 0 where\n  pub field-0 : A\n\n', f'\npub struct {it}<T>(pub T);\n')
    for it in ('Wrapping', 'Saturating')}
VALUES = os.path.join(HERE, '../../../logic/generated/src/Logic/Types/Values.antt')
OF_THE_LOGIC = ('ListOf A = List A', 'ref_slice-Value T = RefValue (List T)', 'mut_slice-Value T = MutValue (List T)')

def read(path):
    return open(path, encoding='utf-8').read()

def modules(text):
    """What `Int` stands for in Operations.antt: `Numbers.Int`."""
    return dict((short, path) for path, short in re.findall(r'^use Rattle\.core\.specs\.(\S+) as (\w+)$', text, re.M))

def constant(written, lib):
    """The constant that a clause names, as MODULE.NAME, or the name itself if it is no name of `specs`."""
    if written.startswith('specs::'):
        return written[len('specs::'):].replace('::', '.')
    if written.startswith('specs.'):
        _, alias, name = written.split('.')
        return f'{lib[alias]}.{name}'
    return written

def wrong(text):
    """What the table says that isn't so."""
    lib = dict((alias, path) for path, alias in re.findall(r'^pub use Rattle\.core\.specs\.(\S+) as (\w+)$', read(os.path.join(SPECS, 'Lib.antt')), re.M))
    of, found, count = modules(text), [], 0
    def meant(name):
        module, dot, rest = name.partition('.')
        return f'{of[module]}.{rest}' if dot else name
    places = ['v.0', 'v.1.0', 'v.1.1.0', 'v.1.1.1.0']
    rows = re.findall(r'^  (?:fixed|holding) \[ (.*?) \] \[ (.*?) \] .*?λ T v\. (.*),$', text, re.M)
    rows += [(written, takes, re.sub(r' \{A = Value T s\}', '', means)) for written, takes, means in re.findall(
        r'^  record \{\n    written = \[ (.*?) \];\n.*?    takes = λ s\. \[ (.*?) \];\n.*?    means = λ T s v\. (.*?);\n  \},$', text, re.M | re.S)]
    for written, takes, means in rows:
        words = means.split()
        if means.startswith('v.'):
            words = [words[1], words[0], *words[2:]]
        for it in re.findall(r'"([^"]*)"', written):
            count += 1
            if constant(it, lib) != ('Some' if words[0] == 'some' else meant(words[0])):
                found.append(f'{it} means {means}')
        if words[1:] != places[:len(takes.split(', '))]:
            found.append(f'{written} takes [ {takes} ] and means {means}')
    at = dict(re.findall(r'^at_width (\w+) = (\S+)$', text, re.M))
    widths = re.findall(r'^  \("(\S+)", (\w+)\),$', text, re.M)
    for it, width in widths:
        count += 1
        if constant(it, lib) != meant(at[width]):
            found.append(f'{it} means {at[width]}')
    names = [it for written, _, _ in rows for it in re.findall(r'"([^"]*)"', written)]
    if len(set(names)) != len(names) or len(widths) != len(at):
        found.append('a name twice, or a width that has none')
    if len(rows) != len(re.findall(r'\bwritten = |^  (?:fixed|holding) \[', text, re.M)) - 2:
        found.append('a row that this cannot read')
    return count, found

def main():
    text = read(os.path.join(HERE, '../src/Operations.antt'))
    count, found = wrong(text)
    for it in LINKS:
        path = os.path.join(MOUNT, it + '.antt')
        if os.path.realpath(path) != os.path.realpath(os.path.join(SPECS, it + '.antt')):
            found.append(f'{it} is no link to core\'s own file')
    kernel = ''.join(map(read, sys.argv[1:]))
    for name, body in OF_THE_COMPILER.items():
        them = set(re.findall(rf'^"{re.escape(name)}"(?: \{{[^}}]*\}})? = (.*)$', kernel, re.M))
        if them != {body}:
            found.append(f'the compiler\'s {name} is {them or "not there"}')
    places = (kernel, read(os.path.join(HERE, '../src/Sorts.antt')), read(os.path.join(SPECS, '../src/num/wrappers.rt')))
    found += [f'{name} is another record' for name, forms in RECORDS.items() for form, place in zip(forms, places) if place.count(form) != 1]
    found += [f'the logic has no {it}' for it in OF_THE_LOGIC if it not in read(VALUES).split('\n')]
    planted = [
        ('Int.quotient v.0', 'Int.remainder v.0'), ('Int.Fits v.0 v.1.0', 'Unsigned.Fits v.0 v.1.0'),
        ('Int.power v.0 v.1.0', 'Int.power v.1.0 v.0'), ('v.0 <ℤ v.1.0', 'v.0 ≤ℤ v.1.0'),
        ('v.0 -ℤ v.1.0', 'v.1.0 -ℤ v.0'), ('at_width w16 = Int.At16', 'at_width w16 = Int.At32'),
        ('Int::At64", w64', 'Int::At64", w8'), ('Widths.of8 v.0', 'Widths.of16 v.0'), ('"specs.int.least"', '"specs.int.greatest"'),
        ('leb v.0', 'ltb v.0'), ('Int.SomeIf {A = Value T s} v.0', 'Int.SomeIf {A = Value T s} v.1.0'),
        ('specs.Numbers.Bits as Bits', 'specs.Numbers.BitOrder as Bits'),
    ]
    for old, new in planted:
        if text.count(old) != 1:
            sys.exit(f'{old} is there {text.count(old)} times')
        if not wrong(text.replace(old, new))[1]:
            found.append(f'not found: {new} for {old}')
    if found:
        sys.exit('\n'.join(found))
    print(f'{count} of {count} names mean what they say, {len(LINKS)} of {len(LINKS)} files are links, '
          f'{len(OF_THE_COMPILER) + len(OF_THE_LOGIC) + len(RECORDS)} definitions of types are as written out, {len(planted)} of {len(planted)} planted mistakes found')

if __name__ == '__main__':
    main()
