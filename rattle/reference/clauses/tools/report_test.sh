#!/usr/bin/env bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
# usage (ANTT set to the antt binary): tools/report_test.sh
# Runs the report on the terms in data/, as they are and with three edits: a statement that isn't the text's has to be a
# mismatch with a counterexample, one that can't be read has to be counted as unvalidated, and one that the compiler lost
# altogether has to be a mismatch too.
set -euo pipefail
cd "$(dirname "$0")/.."
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
report() { python3 -B tools/report.py core ../../library/core/src "$work/$1" "$2" > "$work/$1.txt"; }
report right data/core.kernel.txt & right=$!
sed -e '/\.cmp-impl-u32-min-ensures-as-written/s/Prim\.Native\.Nat\.min/Prim.Native.Nat.max/' \
    -e '/\.convert-identity-ensures-as-written/s/std\.Path\.◌≡◌/Rattle-core-specs.Other.◌≡◌/' \
    data/core.kernel.txt | python3 -B tools/lose_clause.py cmp-impl-u32-max > "$work/edited.kernel.txt"
if report edited "$work/edited.kernel.txt"; then echo 'the edited statement was not a mismatch'; exit 1; fi
wait "$right"
expect() { grep -qxE "$2" "$work/$1.txt" || { echo "$1: no line $2"; cat "$work/$1.txt"; exit 1; }; }
expect right '19 \+ 0 \+ 0 \+ 0 = 19'
expect edited '16 \+ 2 \+ 1 \+ 0 = 19'
expect edited 'MISMATCH cmp-impl-u32-min: mismatch: ensures: 0, 0, 1'
expect edited 'MISMATCH cmp-impl-u32-max: mismatch: the compiler has no clause, and the text has: ensures'
expect edited ' +1  a predicate of the crate'
echo '3 of 3 edited statements found'
python3 -B tools/texts_test.py
python3 -B tools/misled_test.py
