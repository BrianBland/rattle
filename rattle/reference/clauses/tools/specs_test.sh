#!/usr/bin/env bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
# usage (ANTT set to the antt binary): tools/specs_test.sh
# The controls of the clauses that say something with core's own `specs`, signed integers, `Option` and pairs, and of a
# trait's clauses in an `impl`. In data/ are the compiler's terms of 34 functions and of 33 methods of traits. Between them
# they use every width and every row of src/Operations.antt that a validated clause has. All have to be validated, and then
# no change of a statement or of a text may be. The tables' names are compared with core's files, and terms that the
# compiler didn't give have to be refused.
set -euo pipefail
cd "$(dirname "$0")/.."
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
root=../../library/core/src
python3 -B tools/names_test.py data/types.kernel.txt
python3 -B tools/unfold_test.py
for it in specs:34 traits:33; do
    name=${it%:*} count=${it#*:}
    python3 -B tools/report.py core "$root" "$work/$name" "data/$name.kernel.txt" > "$work/$name.txt" || { cat "$work/$name.txt"; exit 1; }
    grep -qx "$count + 0 + 0 + 0 = $count" "$work/$name.txt" || { cat "$work/$name.txt"; exit 1; }
    grep -x "$count of $count statements are the compiler.s" "$work/$name.txt"
done

# Statements that differ from the ones that AnTT compared with the texts, each in one name.
planted=0
refuse() {
    local terms=data/$3.kernel.txt
    sed -E "$2" "$terms" > "$work/planted.txt"
    cmp -s "$terms" "$work/planted.txt" && { echo "an edit that changes nothing: $2"; exit 1; }
    if python3 -B tools/compare_statements.py "$work/$3/printed.txt" RattleReport.Statements "$work/planted.txt" > "$work/found"; then
        echo "ACCEPTED: $2"; exit 1
    fi
    grep -qE "^DIFFERENT $1" "$work/found" || { echo "refused elsewhere: $2"; cat "$work/found"; exit 1; }
    planted=$((planted + 1))
}
refuse num-signed-signs-impl-isize-signum '/isize-signum-ensures/s/Numbers\.Int\.signum/Numbers.Int.negated/' specs
refuse num-unsigned-shifts-impl-u8-overflowing_shr '/impl-u8-overflowing_shr-ensures/s/Int\.At8/Int.At16/' specs
refuse num-signed-signs-impl-i16-saturating_neg '/impl-i16-saturating_neg-ensures/s/"Rattle-core-specs\./"Rattle-other-specs./' specs
refuse num-signed-signs-impl-isize-is_positive '/isize-is_positive-ensures/s/RattleIntegers\.Integer\.([a-z◌])/RattleIntegers.Other.\1/' specs
# What an `impl` says of its trait: another ghost, another trait's clause, a lost one, and members that aren't its own.
refuse ops-add-impl-Add-for-u8-add '/impl-Add-for-u8-members" =/s/Nat\.◌\+◌/Nat.◌*◌/' traits
refuse ops-add-impl-Add-for-u8-add '/impl-Add-for-u8-add-ensures" =/s/ops-add-Add-add-ensures/ops-add-Add-add-requires/' traits
refuse ops-add-impl-Add-for-u8-add '/impl-Add-for-u8-add-ensures-as-written" =/s/ops-add-impl-Add-for-u8-members/ops-bits-impl-BitAnd-for-usize-members/' traits
refuse ops-add-impl-Add-for-u8-add '/ops-add-Add-add-ensures-as-written" =/s/ gives\) \(\(\(gives@0 self\) other\)/ gives) (((gives@0 other) self)/' traits
refuse ops-bits-impl-BitAnd-for-i8-bitand '/impl-BitAnd-for-i8-members" =/s/IsSignedAnd/IsSignedOr/' traits
refuse ops-neg-impl-Neg-for-i8-neg '/ops-neg-Neg-neg-ensures-as-written" =/d' traits
echo "$planted of $planted edited terms refused"

for name in specs traits; do
    python3 -B tools/mutate.py "$root" "$work/statements-$name" "$work/$name/outcomes.txt" "data/$name.kernel.txt"
    python3 -B tools/mutate_texts.py "$root" "$work/texts-$name" "$work/$name/outcomes.txt" "data/$name.kernel.txt"
done
