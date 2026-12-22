#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Planted faults: each is one wrong rule in a copy of the kernel, and the comparison with the Rust kernels has to see it.

    python3 tools/controls.py BUILD             BUILD SOURCE OUTPUT makes a program from a copy of this folder
    python3 tools/controls.py BUILD fence conv  only the faults whose group is named

A fault is caught if a file that the clean kernel answers as the reference does gets the wrong yes or no, a crash or a limit, or, where the
file is one of tests/ or a fixture whose header names it, another kind of refusal. The clean kernel has to pass first. A fault that nothing sees is
a survivor, and a test that is owed. A fault that does not build is an error of this list and fails the run.
"""

import functools
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import compare
import fixtures as f

HERE = f.HERE.parent
# Where programs are built: SCRATCH may be a file system from which nothing is run
PROGRAMS = Path(os.environ.get("PROGRAMS", Path(tempfile.gettempdir()) / "rattle-kernel-programs"))

# (group, file, exact text, replacement, what is wrong); the text stands there once
CONTROLS = [
    # The fence: what it holds back is asked for those files alone that the clean kernel calls unsupported and the reference refuses
    ("fence", "fragment.rt", "FENCE", "", "nothing is refused by the fence"),
    ("scope", "scope.rt", 'self.locals.push(if x == "_" { None } else { Some(x.to_string()) })', "self.locals.push(Some(x.to_string()))", "`_` binds a name"),
    ("scope", "scope.rt", "self.locals.push(Some(x.to_string()))\n    }\n\n    fn forget", 'self.locals.push(if x == "_" { None } else { Some(x.to_string()) })\n    }\n\n    fn forget', "a field named `_` does not bind"),
    ("scope", "scope.rt", "if left == 0 {", "if true {", "`x@k` is x"),
    ("scope", "scope.rt", "Err(_) => return Err(Fault::No(\"UnboundName\")),", "Err(_) => {}", "`x@k` past every binding is the item x"),
    ("scope", "scope.rt", "self.names.label(&k.to_string())", 'self.names.label("0")', "every part of a product has one label"),
    ("scope", "scope.rt", 'self.bind("_");\n        }', "self.bind(&xs[0]);\n        }", "the first name of a group is in scope in the type of the next"),
    ("scope", "scope.rt", "if level::is_small(&l) { Ok(l) }", "if true { Ok(l) }", "a level of any size"),
    ("scope", "scope.rt", "RawLevel::Plus(a, n) => Ok(level::plus(&self.level_of(a)?, *n as u64)),", "RawLevel::Plus(a, _) => self.level_of(a),", "`ℓ + n` is ℓ"),
    ("load", "load.rt", "is_taken_by_the_kernel(x) || names.is_taken(x)", "is_taken_by_the_kernel(x)", "two items of one name"),
    ("load", "load.rt", "    new_name(names, x, Named::Definition(id))?;", "    let _ = new_name(names, x, Named::Definition(id));", "a definition whose name is taken is admitted"),
    ("fence", "scope.rt", 'x == "Prim" || x.starts_with("Prim.")', "false", "a user's name under Prim"),
    # Levels
    ("level", "level.rt", "offsets.push((a.offsets[i].0, larger(a.offsets[i].1, b.offsets[j].1)));", "offsets.push((a.offsets[i].0, a.offsets[i].1));", "the join takes the left offset"),
    ("level", "level.rt", "constant: larger(a.constant, b.constant)", "constant: a.constant", "the join takes the left constant"),
    ("level", "level.rt", "offsets.push(b.offsets[j]);\n            j += 1;", "j += 1;", "the join drops the right side's parameters"),
    ("level", "level.rt", "offsets.push(a.offsets[i]);\n            i += 1;", "i += 1;", "the join drops the left side's parameters"),
    ("level", "level.rt", "offsets.push((pair.0, pair.1 + n));", "offsets.push((pair.0, pair.1));", "`+ n` misses the parameters"),
    ("level", "level.rt", "constant: l.constant + n, offsets", "constant: l.constant, offsets", "`+ n` misses the constant"),
    ("level", "level.rt", "&plus(&args[pair.0 as usize], pair.1)", "&args[pair.0 as usize]", "an instance loses the offset"),
    ("level", "level.rt", "let mut sum = constant(l.constant);", "let mut sum = constant(0);", "an instance loses the constant"),
    ("level", "level.rt", "equal(&max(a, b), b)", "a.constant <= b.constant", "≤ compares the constants alone"),
    ("level", "level.rt", "equal(&max(a, b), b)", "equal(&max(a, b), a)", "≤ is ≥"),
    ("level", "level.rt", "#[derive(Clone, PartialEq, Debug)]\npub struct Level {", "impl PartialEq for Level {\n    fn eq(&self, other: &Level) -> bool {\n        self.constant == other.constant\n    }\n}\n\n#[derive(Clone, Debug)]\npub struct Level {", "levels are equal if the constants are"),
    # Terms
    ("term", "term.rt", "Term::Lam(_, b) | Term::Cube(b) => facts.child(b, 1),", "Term::Lam(_, b) | Term::Cube(b) => facts.child(b, 2),", "a λ hides one bound variable too many"),
    ("term", "term.rt", "Term::Lam(sort, b) => Term::Lam(*sort, walk(put, b, depth + 1)),", "Term::Lam(sort, b) => Term::Lam(*sort, walk(put, b, depth)),", "substitution does not count a λ"),
    ("term", "term.rt", "Term::Pi(walk(put, a, depth), walk(put, b, depth + 1))", "Term::Pi(walk(put, a, depth), walk(put, b, depth))", "substitution does not count a function type"),
    ("term", "term.rt", "walk(put, u, depth + 1))", "walk(put, u, depth))", "substitution does not count a `let`"),
    ("term", "term.rt", "walk(put, &fields[k].1, depth + k as u32)", "walk(put, &fields[k].1, depth)", "substitution does not count the earlier fields"),
    ("term", "term.rt", "values[(*i - depth) as usize].clone()", "values[0].clone()", "every bound variable is the innermost"),
    ("term", "term.rt", "Put::Variable(x, _) => t.free <= *x,", "Put::Variable(_, _) => true,", "the variable of a `let` stays in the type"),
    ("term", "term.rt", "Term::Def(d, ls) => Term::Def(*d, put_levels(put, ls)),", "Term::Def(d, ls) => Term::Def(*d, ls.clone()),", "a definition's levels are not instantiated"),
    ("term", "term.rt", "Term::Record(r, ls) => Term::Record(*r, put_levels(put, ls)),", "Term::Record(r, ls) => Term::Record(*r, ls.clone()),", "a record's levels are not instantiated"),
    # Evaluation
    ("eval", "eval.rt", "if field.0 == *label {", "if true {", "a projection of a literal takes the last field"),
    ("eval", "eval.rt", "values.push(before[k - 1 - i].clone());", "values.push(before[i].clone());", "the earlier fields in the wrong order"),
    ("eval", "eval.rt", "if outside.len() != record.params {", "if outside.len() > record.params {", "a record without all of its parameters has fields"),
    ("eval", "eval.rt", "fields.push((field.0, at_levels(&field.1, levels)));", "fields.push((field.0, field.1.clone()));", "a declared field's levels are not instantiated"),
    ("eval", "eval.rt", "Some(body) => at_levels(body, levels),", "Some(body) => if levels.len() == 4294967295 { t.clone() } else { body.clone() },", "δ does not instantiate the levels"),
    # Conversion
    ("conv", "conv.rt", "if a[i] != b[i] {", "if false {", "level arguments are not compared"),
    ("conv", "conv.rt", "(Term::Type(l), Term::Type(k)) => Ok(l == k),", "(Term::Type(l), Term::Type(k)) => Ok(crate::level::at_most(l, k)),", "universes are cumulative"),
    ("conv", "conv.rt", "(Term::Type(l), Term::Type(k)) => Ok(l == k),", "(Term::Type(_), Term::Type(_)) => Ok(true),", "every universe is every other"),
    ("conv", "conv.rt", "if !self.equal_types(a1, b1)? {", "if false {", "the domains are not compared"),
    ("conv", "conv.rt", "self.equal_types(&instantiate(a2, &x), &instantiate(b2, &x))?", "true", "the codomains are not compared"),
    ("conv", "conv.rt", "if fields.len() != others.len() {", "if fields.len() > others.len() {", "a record type is equal to a longer one"),
    ("conv", "conv.rt", "fields[k].0 == others[k].0 && self.equal_types(&ty, &other)?", "self.equal_types(&ty, &other)?", "the labels of record types are not compared"),
    ("conv", "conv.rt", "fields[k].0 == others[k].0 && self.equal_types(&ty, &other)?", "fields[k].0 == others[k].0", "the field types are not compared"),
    ("conv", "conv.rt", "values.insert(0, x);", "values.push(x);", "record types are compared with the earlier fields in the wrong order"),
    ("conv", "conv.rt", "if !self.equal(&record.of(k, a), &proj(a, label), &proj(b, label))? {", "if k == 0 && !self.equal(&record.of(k, a), &proj(a, label), &proj(b, label))? {", "η compares the first field alone"),
    ("conv", "conv.rt", "if !self.equal(&record.of(k, a), &proj(a, label), &proj(b, label))? {", "if k + 1 == record.fields.len() && !self.equal(&record.of(k, a), &proj(a, label), &proj(b, label))? {", "η compares the last field alone"),
    ("conv", "conv.rt", "(Term::Free(x), Term::Free(y)) if x == y =>", "(Term::Free(x), Term::Free(_)) =>", "every variable is every other"),
    ("conv", "conv.rt", "if d == e && same_levels(ls, ks) => {\n                Ok(Some(at_levels(&self.definitions", "if d == e => {\n                Ok(Some(at_levels(&self.definitions", "one definition at two levels"),
    ("conv", "conv.rt", "if r == q && same_levels(ls, ks) =>", "if r == q =>", "one record at two levels"),
    ("conv", "conv.rt", "if r == q && same_levels(ls, ks) =>", "if same_levels(ls, ks) =>", "every declared record is every other"),
    ("conv", "conv.rt", "                if !self.equal_arguments(domain, x, y)? {", "                if false {", "the arguments of a stuck application are not compared"),
    ("conv", "conv.rt", "(Term::Proj(r, label), Term::Proj(s, other)) if label == other =>", "(Term::Proj(r, label), Term::Proj(s, _)) =>", "the labels of stuck projections are not compared"),
    ("conv", "eval.rt", "                let k = record.find(*label)?;\n", "                let k = 0 * record.find(*label)?;\n", "a stuck projection has the first field's type"),
    ("conv", "conv.rt", "Ok(Some(instantiate(codomain, x)))", "Ok(Some(codomain.clone()))", "a stuck application's type keeps the bound variable"),
    # Typing
    ("check", "check.rt", "Term::Type(l) => Ok(universe(level::plus(l, 1))),", "Term::Type(l) => Ok(universe(l.clone())),", "Type is in Type"),
    ("check", "check.rt", "(Some(l), Some(k)) => Some(level::max(&l, &k)),", "(Some(l), Some(_)) => Some(l),", "a function type is at its domain's level"),
    ("check", "check.rt", "(Some(l), Some(k)) => Some(level::max(&l, &k)),", "(Some(_), Some(k)) => Some(k),", "functions are impredicative"),
    ("check", "check.rt", "                self.check_argument(x, domain)?;\n", "", "an argument is not checked"),
    ("check", "check.rt", "        let _ = self.sort_of(a)?;\n        self.check(value, a)?;", "        self.check(value, a)?;", "a `let`'s type is not checked"),
    ("check", "check.rt", "        let _ = self.sort_of(a)?;\n        self.check(value, a)?;", "        let _ = self.sort_of(a)?;", "a `let`'s value is not checked"),
    ("check", "check.rt", "                let _ = self.sort_of(a)?;\n                self.check(t, a)?;", "                self.check(t, a)?;", "the type of `the` is not checked"),
    ("check", "check.rt", "self.check(t, a)?;\n                Ok(a.clone())", "Ok(a.clone())", "the term of `the` is not checked"),
    ("check", "check.rt", 'if !distinct(fields) {\n                    return Err(Fault::No("InvalidRecordType"));\n                }', "", "a record type with one label twice"),
    ("check", "check.rt", "        for j in 0..i {\n            if labels[i]", "        for j in (if i > 0 { i - 1 } else { 0 })..i {\n            if labels[i]", "labels are compared with the one before alone"),
    ("check", "check.rt", "sum = level::max(&sum, &l);", "sum = l;", "a record type is at its last field's level"),
    ("class", "class.rt", "if levels.len() == wanted {", "if levels.len() >= wanted {", "too many levels"),
    ("check", "check.rt", "if literal.len() != record.fields.len() {", "if literal.len() > record.fields.len() {", "a literal may leave out the last fields"),
    ("check", "check.rt", "if literal[k].0 != record.fields[k].0 {", "if false {", "a literal's labels are not compared"),
    ("check", "check.rt", "self.check(&literal[k].1, &record.in_literal(k, literal))?;", "if k == 0 {\n                self.check(&literal[k].1, &record.in_literal(k, literal))?;\n            }", "only a literal's first field is checked"),
    ("check", "check.rt", "if self.equal_types(&found, ty)? {", "if true {", "the type that is found is not compared"),
    # Data: the shape of a declaration
    ("signature", "signature.rt", "external(index, signature, fields, domains.len())?;", "", "a recursive field's index may mention anything"),
    ("signature", "signature.rt", "external(&domains[k], signature, fields, k)?;", "", "a sort to the left of an arrow"),
    ("signature", "signature.rt", "external(a, signature, &fields, 0)?;", "", "a sort anywhere in a field's type"),
    ("signature", "signature.rt", "external(index, signature, &fields, 0)?;", "", "the target's index may mention anything"),
    ("signature", "signature.rt", "Term::Sort(s, _) | Term::Elim(s, _) => *s < first_sort,", "Term::Sort(s, _) | Term::Elim(s, _) => *s != first_sort,", "only the first sort is kept out"),
    ("signature", "signature.rt", "fields[fields.len() - 1 - past].recursive.is_none()", "true", "a field's type may mention a recursive field"),
    ("signature", "signature.rt", "inside + part.1", "inside", "the binders inside of a field's type are not counted"),
    ("signature", "signature.rt", "*k as usize == depth + np - 1 - i", "*k as usize >= depth", "the parameters may vary"),
    ("signature", "signature.rt", "if first != l {", "if false {", "sorts in two universes"),
    ("signature", "signature.rt", "twice = twice || x == y;", "", "a declaration may give one name twice"),
    ("signature", "signature.rt", "(is_sort && names.is_taken(x))", "false", "a sort may be named like a constructor"),
    ("scope", "scope.rt", "if self.levels(ls)? != self.own_levels() {", "if false {", "a sort in its declaration at other levels"),
    ("scope", "scope.rt", "Some(all) if all.len() == 1 => Ok(Some(all[0])),", "Some(all) if all.len() > 0 => Ok(Some(all[0])),", "a name of two constructors is the first's"),
    ("scope", "scope.rt", "if constructor.sort == sort {", "if true {", "`X.c` is any constructor c"),
    ("scope", "scope.rt", "arguments.len() == c.fields", "arguments.len() <= c.fields", "a constructor without its last fields"),
    ("load", "load.rt", "is_taken_by_the_kernel(x) || names.is_taken(x)", "is_taken_by_the_kernel(x) || names.items.get(x).is_some()", "an item may be named like a constructor"),
    # Data: its typing
    ("data", "data.rt", "if !level::at_most(&l, bound) {", "if false {", "fields of any size"),
    ("data", "data.rt", "self.check(&t, &instantiate_all(&telescope[k], &values))?;", "", "an index is not checked"),
    ("data", "data.rt", "self.fitting(&r.domains, &signature.level, &mut inside)?;", "let _ = self.assume_all(&r.domains, &inside);\n                    inside = reversed(&self.assume_all(&r.domains, &values));\n                    for v in &values {\n                        inside.push(v.clone());\n                    }", "infinitary domains are not checked"),
    ("data", "data.rt", "self.fitting(indices, &signature.level, &mut params.clone())?;", "", "index telescopes are not checked"),
    ("data", "data.rt", "let _ = self.is_type(&ty)?;\n            let x = self.assume(&ty);\n            params", "let x = self.assume(&ty);\n            params", "parameters are not checked"),
    ("data", "data.rt", "self.check_indices(&constructor.target, &values, &signature.sorts[sort], params)", "Ok(())", "the target's indices are not checked"),
    ("data", "data.rt", "self.check_indices(&r.indices, &inside, &signature.sorts[sort], params)?;", "", "a recursive field's indices are not checked"),
    ("data", "data.rt", "if self.constructors[constructor as usize].sort != s {", "if self.data_of(self.constructors[constructor as usize].sort).first_sort != self.data_of(s).first_sort {", "a constructor is of any sort of its declaration"),
    ("data", "data.rt", "self.check(&fields[k], &types[k])?;", "", "a constructor's fields are not checked"),
    ("data", "data.rt", "if self.equal_types(&target, ty)? { Ok(()) }", "if true { Ok(()) }", "a constructor's indices are not compared"),
    ("data", "data.rt", "self.data_of(s).constructors == 0 && self.data_of(s).is_plain", "self.data_of(s).constructors == 0", "E5 with indices"),
    ("data", "data.rt", "self.data_of(s).constructors == 0 && self.data_of(s).is_plain", "self.data_of(s).is_plain", "E5 with constructors"),
    ("data", "data.rt", "is_plain = is_plain && signature.sorts[k].len() == 0;", "is_plain = signature.sorts[k].len() == 0;", "E5 looks at the last sort alone"),
    ("data", "data.rt", "(constructor - d.first_constructor) as usize", "0", "ι takes the first method"),
    ("data", "data.rt", "&at_levels(&c.fields[k].ty, levels), &values", "&c.fields[k].ty, &values", "a field's type keeps the declaration's levels"),
    ("data", "data.rt", "let index = at_levels(index, &levels[0..levels.len() - 1]);", "", "a hypothesis's index keeps the declaration's levels"),
    ("data", "data.rt", "Term::Elim(r.sort, levels.to_vec())", "Term::Elim(self.data_of(r.sort).first_sort, levels.to_vec())", "a hypothesis is by the first sort's eliminator"),
    ("data", "data.rt", "t = app(&t, &self.hypothesis(r, levels, shared, &values, &fields[k]));", "t = app(&t, &fields[k]);", "ι passes the field for its hypothesis"),
    ("data", "data.rt", "(n - 1 - i) as u32", "i as u32", "a hypothesis's variables in the other order"),
    ("data", "data.rt", "&motives[(r.sort - first_sort) as usize]", "&motives[0]", "a hypothesis is of the first motive"),
    ("data", "data.rt", "&motives[(c.sort - first_sort) as usize]", "&motives[0]", "a method is of the first motive"),
    ("data", "data.rt", "let _ = self.assume(&hypothesis);", "", "a method has no hypothesis"),
    ("data", "data.rt", "level::param(signature.levels as u32)", "signature.level.clone()", "the motives are at the declaration's level"),
    ("conv", "conv.rt", "return if c == e { self.equal", "return if fields.len() == others.len() { self.equal", "two constructors are equal"),
    ("conv", "conv.rt", "if !self.equal(&types[k], &fields[k], &others[k])? {", "if k + 1 == fields.len() && !self.equal(&types[k], &fields[k], &others[k])? {", "a constructor's last field alone is compared"),
    ("conv", "conv.rt", "if s == q && same_levels(ls, ks) => {\n                Ok(Some(at_levels(&self.sorts[*s as usize].ty", "if same_levels(ls, ks) => {\n                Ok(Some(at_levels(&self.sorts[*s as usize].ty", "every sort is every other"),
    ("conv", "conv.rt", "if s == q && same_levels(ls, ks) => {\n                Ok(Some(at_levels(&self.sorts[*s as usize].ty", "if s == q => {\n                Ok(Some(at_levels(&self.sorts[*s as usize].ty", "one sort at two levels"),
    ("conv", "conv.rt", "if s == q && same_levels(ls, ks) => {\n                Ok(Some(at_levels(&self.sorts[*s as usize].eliminator", "if same_levels(ls, ks) => {\n                Ok(Some(at_levels(&self.sorts[*s as usize].eliminator", "every eliminator is every other"),
    ("class", "class.rt", "self.data_of(*s).levels + 1, levels", "self.data_of(*s).levels, levels", "an eliminator without the motives' level"),
    # Declarations
    ("declare", "load.rt", "let _ = self.sort_of(&ty)?;\n", "", "a definition's type is not checked"),
    ("declare", "load.rt", "self.check(body, &ty)?;\n", "let _ = body;\n", "a definition's body is not checked"),
    ("declare", "load.rt", "if !distinct(&all) {", "if !distinct(&new.fields) {", "a field may have a parameter's name"),
    ("declare", "load.rt", "if !distinct(&all) {", "if !distinct(&new.params) {", "two fields of a declared record of one name"),
    ("declare", "load.rt", "if !level::at_most(&least, &new.level) {", "if false {", "a record in too small a universe"),
    ("declare", "load.rt", "let _ = self.telescope(&new.params, &mut values)?;", "for param in &new.params {\n            let ty = crate::term::instantiate_all(&param.1, &values);\n            let x = self.assume(&ty);\n            values.insert(0, x);\n        }", "a declared record's parameters are not checked"),
    # Cofibrations
    ("cof", "cof.rt", "Term::And(a, b) => holds(assumed, a) && holds(assumed, b),", "Term::And(a, _) => holds(assumed, a),", "φ ∧ ψ holds if φ does"),
    ("cof", "cof.rt", "Term::Or(a, b) => holds(assumed, a) || holds(assumed, b),", "Term::Or(a, _) => holds(assumed, a),", "φ ∨ ψ holds only if φ does"),
    ("cof", "cof.rt", "Term::Bot => false,", "Term::Bot => true,", "⊥ holds"),
    ("cof", "cof.rt", "Term::Free(x) => assumed.contains(&Atom::Holds(*x)),", "Term::Free(_) => true,", "a variable of 𝔽 holds"),
    ("cof", "cof.rt", "Term::Free(x) => assumed.contains(&Atom::Holds(*x)),", "Term::Free(_) => assumed.len() > 0,", "a variable of 𝔽 holds under any hypothesis"),
    ("cof", "cof.rt", "Term::Free(x) => out.push(with(assumed, Atom::Holds(*x))),", "Term::Free(_) => out.push(assumed.to_vec()),", "a variable of 𝔽 is assumed and not known"),
    ("cof", "cof.rt", "                r = s;\n", "                return s;\n", "an equation is not followed twice"),
    ("cof", "cof.rt", "        _ => None,\n", "        _ => Some(assumed.to_vec()),\n", "0 = 1 can hold"),
    ("cof", "cof.rt", "for clause in clauses(&first, b) {", "for clause in clauses(assumed, b) {", "φ ∧ ψ is assumed as ψ"),
    ("cof", "cof.rt", "            for clause in clauses(assumed, b) {\n                add(&mut out, clause);\n            }\n        }\n        Term::Free", "        }\n        Term::Free", "φ ∨ ψ is assumed as φ"),
    ("cof", "cof.rt", "entails(assumed, phi, psi) && entails(assumed, psi, phi)", "entails(assumed, phi, psi)", "two cofibrations are equal if one entails the other"),
    ("cof", "cof.rt", "entails(assumed, phi, psi) && entails(assumed, psi, phi)", "entails(assumed, psi, phi)", "the same the other way round"),
    ("cof", "cof.rt", "phi = node(Term::And(phi, one));", "phi = one;", "a clause is written as its last atom"),
    # The walk
    ("class", "class.rt", "Class::Dimension => place == Place::Dimension || place == Place::Argument,", "Class::Dimension => true,", "a dimension may stand anywhere"),
    ("class", "class.rt", "Class::Cofibration => place == Place::Cofibration || place == Place::Argument,", "Class::Cofibration => true,", "a cofibration may stand anywhere"),
    ("class", "class.rt", "Class::Term => place != Place::Dimension && place != Place::Cofibration,", "Class::Term => true,", "a term may stand anywhere"),
    ("class", "class.rt", "Class::Proof => false,", "Class::Proof => true,", "a proof variable may stand anywhere"),
    ("class", "class.rt", "Term::Star => if place == Place::Argument { Ok(()) } else { Err(ILL_SORTED) },", "Term::Star => Ok(()),", "`*` may stand anywhere"),
    ("class", "class.rt", "Term::Interval | Term::Cofibration => if place == Place::Domain { Ok(()) } else { Err(ILL_SORTED) },", "Term::Interval | Term::Cofibration => Ok(()),", "𝕀 may stand anywhere"),
    ("class", "class.rt", "                if place != Place::Domain {\n                    return Err(ILL_SORTED);\n                }\n", "", "`[φ]` may stand anywhere"),
    ("class", "class.rt", "                if within(place) != Place::Type {\n                    return Err(ILL_SORTED);\n                }\n", "", "a subtype may stand for a term"),
    ("class", "class.rt", "if part == Place::Type { Place::Domain } else { Place::Term }", "Place::Domain", "a function type over 𝕀 may stand for a term"),
    ("class", "class.rt", "self.walk(binders, &row.1, part)?;", "self.walk(binders, &row.1, Place::Type)?;", "a component of a system of terms may be a pretype"),
    ("class", "class.rt", "self.walk_under(binders, Class::Term, 1, u, part)", "self.walk_under(binders, Class::Term, 1, u, Place::Type)", "the body of a `let` for a term may be a pretype"),
    ("class", "class.rt", "self.walk(binders, &tube.0, Place::Cofibration)?;", "", "a tube's face is not walked"),
    ("class", "class.rt", "self.walk_under(binders, Class::Dimension, 1, &tube.1, Place::Term)?;", "", "a tube is not walked"),
    ("class", "class.rt", "self.walk_under(binders, Class::Dimension, n, &row.1, Place::Term)?;", "", "what stands on a face of an extension type is not walked"),
    ("class", "class.rt", "self.walk(binders, u, Place::Term)\n            }\n            Term::Pi", "Ok(())\n            }\n            Term::Pi", "the element of a subtype is not walked"),
    ("class", "class.rt", "if levels.len() == wanted { Ok(()) }", "if true { Ok(()) }", "a constant at any number of levels"),
    ("class", "load.rt", "self.walk(&mut Vec::new(), body, Place::Term)?;", "", "no body is walked"),
    ("class", "load.rt", "self.walk(&mut Vec::new(), &ty, Place::Type)?;", "", "no type is walked"),
    ("class", "load.rt", "self.walk(&mut binders, &entry.1, Place::Term)?;", "", "no record is walked"),
    ("class", "data.rt", "        self.walk_signature(&signature)?;\n", "", "no data declaration is walked"),
    # Typing at the cube
    ("cube", "check.rt", "        self.covers(rows)?;\n                self.check_partial", "        self.check_partial", "a system need not cover"),
    ("cube", "check.rt", "                self.covers(rows)?;\n                let mut sort = None;", "                let mut sort = None;", "a system of types need not cover"),
    ("cube", "check.rt", "        self.agree(ty, rows)\n", "        Ok(())\n", "components need not agree"),
    ("cube", "check.rt", "                    self.agree_with_earlier(None, rows, i)?;\n", "", "components that are types need not agree"),
    ("cube", "check.rt", "                        if *sort.get_or_insert(found.clone()) != found {", "                        if false {", "types of different sorts in one system"),
    ("cube", "check.rt", "            self.check_under(&row.0, &row.1, ty)?;", "", "a component is not typed"),
    ("cube", "check.rt", "        for clause in clauses(&outer, phi) {\n            self.assumed = clause;\n            self.check(t, ty)?;", "        for _ in clauses(&outer, phi) {\n            self.check(t, ty)?;", "a term under a face is typed without the face"),
    ("cube", "check.rt", "if holds(&self.assumed, phi) { Ok(()) } else { Err(Fault::No(\"CofibrationNotEntailed\")) }", "Ok(())", "`*` proves everything"),
    ("cube", "check.rt", "            if row.0.free > 0 {", "            if false {", "a face of an extension type may name any dimension"),
    ("cube", "check.rt", "            if clauses(&self.assumed, &row.0).len() == 0 {", "            if false {", "a face of an extension type that cannot hold"),
    ("cube", "check.rt", "        self.check_partial(&rows, &family)?;\n        self.forget_dimensions(n);", "        self.forget_dimensions(n);", "the boundary of an extension type is not typed"),
    ("cube", "check.rt", "                    self.meet(&row.0, Some(&family), &body, &row.1)?;", "", "a cube need not meet its boundary"),
    ("cube", "check.rt", "                self.check(&body, &family)?;\n                for row", "                for row", "the body of a cube is not typed"),
    ("cube", "check.rt", "                self.meet(phi, Some(base), t, u)", "                Ok(())", "`in_s` need not meet the face"),
    ("cube", "check.rt", "                self.check(t, base)?;\n                self.meet", "                self.meet", "what `in_s` holds is not typed"),
    ("cube", "check.rt", "            Term::Sub(a, phi, u) => {\n                let _ = self.sort_of(a)?;\n                self.check_under(phi, u, a)?;", "            Term::Sub(a, _, _) => {\n                let _ = self.sort_of(a)?;", "the element of a subtype is not typed"),
    ("cube", "check.rt", "Term::Interval => *sort == BinderSort::Interval,", "Term::Interval => true,", "a λ of terms makes a function of dimensions"),
    ("cube", "check.rt", "                    Term::Interval | Term::Cofibration => None,\n                    _ => self.sort_of(a)?,", "                    Term::Interval | Term::Cofibration => Some(level::constant(0)),\n                    _ => self.sort_of(a)?,", "a function type over 𝕀 is Kan"),
    ("cube", "check.rt", "                        let _ = self.sort_of(&b)?;\n                    }\n                    self.assumed = outer;\n                    return Ok(None);", "                        let _ = self.sort_of(&b)?;\n                    }\n                    self.assumed = outer;\n                    return Ok(Some(level::constant(0)));", "a partial type is Kan"),
    ("cube", "check.rt", "                if !equivalent(&self.assumed, phi, psi) {", "                if false {", "`λ[φ].` at any `[ψ] → A`"),
    ("cube", "check.rt", "Term::Ext(n, family, _) if *n as usize == rs.len() => Ok", "Term::Ext(_, family, _) => Ok", "a cube at any number of dimensions"),
    # Typing of the Kan operations
    ("kan", "check.rt", "                self.is_kan(&instantiate(line, &z))?;", "                let _ = &z;", "the line of a `coe` is not typed"),
    ("kan", "check.rt", "                self.check(t, &instantiate(line, r))?;", "                self.check(t, &instantiate(line, s))?;", "`coe` takes an element of the far end"),
    ("kan", "check.rt", "                self.check(t, &instantiate(line, r))?;\n                Ok(instantiate(line, s))", "                self.check(t, &instantiate(line, r))?;\n                Ok(instantiate(line, r))", "`coe` stays in the near end"),
    ("kan", "check.rt", "                self.is_kan(a)?;\n", "                let _ = self.sort_of(a)?;\n", "`hcom` at a pretype"),
    ("kan", "check.rt", "                self.check(cap, a)?;\n", "", "the cap is not typed"),
    ("kan", "check.rt", "                self.check_tubes(r, a, tubes, cap)?;\n", "", "the tubes are not typed"),
    ("kan", "check.rt", "            self.meet(&tube.0, Some(ty), &instantiate(&tube.1, r), cap)?;\n", "", "a tube need not meet the cap"),
    ("kan", "check.rt", "        self.agree(ty, &tubes_at(tubes, &z))?;\n", "        let _ = &z;\n", "tubes need not agree"),
    # Their equations
    ("kan", "kan.rt", "            return Ok(Some(t.clone()));\n        }\n        let mark", "        }\n        let mark", "`coe r r` is stuck"),
    ("kan", "kan.rt", "            return Ok(Some(cap.clone()));\n        }\n", "        }\n", "`hcom r r` is stuck"),
    ("kan", "kan.rt", "            return Ok(Some(instantiate(&tube, s)));", "            return Ok(Some(instantiate(&tube, r)));", "a composite on a face is the tube's near end"),
    ("kan", "kan.rt", "coe(&z, s, line, &tube.1)", "coe(&z, r, line, &tube.1)", "`com` moves its tubes to the near end"),
    ("kan", "kan.rt", "let line = bind(&instantiate_all(b, &[coe(s, &z, a, &x), z.clone()]), mark + 1);", "let line = bind(&instantiate_all(b, &[x.clone(), z.clone()]), mark + 1);", "`coe` at a dependent function type does not move the argument along the line"),
    ("kan", "kan.rt", "app(f, &coe(s, r, a, &x))", "app(f, &x)", "`coe` at a function type does not move the argument back"),
    ("kan", "kan.rt", "let body = if rows.len() == 0 { coe(r, s, &line, &cap) } else { com", "let body = if true { coe(r, s, &line, &cap) } else { com", "`coe` at an extension type forgets the boundary"),
    ("kan", "kan.rt", "let body = if rows.len() == 0 { coe(r, s, &line, &cap) } else { com", "let body = if false { coe(r, s, &line, &cap) } else { com", "`coe` at an extension type without a face is a composite"),
    ("kan", "kan.rt", "            all.push((instantiate_all(&row.0, &values), instantiate_all(&row.1, &values)));\n", "            let _ = row;\n", "`hcom` at an extension type forgets the boundary"),
    ("kan", "kan.rt", "            fillers.push(coe(r, &z, &line, &values[k]));", "            fillers.push(values[k].clone());", "a field's line runs over fields that did not move"),
    ("kan", "kan.rt", "                by_com.push(k > 0);", "                by_com.push(false);", "a record's later fields go by `hcom`"),
    ("kan", "kan.rt", "                by_com.push(k > 0);", "                by_com.push(true);", "a record's first field goes by `com`"),
    ("kan", "kan.rt", "            by_com.push(mentions(&telescope.fields[k].1, k as u32, 0));", "            by_com.push(false);", "a constructor's dependent field goes by `hcom`"),
    ("kan", "kan.rt", "            by_com.push(mentions(&telescope.fields[k].1, k as u32, 0));", "            by_com.push(true);", "every field of a constructor goes by `com`"),
    ("kan", "kan.rt", "        return *i < inside + k;", "        return true;", "a field that names a parameter goes by `com`"),
    ("kan", "kan.rt", "                        _ => same = false,", "                        _ => {}", "a composite of different constructors computes"),
    ("kan", "kan.rt", "let face = conjunction(&clause[outer.len()..clause.len()]);", "let face = node(Term::Top);", "a tube's field holds everywhere"),
    ("kan", "kan.rt", "        if self.data_of(sort).params == 0 {\n            return Ok(Some(t.clone()));\n        }", "", "`coe` at a closed sort is stuck on a variable"),
    ("kan", "kan.rt", "        if self.data_of(sort).params == 0 {", "        if true {", "`coe` at every plain sort is the identity"),
    # Conversion and evaluation at the cube
    ("cube", "eval.rt", "    fn on_boundary(&mut self, e: &T, rs: &[T]) -> Result<Option<T>, Fault> {", "    fn on_boundary(&mut self, e: &T, rs: &[T]) -> Result<Option<T>, Fault> {\n        if self.context.len() < 4294967295 { return Ok(None); }", "a stuck cube has no boundary"),
    ("cube", "eval.rt", "    fn on_face(&mut self, t: &T) -> Result<Option<T>, Fault> {", "    fn on_face(&mut self, t: &T) -> Result<Option<T>, Fault> {\n        if self.context.len() < 4294967295 { return Ok(None); }", "a stuck `out_s` has no face"),
    ("cube", "eval.rt", "            if holds(&self.assumed, &under_dimensions(&row.0, rs)) {", "            if true {", "a stuck cube is its first face everywhere"),
    ("cube", "eval.rt", "Term::Sub(_, phi, u) if holds(&self.assumed, phi) => Ok", "Term::Sub(_, _, u) => Ok", "`out_s` is its face everywhere"),
    ("cube", "eval.rt", "values.push(rs[rs.len() - 1 - i].clone());", "values.push(rs[i].clone());", "a cube's dimensions in the wrong order"),
    ("cube", "conv.rt", "Term::Interval => Ok(same_dimension(&self.assumed, x, y)),", "Term::Interval => Ok(true),", "every two dimensions are equal as arguments"),
    ("cube", "conv.rt", "Term::Cofibration => Ok(equivalent(&self.assumed, x, y)),", "Term::Cofibration => Ok(true),", "every two cofibrations are equal as arguments"),
    ("cube", "conv.rt", "                    if !same_dimension(&self.assumed, &rs[i], &ss[i]) {", "                    if false {", "a stuck cube is equal to itself at other dimensions"),
    ("cube", "conv.rt", "                if n != m {", "                if false {", "extension types of different dimensions"),
    ("cube", "conv.rt", "        if !equivalent(&self.assumed, &phi, &cover(others)) {", "        if false {", "systems on different faces are compared where the first is"),
    ("cube", "conv.rt", "                if !equivalent(&self.assumed, phi, psi) || !self.equal_types(base, other)? {", "                if !self.equal_types(base, other)? {", "subtypes on different faces"),
    ("cube", "conv.rt", "                self.equal_under(phi, Some(base), u, v)\n", "                Ok(true)\n", "subtypes with different elements"),
    ("cube", "conv.rt", "let same = equivalent(&self.assumed, phi, psi);", "let same = true;", "partial types on different faces"),
    ("cube", "conv.rt", "                self.assumed = clause;\n", "                let _ = clause;\n", "a face is not assumed in a comparison"),
    ("kan", "conv.rt", "                if !same || !self.equal(&instantiate(line, r), t, t1)? {", "                if !same {", "two stuck `coe` of different elements"),
    ("kan", "conv.rt", "                if !same || !self.equal(&instantiate(line, r), t, t1)? {", "                if !self.equal(&instantiate(line, r), t, t1)? {", "two stuck `coe` along different lines"),
    ("kan", "conv.rt", "|| !self.equal(ty, cap, cap1)? {", "{", "two stuck composites of different caps"),
    ("kan", "conv.rt", "                Ok(if same { Some(ty.clone()) } else { None })", "                let _ = same;\n                Ok(Some(ty.clone()))", "two stuck composites of different tubes"),
]


def planted(number, control, scratch):
    """A copy of the kernel with the fault, or None if the text does not stand there once."""
    _, name, old, new, _ = control
    copy = scratch / str(number)
    shutil.rmtree(copy, ignore_errors=True)
    for folder in ("src", "cli"):
        shutil.copytree(HERE / folder, copy / folder)
    path = copy / "src" / name
    text = path.read_text(encoding="utf-8")
    if old == "FENCE":
        path = copy / "src" / "load.rt"
        text = path.read_text(encoding="utf-8")
        old, new = "if let Err((i, why)) = fragment(&clauses, axioms) {", "if let (true, Err((i, why))) = (false, fragment(&clauses, axioms)) {"
    if text.count(old) != 1:
        return None
    path.write_text(text.replace(old, new), encoding="utf-8")
    return copy


def right(row, answer):
    """Whether the answer is the reference's, in the kind too where the file's own header states it."""
    outcome = compare.outcome_of(row, answer)
    return outcome in ("AGREE yes", "AGREE kind") or (outcome == "AGREE no" and row.get("header", "none") == "none")


def seen(items, number_and_control, build, scratch):
    number, control = number_and_control
    copy = planted(number, control, scratch)
    if copy is None:
        return "error: the text does not stand there exactly once"
    program = PROGRAMS / f"kernel-{number}"
    done = subprocess.run([build, copy, program], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if done.returncode or not program.exists():
        return "error: does not build: " + done.stdout.decode("utf-8", "replace")[:600]
    try:
        for path, row in items:
            answer = compare.run_kernel(program, path)
            if not right(row, answer):
                which = " ".join([row["file"], row.get("kind", ""), row.get("number", "")]).strip()
                return f"caught by {which}: `{answer}` for `{row['new']}`"
        return "SURVIVED"
    finally:
        shutil.rmtree(copy, ignore_errors=True)
        program.unlink()


def main():
    build, groups = sys.argv[1], sys.argv[2:]
    scratch = f.SCRATCH / "rattle-kernel-controls"
    scratch.mkdir(exist_ok=True)
    PROGRAMS.mkdir(parents=True, exist_ok=True)
    clean = PROGRAMS / "kernel-clean"
    done = subprocess.run([build, HERE, clean], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    assert done.returncode == 0, done.stdout.decode()
    # The files on which a fault can show: those that the clean kernel decides, this kernel's own first, and for the fence a part of the others
    items = compare.rows_of(False, []) + compare.rows_of(True, [])
    answers = list(f.in_parallel(functools.partial(compare.compare_one, clean), items))
    decided = [item for item, (_, answer) in zip(items, answers) if not answer.startswith(("unsupported", "limit"))]
    wrong = []
    for (_, row), (_, answer) in zip(items, answers):
        if not answer.startswith(("unsupported", "limit")) and not right(row, answer):
            wrong.append((row["file"], answer))
    assert not wrong, f"the clean kernel is wrong on {wrong[:5]}"
    decided.sort(key=lambda item: not item[1]["file"].startswith("tests/"))
    fenced = [item for item, (_, answer) in zip(items, answers) if answer.startswith("unsupported") and not f.yes(item[1]["new"])]
    todo = [(k, c) for k, c in enumerate(CONTROLS) if not groups or c[0] in groups]
    print(f"clean: right on {len(decided)} decided files", flush=True)
    fence = [t for t in todo if t[1][0] == "fence"]
    rest = [t for t in todo if t[1][0] != "fence"]
    results = [seen(fenced, t, build, scratch) for t in fence]
    results += f.in_parallel(functools.partial(seen, decided, build=build, scratch=scratch), rest)
    for (_, control), result in zip(fence + rest, results):
        print(f"{control[0]:8} {control[4]}: {result}")
    caught = sum(r.startswith("caught") for r in results)
    print(f"caught {caught} of {len(results)}, {sum(r == 'SURVIVED' for r in results)} survived, {sum(r.startswith('error') for r in results)} errors")
    return 0 if caught == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
