#!/usr/bin/env bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
# usage (ANTT set to the antt binary): tools/mutate.sh CRATE [TERMS]
# The report of tools/report.sh, and then changes of the statements and of the texts that it validated.
# The checker has to refuse all.
MUTATE=1 exec "$(dirname "$0")/report.sh" "$@"
