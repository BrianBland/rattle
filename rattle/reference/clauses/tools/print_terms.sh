#!/usr/bin/env bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
# usage (ANTT set to the antt binary): tools/print_terms.sh CRATE OUT
# Builds the contracts of a crate of the library, without its proofs, and prints their kernel terms into the folder OUT.
set -euo pipefail
crate=$1; mkdir -p "$2"; out=$(realpath "$2")
cd "$(dirname "$0")/../../.."
bazel build --jobs=8 --aspects=//reference/clauses:contracts.bzl%contracts --output_groups=contracts "//library/$crate:$crate"
export ANTT_NO_PROJECT_YAML=1 ANTT=${ANTT:-antt} out
# Bazel leaves this folder empty if it took the crate's contracts from its disk cache. Then nothing can be printed.
if [ -z "$(find "bazel-bin/library/$crate/$crate.contracts.cache/" -name "Rattle-$crate-contracts*.oantt" -print -quit)" ]; then
    echo "bazel kept no terms of $crate" >&2; exit 1
fi
find "bazel-bin/library/$crate/$crate.contracts.cache/" -name "Rattle-$crate-contracts*.oantt" -print0 \
    | xargs -0 -P 6 -I{} sh -c '"$ANTT" print "$1" > "$out/$(basename "$1").txt"' _ {}
echo "$(find "$out" -name "*.txt" | wc -l) files"
