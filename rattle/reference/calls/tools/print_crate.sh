#!/usr/bin/env bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
# usage (ANTT set to the antt binary): tools/print_crate.sh CRATE [--check]
# Builds crates/CRATE with its proofs, and writes the compiler's own terms for it to data/CRATE.kernel.txt: each function
# of MIR, and the list that says which number is which function. With --check it compares them with that file instead.
set -euo pipefail
crate=$1 mode=${2:-}
cd "$(dirname "$0")/../../.."
bazel build --jobs=8 "//reference/calls/crates/$crate:$crate" < /dev/null
export ANTT_NO_PROJECT_YAML=1 ANTT=${ANTT:-antt}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cache=bazel-bin/reference/calls/crates/$crate/$crate.theorem.cache
"$ANTT" print "$cache/Rattle-$crate-crate-src.oantt" | grep -E "^\"Rattle-$crate-crate-src\.[^\"@]*\" = " > "$work/terms"
"$ANTT" print "$cache/Rattle-$crate-crate-code.oantt" | grep -E "^\"Rattle-$crate-crate-code\.code\" = " >> "$work/terms"
if [ "$mode" = --check ]; then
    cmp "$work/terms" "reference/calls/data/$crate.kernel.txt"
    echo "$crate.kernel.txt: the compiler's terms"
else
    cp "$work/terms" "reference/calls/data/$crate.kernel.txt"
fi
