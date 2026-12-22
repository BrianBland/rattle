#!/usr/bin/env bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
# usage (ANTT set to the antt binary): tools/check_statements.sh
# Writes src/Statements.antt, src/Texts.antt and src/Chain.antt again and compares them, then compares the kernel's terms for it with the compiler's.
set -euo pipefail
cd "$(dirname "$0")/.."
export ANTT_NO_PROJECT_YAML=1
ANTT_CACHE_DIR=$(mktemp -d); export ANTT_CACHE_DIR
trap 'rm -rf "$ANTT_CACHE_DIR"' EXIT
python3 -B tools/statements_to_antt.py "$ANTT_CACHE_DIR/again.antt" data/core.kernel.txt data/shapes.kernel.txt
diff "$ANTT_CACHE_DIR/again.antt" src/Statements.antt
for script in texts:Texts chain:Chain; do
    python3 -B "tools/${script%:*}.py" "$ANTT_CACHE_DIR/again.antt"
    diff "$ANTT_CACHE_DIR/again.antt" "src/${script#*:}.antt"
done
"${ANTT:-antt}" check -j 8 src > "$ANTT_CACHE_DIR/log" || { cat "$ANTT_CACHE_DIR/log"; exit 1; }
"${ANTT:-antt}" print "$ANTT_CACHE_DIR/RattleClauses.Statements.oantt" > "$ANTT_CACHE_DIR/mine.txt"
python3 -B tools/compare_statements.py "$ANTT_CACHE_DIR/mine.txt" RattleClauses.Statements data/core.kernel.txt data/shapes.kernel.txt

# The comparison has to refuse each of these edits of the compiler's terms, in the named place.
refuse() {
    local expected=$1 from=$2 to=$3
    python3 -I - "$from" "$to" data/core.kernel.txt "$ANTT_CACHE_DIR/planted.txt" <<'PY'
import re, sys
before = open(sys.argv[3], encoding='utf-8').read()
after = re.sub(sys.argv[1], sys.argv[2], before, count=1, flags=re.M)
sys.exit('an edit that changes nothing') if after == before else open(sys.argv[4], 'w', encoding='utf-8').write(after)
PY
    if python3 -B tools/compare_statements.py "$ANTT_CACHE_DIR/mine.txt" RattleClauses.Statements \
        "$ANTT_CACHE_DIR/planted.txt" data/shapes.kernel.txt > "$ANTT_CACHE_DIR/found"; then
        echo "ACCEPTED: $from -> $to"; exit 1
    fi
    grep -qE "^DIFFERENT $expected" "$ANTT_CACHE_DIR/found" || { echo "refused elsewhere: $from"; cat "$ANTT_CACHE_DIR/found"; exit 1; }
    planted=$((planted + 1))
}
planted=0
refuse 'convert-identity: convert-identity-ensures is not its .@abbrev' \
    '^("[^"]*\.convert-identity-ensures" =) .*$' '\1 (lam this_target (def "RattleOwnership.Formula.Forms.Trivial" 𝓁))'
refuse 'convert-identity: convert-identity-requires is not its .@abbrev' \
    '^("[^"]*\.convert-identity-requires" =) .*$' '\1 (def "RattleGenerated.Logic.Claims.Never" 𝓁)'
refuse 'convert-identity-spec: no statement uses it' '\A' '"Rattle-core-contracts.convert-identity-spec" = (Type 0)\n'
refuse 'convert-identity-ensures-lost: no statement uses it' '\A' '"Rattle-core-contracts.convert-identity-ensures-lost" = (Type 0)\n'
refuse '.*(ensures|binders)' 'Rattle-core-crate-declarations(\.slice-MutSlice-Value)' 'Rattle-other-crate-declarations\1'
refuse 'convert-identity: the type of the empty list' \
    '^("[^"]*\.convert-identity-total_if\.@abbrev" = .*\(def "RattleGenerated\.Logic\.nil" 𝓁 \+ 1\) )\(Type 𝓁\)' '\1(data "Prim.Native.Nat.ℕ")'
refuse 'convert-identity:' \
    '^("[^"]*\.convert-identity-ensures-as-written\.@abbrev" = .*)result\) value' '\1value) result'
echo "$planted of 7 edited terms refused"
