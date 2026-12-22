#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""usage: controls.py CRATE SOURCE KERNEL WORK

After mutants.py, for core and the crate `loops`: has AnTT refuse the claim about planted bugs. Two of each kind of mutant with arguments at which
the two sides differ, and the wrong texts below. For a bug `B`, `B` claims by `refl` that the checker accepts the function,
and has to be refused with TypeMismatch in `B`; `B-differs` has to be admitted, and says what the two sides give at those
arguments. A wrong text that isn't covered has `B-parses` instead, so that it isn't refused as a syntax error."""
import json, os, re, sys
from crate import *
from mutants import MODULE
from report_bodies import unfolded

SIGN, BODY = 'num-signed-signs-impl-i8-is_negative', 'self < 0'
UNCOVERED = [  # (name, what to replace in SIGN's text, by what)
    ('async', 'pub const fn', 'pub async fn'),
    ('attribute', 'pub const fn', '#[unproved] pub const fn'),
    ('reference', '(self)', '(&self)'),
    ('another-result', '-> bool', '-> u8'),
    ('another-type', 'impl i8', 'impl u8'),
    ('a-type-of-its-own', 'impl i8', 'impl Own'),
    ('generic-impl', 'impl i8', 'impl<T> i8'),
    ('generic', 'is_negative(self)', 'is_negative<T>(self)'),
    ('another-parameter', '(self)', '(self, other: i8)'),
    ('loop', BODY, 'while self < 0 {} self < 0'),
    ('break', BODY, 'while self < 0 { break; } self < 0'),
    ('labeled-continue', BODY, "'a: while self < 0 { continue 'a; } self < 0"),
    ('for', BODY, 'for i in 0..1 {} self < 0'),
    ('compound-assignment-of-a-constant', BODY, 'let x = 1_i8; x += 0_u8; self < 0'),
    ('macro-after-a-return', BODY, 'return self < 0; M! { }'),
    ('macro-after-a-return-in-a-block', BODY, '{ return self < 0; a::M! { } }'),
    ('macro-before', BODY, 'M! { } self < 0'),
    ('unknown-call', BODY, 'other(self) < 0'),
    ('call-of-itself', BODY, 'Self::is_negative(self)'),
    ('literal-too-large', BODY, 'self < 256'),
    ('literal-of-another-type', BODY, 'self < 0_u8'),
    ('item-in-a-body', BODY, 'fn f() {} self < 0'),
    ('constant-in-a-body', BODY, 'const self: i8 = 1; self < 0'),
    ('use-in-a-body', BODY, 'use a::b; self < 0'),
    ('macro', BODY, 'm!(self < 0)'),
    ('negated-twice-as-a-text', BODY, '0 < self'),
    ('a-semicolon', BODY, 'self < 0;'),
    ('an-assignment-of-a-constant', BODY, 'let x = self; x = 0; x < 0'),
    ('chained-comparison', BODY, 'self < 0 < 0'),
    ('closure', BODY, '(|x: i8| x < 0)(self)'),
    ('tuple', BODY, '(self, 0).0 < 0'),
    ('function-after-a-return', BODY, 'return self < 0; fn f() {}'),
    ('constant-after-a-return', BODY, 'return self < 0; const X: i8 = 1;'),
    ('use-after-a-return', BODY, 'return self < 0; use a::b;'),
    ('item-in-an-arm', BODY, 'if self < 0 { return true; fn f() {} } else { false }'),
    ('item-in-a-block', BODY, '{ return self < 0; fn f() {} }'),
    ('two-members', BODY, 'self < 0 } pub fn b(self) -> bool { true'),
]
ALIKE = [  # Other texts for the same MIR, which have to be accepted: so the refusals above aren't of any change at all.
    ('parentheses', BODY, '(self) < (0)'), ('return', BODY, 'return self < 0;'), ('a-let', BODY, 'let x = self; x < 0'),
    ('a-suffix', BODY, 'self < 0_i8'), ('hexadecimal', BODY, 'self < 0x0'), ('a-comment', BODY, '/* > */ self < 0 // >'),
    ('a-block', BODY, '{ self < 0 }'), ('a-hidden-variable', BODY, 'let x = 1_u8; let x = self; x < 0'),
    ('what-a-return-leaves-out', BODY, 'return self < 0; true'),
]

MACHINE = """abbrev program : Program
program = record {
  declarations = record {
    target = x86_64;
    limits = record { max_type_depth = 8 };
    types = λ _. none;
    impls = λ _. none;
    any_trait = 0;
    thread_locals = λ _. none;
  };
  functions = λ id. function_of id mir;
  statics = [];
  system_calls = λ _. none;
  foreign = no_foreign_code;
}

abbrev program-of-constants : Program
program-of-constants = record program { functions = λ id. function_of id constant-mir }

-- SIGN's body, and in its place one that isn't covered.
abbrev with_body : Mir.Body → Function
with_body body = record {
  generics = record { parameter_count = 0; terms = [] };
  parameters = [ Mir.int i8 ];
  result = Mir.bool;
  variables = [];
  body = body;
}

"""
ROUNDS = """abbrev rounds-64 : Fuel
rounds-64 = record { count = 64; faults = false }

"""
LOOP_ENDS = """
  -- With enough rounds the tree ends in the value of the text, and in no other.
  pub gcd-ends : (f : Function) → function_of GCD mir ≡ some f →
      Ends program (enter program (Operations.call (record { id = GCD; generic_args = [] }) [ int Mir.u64 (pos 12), int Mir.u64 (pos 18) ] (result_type program f)))
        (ok (int Mir.u64 (pos 6)))
  gcd-ends f listed = loops-denoted program refl (λ id f e. e) passes GCD f listed refl _ refl [ int Mir.u64 (pos 12), int Mir.u64 (pos 18) ]
    (refl, (refl, tt)) refl 4 (length checked) grind (ok (int Mir.u64 (pos 6))) refl λ p. grind

  pub gcd-another-value : (f : Function) → function_of GCD mir ≡ some f →
      Ends program (enter program (Operations.call (record { id = GCD; generic_args = [] }) [ int Mir.u64 (pos 12), int Mir.u64 (pos 18) ] (result_type program f)))
        (ok (int Mir.u64 (pos 3)))
  gcd-another-value f listed = loops-denoted program refl (λ id f e. e) passes GCD f listed refl _ refl [ int Mir.u64 (pos 12), int Mir.u64 (pos 18) ]
    (refl, (refl, tt)) refl 4 (length checked) grind (ok (int Mir.u64 (pos 3))) refl λ p. grind

  -- Three rounds are what it takes, and the test after them needs one more.
  pub gcd-too-few-rounds : run_source bits64 members constants functions (record { count = 3; faults = false }) (length checked) GCD
      [ int Mir.u64 (pos 12), int Mir.u64 (pos 18) ] ≡ RattleValidate.Result.unsupported
  gcd-too-few-rounds = refl

  pub gcd-of-too-few : run_source bits64 members constants functions (record { count = 3; faults = false }) (length checked) GCD
      [ int Mir.u64 (pos 12), int Mir.u64 (pos 18) ] ≡ ok (int Mir.u64 (pos 6))
  gcd-of-too-few = refl

  -- A loop that is never left has no value, whatever the number of rounds.
  pub waits-ends : run_source bits64 members constants functions rounds-64 (length checked) WAITS [ int Mir.u32 (pos 1) ] ≡ ok (int Mir.u32 (pos 1))
  waits-ends = refl

  pub waits-runs-out : run_source bits64 members constants functions rounds-64 (length checked) WAITS [ int Mir.u32 (pos 1) ]
      ≡ RattleValidate.Result.unsupported
  waits-runs-out = refl

  pub waits-or-faults : run_source bits64 members constants functions (record { count = 64; faults = true }) (length checked) WAITS [ int Mir.u32 (pos 1) ]
      ≡ faulted
  waits-or-faults = refl

  -- The claim for functions without loops isn't there for one that has some.
  pub waits-has-no-loop : check_entry bits64 members constants functions false (without WAITS checked)
      (RattleBodies.Program.entry_of WAITS functions) (function_of WAITS mir) ≡ true
  waits-has-no-loop = refl
"""
ENDS = """
  pub machine-ends : (f : Function) → function_of NUMBER mir ≡ some f →
      ¬ (ok (bool true) ≡ RattleValidate.Result.unsupported)
        × Ends program (enter program (Operations.call (record { id = NUMBER; generic_args = [] }) [ int i8 (negsuc 0) ] (result_type program f)))
            (ok (bool true))
  machine-ends f listed =
      denoted program refl (λ id f e. e) straight-passes NUMBER f listed refl _ refl [ int i8 (negsuc 0) ] (refl, tt) refl 0 (length straight) grind
        (ok (bool true)) refl

  pub machine-other-value : (f : Function) → function_of NUMBER mir ≡ some f →
      ¬ (ok (bool false) ≡ RattleValidate.Result.unsupported)
        × Ends program (enter program (Operations.call (record { id = NUMBER; generic_args = [] }) [ int i8 (negsuc 0) ] (result_type program f)))
            (ok (bool false))
  machine-other-value f listed =
      denoted program refl (λ id f e. e) straight-passes NUMBER f listed refl _ refl [ int i8 (negsuc 0) ] (refl, tt) refl 0 (length straight) grind
        (ok (bool false)) refl

  -- A constant's tree, for the one of number CONSTANT.
  pub machine-constant : (f : Function) → function_of CONSTANT constant-mir ≡ some f →
      Ends program-of-constants (enter program-of-constants (Operations.call (record { id = CONSTANT; generic_args = [] }) [] (result_type program-of-constants f)))
        (ok (CONSTANT-VALUE))
  machine-constant f listed = constants-denoted program-of-constants refl (λ id f e. e) CONSTANT f listed _ refl

  pub machine-constant-other : (f : Function) → function_of CONSTANT constant-mir ≡ some f →
      Ends program-of-constants (enter program-of-constants (Operations.call (record { id = CONSTANT; generic_args = [] }) [] (result_type program-of-constants f)))
        (ok (CONSTANT-OTHER))
  machine-constant-other f listed = constants-denoted program-of-constants refl (λ id f e. e) CONSTANT f listed _ refl

  pub machine-out-of-range : AllInRange [ int i8 (pos 200) ]
  machine-out-of-range = (refl, tt)

  pub machine-loop : is_plain (with_body (Mir.seq (Mir.loop Mir.skip) Mir.skip)) ≡ true
  machine-loop = refl

  pub machine-unreachable : is_plain (with_body (Mir.seq (Mir.loop (Mir.seq Mir.unreachable Mir.skip)) Mir.skip)) ≡ true
  machine-unreachable = refl

  pub machine-memory : is_plain (with_body (Mir.seq (Mir.assign 0 (Mir.address_of (Mir.deref (Mir.copy 0) Mir.bool))) Mir.skip)) ≡ true
  machine-memory = refl
"""
IMPORTS = """from RattleBodies.Steps use Fuel
from RattleBodies.Denotes use is_plain, result_type
from RattleBodies.Ends use Ends
from RattleBodies.Range use AllInRange
from RattleCrate.Passes use constants-denoted, denoted, loops-denoted, passes, straight, straight-passes
use RattleDenotation.Operations as Operations
from RattleDenotation.Program use Program, enter, no_foreign_code
from RattleLanguage.Target use x86_64
"""

def main():
    crate, source, kernel, work = sys.argv[1:]
    library = Library(Crate(source), Kernel(kernel, crate))
    planted = json.load(open(os.path.join(work, 'planted.json'), encoding='utf-8'))
    out, claims, wanted = [], [], {}
    def claim(name, fns, code, number):
        claims.append(f'\n  pub {name} : check_entry bits64 members constants {fns} true (without {number} checked)\n      '
                      f'(RattleBodies.Program.entry_of {number} {fns}) (function_of {number} {code}) ≡ true\n  {name} = refl\n')
    for kind, them in planted.items():
        for k, (function, new, verdict) in enumerate(them):
            side = kind.split(':')[0]
            name = re.sub(r'\W+', '-', kind.replace('&&', 'and').replace('||', 'or').replace('!', 'not').replace('`-`', 'minus')).strip('-') + f'-{k}'
            number = library.number(function)
            out.append(f'-- {function}\nabbrev pub {name}-new : ' + ('Function' if side == 'MIR' else 'Text') + f'\n{name}-new = ' + (new if side == 'MIR' else as_text(new.encode())) + '\n\n')
            fns = 'functions' if side == 'MIR' else f'(with_text {number} {name}-new functions)'
            code = 'mir' if side == 'text' else f'(with_mir {number} {name}-new mir)'
            claim(name, fns, code, number)
            wanted[name] = False
            # mismatch (ARGUMENTS) (ok V) faulted
            parts, depth, word = [], 0, ''
            for c in verdict[len('mismatch '):].replace('std.', '') + ' ':
                depth += (c in '([') - (c in ')]')
                if c == ' ' and not depth: parts.append(word); word = ''
                else: word += c
            args, a, b = [it for it in parts if it]
            claims.append(f'\n  pub {name}-differs : (run_source bits64 members constants {fns} rounds-64 (suc (length checked)) {number} {args} ≡ {a}) ×\n'
                          f'      (run_mir bits64 members constants {fns} {code} rounds-64 (suc (length checked)) {number} {args} ≡ {b})\n  {name}-differs = (refl, refl)\n')
            wanted[f'{name}-differs'] = True
    is_core = crate == 'core'
    text, number = (library.entry(SIGN)[0][0], library.number(SIGN)) if is_core else ('', 0)
    for them, good in ((UNCOVERED, False), (ALIKE, True)) if is_core else ():
        for name, old, new in them:
            if text.count(old) != 1: sys.exit(f'{name}: the text has {old!r} {text.count(old)} times')
            name = f'text-{name}' if not good else f'alike-{name}'
            out.append(f'abbrev pub {name}-new : Text\n{name}-new = {as_text(text.replace(old, new).encode())}\n\n')
            claim(name, f'(with_text {number} {name}-new functions)', 'mir', number)
            wanted[name] = good
            if not good:
                claims.append(f'\n  pub {name}-parses : elim (file {name}-new) as (λ _. Bool) [ none ↦ false | some _ ↦ true ] ≡ true\n  {name}-parses = refl\n')
                wanted[f'{name}-parses'] = True
    head = MODULE.replace('MORE ++ ', '').replace('constant_by_text, eq_result, function_of, is_listed, stage_of', 'constant_by_text, eq_result, function_of, is_listed, run_mir, run_source, stage_of')
    head = head.replace('from std.Bool use cond, not, true, ◌&&◌', 'from std.Bool use Bool, cond, false, not, true, ◌&&◌').replace('from std.List', 'from Rattle.syntax.specs.Grammar use file\nfrom RattleLanguage.Value use bool, int\nfrom RattleValidate.Result use faulted\nfrom std.List', 1)
    head = head.replace('\n-- The methods that', 'from std.Path use refl, ◌≡◌\n\n-- The methods that', 1)
    # MIR's own semantics, in a program of these functions on x86-64: the tree of SIGN ends in `true` at -1, and in no other value.
    out.append(ROUNDS)
    out.append(MACHINE.replace('NUMBER', str(number)))
    if is_core:
        claims.append(ENDS.replace('NUMBER', str(number)).replace('CONSTANT-VALUE', 'int Mir.u32 (pos 4913933)').replace('CONSTANT-OTHER', 'int Mir.u32 (pos 4913934)')
                      .replace('CONSTANT', str(library.number('num-elementary-lanes-pairs-FIRST_TO_ONE'))))
        wanted.update({'machine-ends': True, 'machine-constant': True, 'machine-constant-other': False, 'machine-other-value': False, 'machine-out-of-range': False, 'machine-loop': True, 'machine-unreachable': False, 'machine-memory': False})
    else:
        claims.append(LOOP_ENDS.replace('GCD', str(library.number('gcd'))).replace('WAITS', str(library.number('waits'))))
        wanted.update({'gcd-ends': True, 'gcd-another-value': False, 'gcd-too-few-rounds': True, 'gcd-of-too-few': False, 'waits-ends': False, 'waits-runs-out': True, 'waits-or-faults': True, 'waits-has-no-loop': False})
    write(work, 'Controls', head.replace('from RattleIntegers', IMPORTS + 'from RattleIntegers', 1) + ''.join(out) + unfolded() + ''.join(claims))
    write(work, 'Lib', ''.join(f'pub mod {it}\n' for it in ['Crate', 'Passes', 'Controls']))
    done = antt(work, 'check', '--no-advice', 'src/Controls.antt').stdout
    with open(os.path.join(work, 'controls.txt'), 'w', encoding='utf-8') as f: f.write(done)
    refused = dict((m[2] or m[3], m[1]) for m in re.finditer(r'^src/Controls\.antt:\d+:\d+: (\w+): (?:in `([^`]+)`|[^\n]*\(in `([^`]+)`\))', done, re.M) if m[1] != 'warning')
    wrong = [f'{name}: refused, and has to be admitted' for name, good in wanted.items() if good and name in refused]
    wrong += [f'{name}: {refused.get(name, "admitted")}, and has to be refused with TypeMismatch' for name, good in wanted.items() if not good and refused.get(name) != 'TypeMismatch']
    wrong += [f'{name}: refused, and is no control' for name in refused if name not in wanted]
    bad = sum(not good for good in wanted.values())
    count = re.search(r'^src/Controls\.antt: (\d+) declaration\(s\) admitted, (\d+) rejected, 0 with holes', done, re.M)
    if not count or int(count[2]) != bad: wrong.append(f'{count and count[0]}, and not {bad} rejected\n{done[:2500]}')
    if wrong: print('\n'.join(wrong)); sys.exit(1)
    pairs = sum(name.endswith('-differs') for name in wanted)
    print(f'{bad} of {bad} planted bugs refused, {pairs} of them with arguments at which the two sides differ; {sum(good for name, good in wanted.items() if name.startswith("alike-"))} texts that mean the same accepted')

if __name__ == '__main__':
    main()
