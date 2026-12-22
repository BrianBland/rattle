#!/usr/bin/env bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
# usage (ANTT set to the antt binary): tools/report.sh CRATE [TERMS]
# Checks the contract of each function of a crate of the library against its text, and prints the counts of the three
# outcomes. TERMS is a folder that tools/print_terms.sh has filled, and is made if it isn't given.
# With MUTATE=1 it then changes the compiler's statements, as tools/mutate.py says, and the texts, as tools/mutate_texts.py
# says, and checks that each is refused.
set -euo pipefail
crate=$1
here=$(realpath "$(dirname "$0")")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
terms=${2:-$work/terms}
[ -n "${2:-}" ] || "$here/print_terms.sh" "$crate" "$terms"
root=$here/../../../library/$crate/src
status=0
python3 -B "$here/report.py" "$crate" "$root" "$work/report" "$terms"/*.txt || status=$?
if [ -f "$work/report/outcomes.txt" ]; then
    [ -z "${OUTCOMES:-}" ] || cp "$work/report/outcomes.txt" "$OUTCOMES"
    [ -z "${MUTATE:-}" ] || python3 -B "$here/mutate.py" "$root" "$work/mutants" "$work/report/outcomes.txt" "$work/report/kernel.txt" || status=$?
    [ -z "${MUTATE:-}" ] || python3 -B "$here/mutate_texts.py" "$root" "$work/texts" "$work/report/outcomes.txt" "$work/report/kernel.txt" || status=$?
fi
exit $status
