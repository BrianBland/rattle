#!/usr/bin/env bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
# usage (ANTT set to the antt binary): tools/controls.sh
# Checks the planted mistakes of controls/ with an empty cache. AnTT has to refuse each, at its own claim.
set -euo pipefail
cd "$(dirname "$0")/../controls"
export ANTT_NO_PROJECT_YAML=1
ANTT_CACHE_DIR=$(mktemp -d); export ANTT_CACHE_DIR
trap 'rm -rf "$ANTT_CACHE_DIR"' EXIT
"${ANTT:-antt}" check -j 8 src/Readings.antt &> "$ANTT_CACHE_DIR/report.txt" && { echo "antt refused nothing" >&2; exit 1; }
python3 -B ../tools/controls.py judge "$ANTT_CACHE_DIR/report.txt"
