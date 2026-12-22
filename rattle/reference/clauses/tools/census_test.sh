#!/usr/bin/env bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
# usage: tools/census_test.sh
# The census has to match the library, and to count a planted clause that it can't read instead of dropping it.
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -B tools/census.py --check

copy=$(mktemp -d)
trap 'rm -rf "$copy"' EXIT
mkdir "$copy/library"
cp ../../library/core/src/clone.rt "$copy/library"
count() { python3 -B tools/census.py --check --root "$copy/library" 2> "$copy/errors" > "$copy/out" && status=0 || status=$?; }
number() { sed -En "s/^\+clauses: ([0-9]+)$/\1/p" "$copy/out"; }

count; before=$(number)
! grep -q 'cannot read' "$copy/errors" || { echo "the copy is unreadable before the planting" >&2; exit 1; }
planted=0
# An unmatched bracket; a brace that nothing closes.
for text in 'fn planted(a: u32) ensures { (a ≡ a } {}' 'fn planted(a: u32) ensures { a ≡ a'; do
  cp ../../library/core/src/clone.rt "$copy/library"
  printf '\n%s\n' "$text" >> "$copy/library/clone.rt"
  count; after=$(number)
  [ "$status" -ne 0 ] || { echo "passed: $text" >&2; exit 1; }
  [ "$after" -eq $((before + 1)) ] || { echo "$before clauses, then $after: $text" >&2; exit 1; }
  grep -qE '^\+ +1 .* other$' "$copy/out" || { echo "not under other: $text" >&2; exit 1; }
  grep -q 'clone.rt:.*cannot read' "$copy/errors" || { echo "not named: $text" >&2; exit 1; }
  planted=$((planted + 1))
done
echo "$planted of 2 planted clauses counted under other"
