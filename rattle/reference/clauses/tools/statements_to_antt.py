#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""usage: statements_to_antt.py MODULE.antt KERNEL.txt...

Writes the contracts in the printed kernel terms as AnTT source, one `Statement` for each function. Not trusted:
tools/compare_statements.py prints the module again and compares the kernel's terms with the compiler's.
"""
import os, sys
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.setrecursionlimit(10000)
from statements import Contracts, statement

HEAD = '''-- Copyright 2026 Open Rattle contributors
-- SPDX-License-Identifier: Apache-2.0

-- Written by tools/statements_to_antt.py from the compiler's own terms in data/. Don't edit it:
-- tools/check_statements.sh prints each statement again and compares it with the compiler's.
from RattleClauses.Meaning use Statement
from RattleGenerated.Logic.Claims use AllOf, AnyOf
from RattleGenerated.Prelude use
    Bool, List, false, length, max, min, true, ℕ, ⊤, ◌%◌, ◌*◌, ◌+◌, ◌-◌, ◌/◌, ◌<◌, ◌>◌, ◌^◌, ◌≡◌, ◌≢◌, ◌≤◌, ◌≥◌,
    ◌⊎◌
from RattleOwnership.Formula.Forms use Never, Trivial
from RattleOwnership.References use MutValue, RefValue
from std.List use [], ◌∷◌
'''

def listed(parts):
    return '[ ' + ', '.join(f'("{name}", {text})' for name, text in parts) + ' ]' if parts else '[]'

def source(it):
    binders = [b for b in it.binders] + [('result', it.result)]
    names = ' '.join(name for name, _ in binders)
    types = ' '.join(f'({name} : {text})' for name, text in binders)
    return f'''
abbrev pub {it.name} : {types} → Statement
{it.name} {names} = record {{
  requires = {listed(it.requires)};
  ensures = {listed(it.ensures)};
  ends = {it.ends};
  panics = {it.panics};
}}
'''

def main():
    out, paths = sys.argv[1], sys.argv[2:]
    text = HEAD
    for path in paths:
        contracts = Contracts([path])
        for function in contracts.functions():
            text += source(statement(contracts, function))
    with open(out, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)

if __name__ == "__main__":
    main()
