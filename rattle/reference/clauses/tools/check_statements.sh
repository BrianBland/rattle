#!/usr/bin/env bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
# usage (ANTT set to the antt binary): tools/check_statements.sh
# Writes src/Statements.antt again and compares it, then compares the kernel's terms for it with the compiler's.
set -euo pipefail
cd "$(dirname "$0")/.."
export ANTT_NO_PROJECT_YAML=1
ANTT_CACHE_DIR=$(mktemp -d); export ANTT_CACHE_DIR
trap 'rm -rf "$ANTT_CACHE_DIR"' EXIT
python3 -B tools/statements_to_antt.py "$ANTT_CACHE_DIR/again.antt" data/core.kernel.txt data/shapes.kernel.txt
diff "$ANTT_CACHE_DIR/again.antt" src/Statements.antt
"${ANTT:-antt}" check -j 8 src > "$ANTT_CACHE_DIR/log" || { cat "$ANTT_CACHE_DIR/log"; exit 1; }
"${ANTT:-antt}" print "$ANTT_CACHE_DIR/RattleClauses.Statements.oantt" > "$ANTT_CACHE_DIR/mine.txt"
python3 -B tools/compare_statements.py "$ANTT_CACHE_DIR/mine.txt" RattleClauses.Statements data/core.kernel.txt data/shapes.kernel.txt
