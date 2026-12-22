#!/usr/bin/env bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
# usage (ANTT set to the antt binary): tools/check.sh
# Checks the library and runs its controls, at most eight jobs at a time. Each run has a cache folder of its own, which starts empty.
set -euo pipefail
cd "$(dirname "$0")/.."
export ANTT=${ANTT:-antt} ANTT_NO_PROJECT_YAML=1
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
# run NAME COMMAND...: the output goes to a file, which is shown at the end.
run() { local name=$1; shift; ( "$@" > "$work/$name.txt" 2>&1 < /dev/null && echo ok > "$work/$name.ok" ) & }
crate() { python3 -B "tools/$1.py" "$2" "crates/$2/src/lib.rt" "data/$2.kernel.txt" "$work/$1-$2"; }
run library env ANTT_CACHE_DIR="$work/cache" "$ANTT" check --no-cache -j 2 src
run chain crate crate chain
run widths crate crate widths
run controls python3 -B tools/controls.py "$work/controls"
run compare python3 -B tools/compare_test.py "$work/compare"
run slice2 python3 -B tools/slice2.py "$work/slice2"
wait
run chain-mutants crate mutants chain
run widths-mutants crate mutants widths
wait
status=0
for name in library chain widths controls compare slice2 chain-mutants widths-mutants; do
    tail -n 2 "$work/$name.txt" | cut -c1-250
    [ -f "$work/$name.ok" ] || { echo "FAILED: $name"; tail -n 40 "$work/$name.txt"; status=1; }
done
exit $status
