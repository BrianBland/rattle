#!/usr/bin/env bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# build.sh PROGRAM.rt [OUTPUT] [OPTION]...
#
# Compiles a one-file Rattle program against the standard library in std/, with the `rattle` binary beside
# this script: the `rattle build --unproved` of the project's README. NO PROOFS are checked, so Rattle
# guarantees nothing for the program, as the README says of such builds.
#
# OUTPUT defaults to PROGRAM without `.rt`. Each OPTION is passed on to `rattle build`: -O3 runs every
# pass, --watch builds again whenever the file changes. `./rattle --help` lists the others.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
[ $# -ge 1 ] && [ -f "$1" ] && [[ $1 == *.rt ]] || { echo "usage: build.sh PROGRAM.rt [OUTPUT] [OPTION]..." >&2; exit 2; }
program=$(realpath "$1"); shift
output=${program%.rt}
if [ $# -ge 1 ] && [[ $1 != -* ]]; then output=$(realpath -m "$1"); shift; fi
std=${RATTLE_STD:-$here/std}
[ -f "$std/std.rti" ] || { echo "build.sh: no standard library in $std (make-std.sh builds one)" >&2; exit 2; }
libraries=core,os,access,heap,global,alloc,std
name=$(basename "${program%.rt}" | tr -c 'a-zA-Z0-9_\n' '_')
built=()
for library in ${libraries//,/ }; do built+=("$library=$std/$library.rti"); done
"$here/rattle" build --unproved --crate-name "$name" --output "$output" --library-crates "$libraries" "$@" "${built[@]}" "$name=$program,core,std"
