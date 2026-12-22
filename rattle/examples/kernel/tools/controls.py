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
    ("level", "level.rt", "max(a, b) == *b", "a.constant <= b.constant", "≤ compares the constants alone"),
    ("level", "level.rt", "max(a, b) == *b", "max(a, b) == *a", "≤ is ≥"),
    ("level", "level.rt", "#[derive(Clone, PartialEq, Debug)]\npub struct Level {", "impl PartialEq for Level {\n    fn eq(&self, other: &Level) -> bool {\n        self.constant == other.constant\n    }\n}\n\n#[derive(Clone, Debug)]\npub struct Level {", "levels are equal if the constants are"),
    # Terms
    ("term", "term.rt", "facts.child(b, 1);\n        }\n        Term::Lam(b) => facts.child(b, 1),", "facts.child(b, 1);\n        }\n        Term::Lam(b) => facts.child(b, 2),", "a λ hides one bound variable too many"),
    ("term", "term.rt", "Term::Lam(b) => Term::Lam(walk(put, b, depth + 1)),", "Term::Lam(b) => Term::Lam(walk(put, b, depth)),", "substitution does not count a λ"),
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
    ("conv", "conv.rt", "if !self.equal(domain, x, y)? {", "if false {", "the arguments of a stuck application are not compared"),
    ("conv", "conv.rt", "(Term::Proj(r, label), Term::Proj(s, other)) if label == other =>", "(Term::Proj(r, label), Term::Proj(s, _)) =>", "the labels of stuck projections are not compared"),
    ("conv", "conv.rt", "Ok(Some(record.of(k, r)))", "Ok(Some(record.of(0, r)))", "a stuck projection has the first field's type"),
    ("conv", "conv.rt", "Ok(Some(instantiate(codomain, x)))", "Ok(Some(codomain.clone()))", "a stuck application's type keeps the bound variable"),
    # Typing
    ("check", "check.rt", "Term::Type(l) => Ok(universe(level::plus(l, 1))),", "Term::Type(l) => Ok(universe(l.clone())),", "Type is in Type"),
    ("check", "check.rt", "Ok(universe(level::max(&l, &k)))", "Ok(universe(l))", "a function type is at its domain's level"),
    ("check", "check.rt", "Ok(universe(level::max(&l, &k)))", "Ok(universe(k))", "functions are impredicative"),
    ("check", "check.rt", "self.check(x, domain)?;\n                Ok", "Ok", "an argument is not checked"),
    ("check", "check.rt", "let _ = self.is_type(a)?;\n                self.check(value, a)?;\n                let x = self.define(a, value);\n                let ty", "self.check(value, a)?;\n                let x = self.define(a, value);\n                let ty", "an inferred `let`'s type is not checked"),
    ("check", "check.rt", "self.check(value, a)?;\n                let x = self.define(a, value);\n                let ty", "let x = self.define(a, value);\n                let ty", "an inferred `let`'s value is not checked"),
    ("check", "check.rt", "let _ = self.is_type(a)?;\n                self.check(value, a)?;\n                let x = self.define(a, value);\n                self", "self.check(value, a)?;\n                let x = self.define(a, value);\n                self", "a checked `let`'s type is not checked"),
    ("check", "check.rt", "self.check(value, a)?;\n                let x = self.define(a, value);\n                self", "let x = self.define(a, value);\n                self", "a checked `let`'s value is not checked"),
    ("check", "check.rt", "let _ = self.is_type(a)?;\n                self.check(t, a)?;", "self.check(t, a)?;", "the type of `the` is not checked"),
    ("check", "check.rt", "self.check(t, a)?;\n                Ok(a.clone())", "Ok(a.clone())", "the term of `the` is not checked"),
    ("check", "check.rt", 'if !distinct(fields) {\n                    return Err(Fault::No("InvalidRecordType"));\n                }', "", "a record type with one label twice"),
    ("check", "check.rt", "for j in 0..i {", "for j in (if i > 0 { i - 1 } else { 0 })..i {", "labels are compared with the one before alone"),
    ("check", "check.rt", "sum = level::max(&sum, &l);", "sum = l;", "a record type is at its last field's level"),
    ("check", "check.rt", "if levels.len() == wanted {", "if levels.len() >= wanted {", "too many levels"),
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
    ("conv", "conv.rt", "Some(ty) if c == e =>", "Some(ty) if fields.len() == others.len() =>", "two constructors are equal"),
    ("conv", "conv.rt", "if !self.equal(&types[k], &fields[k], &others[k])? {", "if k + 1 == fields.len() && !self.equal(&types[k], &fields[k], &others[k])? {", "a constructor's last field alone is compared"),
    ("conv", "conv.rt", "if s == q && same_levels(ls, ks) => {\n                Ok(Some(at_levels(&self.sorts[*s as usize].ty", "if same_levels(ls, ks) => {\n                Ok(Some(at_levels(&self.sorts[*s as usize].ty", "every sort is every other"),
    ("conv", "conv.rt", "if s == q && same_levels(ls, ks) => {\n                Ok(Some(at_levels(&self.sorts[*s as usize].ty", "if s == q => {\n                Ok(Some(at_levels(&self.sorts[*s as usize].ty", "one sort at two levels"),
    ("conv", "conv.rt", "if s == q && same_levels(ls, ks) => {\n                Ok(Some(at_levels(&self.sorts[*s as usize].eliminator", "if same_levels(ls, ks) => {\n                Ok(Some(at_levels(&self.sorts[*s as usize].eliminator", "every eliminator is every other"),
    ("check", "check.rt", "self.data_of(*s).levels + 1, levels", "self.data_of(*s).levels, levels", "an eliminator without the motives' level"),
    # Declarations
    ("declare", "load.rt", "let _ = self.is_type(&ty)?;\n", "", "a definition's type is not checked"),
    ("declare", "load.rt", "self.check(body, &ty)?;\n", "let _ = body;\n", "a definition's body is not checked"),
    ("declare", "load.rt", "if !distinct(&all) {", "if !distinct(&new.fields) {", "a field may have a parameter's name"),
    ("declare", "load.rt", "if !distinct(&all) {", "if !distinct(&new.params) {", "two fields of a declared record of one name"),
    ("declare", "load.rt", "if !level::at_most(&least, &new.level) {", "if false {", "a record in too small a universe"),
    ("declare", "load.rt", "let _ = self.telescope(&new.params, &mut values)?;", "for param in &new.params {\n            let ty = crate::term::instantiate_all(&param.1, &values);\n            let x = self.assume(&ty);\n            values.insert(0, x);\n        }", "a declared record's parameters are not checked"),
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
