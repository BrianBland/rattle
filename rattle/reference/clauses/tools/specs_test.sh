#!/usr/bin/env bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
# usage (ANTT set to the antt binary): tools/specs_test.sh
# The controls of the clauses that say something with core's own `specs`, signed integers, `Option` and pairs. In data/ are
# the compiler's terms of 34 functions of core, which between them use every width and every row of src/Operations.antt that a
# validated clause has. All have to be validated, and then no change of a statement or of a text may be. The tables' names are
# compared with core's files, and terms that the compiler didn't give have to be refused.
set -euo pipefail
cd "$(dirname "$0")/.."
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
terms=data/specs.kernel.txt root=../../library/core/src
python3 -B tools/names_test.py data/types.kernel.txt
python3 -B tools/report.py core "$root" "$work/report" "$terms" > "$work/report.txt" || { cat "$work/report.txt"; exit 1; }
grep -qx '34 + 0 + 0 + 0 = 34' "$work/report.txt" || { cat "$work/report.txt"; exit 1; }
grep -x '34 of 34 statements are the compiler.s' "$work/report.txt"

# Statements that differ from the ones that AnTT compared with the texts, each in one name.
planted=0
refuse() {
    sed -E "$2" "$terms" > "$work/planted.txt"
    cmp -s "$terms" "$work/planted.txt" && { echo "an edit that changes nothing: $2"; exit 1; }
    if python3 -B tools/compare_statements.py "$work/report/printed.txt" RattleReport.Statements "$work/planted.txt" > "$work/found"; then
        echo "ACCEPTED: $2"; exit 1
    fi
    grep -qE "^DIFFERENT $1" "$work/found" || { echo "refused elsewhere: $2"; cat "$work/found"; exit 1; }
    planted=$((planted + 1))
}
refuse num-signed-signs-impl-isize-signum '/isize-signum-ensures/s/Numbers\.Int\.signum/Numbers.Int.negated/'
refuse num-unsigned-shifts-impl-u8-overflowing_shr '/impl-u8-overflowing_shr-ensures/s/Int\.At8/Int.At16/'
refuse num-signed-signs-impl-i16-saturating_neg '/impl-i16-saturating_neg-ensures/s/"Rattle-core-specs\./"Rattle-other-specs./'
refuse num-signed-signs-impl-isize-is_positive '/isize-is_positive-ensures/s/RattleIntegers\.Integer\.([a-z◌])/RattleIntegers.Other.\1/'
echo "$planted of $planted edited terms refused"

python3 -B tools/mutate.py "$root" "$work/statements" "$work/report/outcomes.txt" "$terms"
python3 -B tools/mutate_texts.py "$root" "$work/texts" "$work/report/outcomes.txt" "$terms"
