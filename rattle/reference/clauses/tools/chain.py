#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""usage: chain.py OUT.antt

Writes the claim for each function of src/Readings.antt that its text says what the compiler stated. The arguments are
those of the hand reading's own claim. A generated claim needs no trust, since AnTT checks it and it stands to be read.
"""
import os, re, sys
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from texts import without_comments, HERE, ROOT, place

SAME = re.compile(r'^pub (\S+)-same : (.*) →\n    statement \{T = (.*?)\} \S+ result (.*) ≡ (Compiler\.\S+(?: .*)?)\n'
                  r'\S+-same(.*) = refl$', re.M)
SPECS = os.path.join(ROOT, 'compiler/syntax/specs')

def unfolding():
    """The grammar's names that antt computes only where they are listed."""
    found = []
    for folder, _, files in os.walk(SPECS):
        for file in files:
            module = os.path.relpath(os.path.join(folder, file), SPECS)[:-len('.antt')].replace(os.sep, '.')
            if file.endswith('.antt') and module.split('.')[0] in (
                    'AnttText', 'Characters', 'Grammar', 'Hints', 'Input', 'ItemText', 'Literals', 'Lookahead',
                    'Notation', 'Operators', 'Tokens'):
                text = open(os.path.join(folder, file), encoding='utf-8').read()
                found += [f'Rattle.syntax.specs.{module}.{it}' for it in re.findall(r'^unfoldable (?:pub )?(\S+) :', text, re.M)]
    return sorted(found)

def marks(root, crate=None):
    text = without_comments(open(os.path.join(ROOT, root), encoding='utf-8').read())
    total = bool(re.search(r'^#!\[total\]$', text, re.M))
    never = total or bool(re.search(r'^#!\[never_panics\]$', text, re.M))
    core = crate == 'core' if crate else root.startswith('library/core/')
    return f'record {{ is_total = {str(total).lower()}; never_panics = {str(never).lower()}; is_core = {str(core).lower()} }}'

HEAD = '''-- Copyright 2026 Open Rattle contributors
-- SPDX-License-Identifier: Apache-2.0

'''
IMPORTS = '''use RattleClauses.Statements as Compiler
use {texts} as Texts
from RattleClauses.Functions use Marks, read_item
from RattleClauses.Readings use only
from RattleClauses.Says use Says, get, says{more}
from RattleClauses.Syntax use bool, list, nat, parameter, shared, unique, unit
from RattleGenerated.Prelude use Bool, List, refl, ℕ, ⊤{path}
from RattleOwnership.References use MutValue, RefValue
from std.Bool use false, true
from std.List use [], ◌∷◌
'''

def crates():
    return ('-- The marks of each crate\'s root.\n'
            f'abbrev pub core : Marks\ncore = {marks("library/core/src/lib.rt")}\n\n'
            f'abbrev pub shapes : Marks\nshapes = {marks("reference/clauses/crates/shapes/src/lib.rt")}\n\n')

def block():
    return 'mod _ where\n  unfolding\n' + ''.join(f'    {it}\n' for it in unfolding())

def claims():
    """Of each function: its name, its crate, and what stands before and after the text's name in the claim."""
    text = open(os.path.join(HERE, '../src/Readings.antt'), encoding='utf-8').read()
    found = SAME.findall(text)
    if len(found) != len(re.findall(r'^\S+ = record \{$', text, re.M)):
        sys.exit('chain.py cannot read all of src/Readings.antt')
    kinds = {name: f'{binders} {sort}' for name, binders, sort in
             re.findall(r'^abbrev pub (\S+) : Contract (\[.*?\]) (.*)$', text, re.M)}
    for name, binders, types, values, theirs, arguments in found:
        crate = 'core' if place(name)[0].startswith('library/core') else 'shapes'
        yield name, crate, binders, f'({types}) {kinds[name]} result {values} ({theirs})', arguments

def claim(name, text, crate, binders, rest, arguments):
    return (f'  pub {name} : {binders} →\n      Says {crate} Texts.{text} {rest}\n'
            f'  {name}{arguments} = says (get (read_item {crate} Texts.{text})) refl\n')

def main():
    with open(sys.argv[1], 'w', encoding='utf-8', newline='\n') as f:
        f.write(HEAD + '-- Written by tools/chain.py: the text of each function says what the compiler stated. Don\'t edit it.\n'
                + IMPORTS.format(texts='RattleClauses.Texts', more='', path='') + '\n' + crates() + block() + '\n')
        f.write('\n'.join(claim(name, name, *rest) for name, *rest in claims()))

if __name__ == '__main__':
    main()
