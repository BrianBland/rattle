#!/usr/bin/env bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
# usage (ANTT set to the antt binary): tools/report_bodies.sh CRATE [WORK]
# Builds a crate of the library (core, alloc), or the crate `loops` in crates/, with its proofs, prints the compiler's terms
# of it, and reports on the body of every function: validated, mismatch, or unvalidated and why. AnTT admits a claim for
# each validated one, from an empty cache. Then the mutants, and for core and `loops` the planted bugs. WORK, a new folder,
# keeps the terms and the reports.
set -euo pipefail
crate=$1 work=$(realpath -m "${2:-$(mktemp -d)}")
tools=$(realpath "$(dirname "$0")")
folder=library/$crate
[ "$crate" != loops ] || folder=reference/bodies/crates/loops
cd "$tools/../../.."
export ANTT=${ANTT:-antt} ANTT_NO_PROJECT_YAML=1
build=(--jobs=8 --aspects=//reference/bodies:bodies.bzl%bodies --output_groups=bodies "//$folder:$crate")
bazel build "${build[@]}" < /dev/null
built=bazel-bin/$folder/$crate.theorem.cache
mkdir -p "$work/terms"
find -L "$built" \( -name "Rattle-$crate-crate-src*.oantt" -o -name "Rattle-$crate-crate-code*.oantt" \) -print0 |
    xargs -0 -P 6 -I{} sh -c '"$ANTT" print "$1" > "$2/$(basename "$1").txt"' _ {} "$work/terms"
arguments=("$crate" "$folder/src" "$work/terms" "$work/report")
python3 -B "$tools/items_test.py"
python3 -B "$tools/mutants_test.py"
python3 -B "$tools/report_bodies.py" "${arguments[@]}" --claims
python3 -B "$tools/mutants.py" "${arguments[@]}"
[ "$crate" != core ] && [ "$crate" != loops ] || python3 -B "$tools/controls.py" "${arguments[@]}"
echo "the lines of each function: $work/report/report.txt"
