#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# `--lint-contracts` warns of a contract that says less than it seems to, and of nothing else. A warning
# changes no verdict. Each kind has a program that must warn and a near twin that must not.
set -euo pipefail

work=$1
shift
logic=(--logic-hashes "$LOGIC_HASHES")
while (($#)); do
  logic+=(--logic "$1=$2")
  shift 2
done
mkdir -p "$work"

# step STEP CRATE ARGUMENT...
step() {
  "$RATTLE" "$1" --crate-name "$2" --library-crates core --threads 8 --output "$work/$2.$1" "${@:3}"
}

proving_step() {
  step "$@" "${logic[@]}" --checked-logic "$work/core.logic"
}

core=$(dirname "$0")/../../../library/core
step logic core "${logic[@]}"
step interface core "$core/src/lib.rt"
proving_step contracts core "$core/src/lib.rt" \
  $(find -L "$core/specs" -name '*.antt' -printf '--antt %P=%p\n') \
  $(find -L "$core/proofs" -path '*/proofs/Impls*.antt' -printf '--antt ../proofs/%P=%p\n')

echo 'pub from native.List use lengths as default_tactic' > "$work/Lib.antt"

# theorem OPTION... proves the crate in app.rt
theorem() {
  proving_step theorem app "$work/app.rt" --interface "$work/core.interface" --contracts "$work/core.contracts" \
    --antt "Lib.antt=$work/Lib.antt" "$@"
}

# attempt SOURCE OPTION... leaves the messages in $work/errors and the exit status in $status
attempt() {
  echo "$1" > "$work/app.rt"
  shift
  status=0
  theorem "$@" 2> "$work/errors" || status=$?
}

# warns LINT SOURCE [OPTION...]: only with the options does the step warn, and its status is the same
warns() {
  attempt "$2" "${@:3}"
  local without=$status
  attempt "$2" --lint-contracts "${@:3}"
  grep -q "warning\[$1\]" "$work/errors" || { echo "expected warning[$1] for: $2"; cat "$work/errors"; exit 1; }
  [[ $status == "$without" ]] || { echo "a warning changed the status for: $2"; exit 1; }
  attempt "$2" "${@:3}"
  ! grep -q 'warning' "$work/errors" || { echo "a warning without the option for: $2"; cat "$work/errors"; exit 1; }
}

# quiet SOURCE [OPTION...]: the lints ran, and found nothing
quiet() {
  attempt "$1" --lint-contracts "${@:2}"
  grep -q 'found nothing to warn of' "$work/errors" || { echo "expected no warning for: $1"; cat "$work/errors"; exit 1; }
}

main='fn main() {}'

# An ensures that is true of anything, and its twin that says something.
warns always_true "fn f(x: u8) -> u8 ensures { result ≡ result } { x } $main"
warns always_true "fn f(x: u8) -> u8 ensures { ⊤ } { x } $main"
warns always_true "fn f(x: u8) -> u8 ensures { 1 ≤ 2 } { x } $main"
quiet "fn f(x: u8) -> u8 ensures { result ≡ x } { x } $main"
quiet "fn f(x: u8) -> u8 ensures { result ≤ 255 } { x } $main"

# A requires that nothing meets, and its twins. A function of type `!` is meant to be uncallable.
warns unmet_requires "fn f(x: u8) -> u8 requires { x < x } { x } $main"
warns unmet_requires "fn f(x: u8) -> u8 requires { 0 < x × ⊥ } { x } $main"
warns unmet_requires "fn f(x: u8) -> u8 requires { 2 ≤ 1 } { x } $main"
quiet "fn f(x: u8) -> u8 requires { x < 9 } { x } $main"
quiet "fn f() -> ! requires { ⊥ } { loop {} } $main"

# A name in a pattern that is a constant of the crate binds a new variable, so `Some N` matches any `Some`.
warns shadowed_constant "const N: u8 = 7; fn f(x: Option<u8>) -> u8
  ensures { elim x [ Some N ↦ result ≡ 1 | _ ↦ result ≡ 0 ] } { match x { Some(_) => 1, None => 0 } } $main"
quiet "const N: u8 = 7; fn f(x: Option<u8>) -> u8
  ensures { elim x [ Some n ↦ result ≡ 1 | _ ↦ result ≡ 0 ] } { match x { Some(_) => 1, None => 0 } } $main"

# The note says what a stronger clause would be about, for this function.
attempt "fn f(x: &mut u8) -> u8 ensures { ⊤ } { 7 } $main" --lint-contracts
grep -q 'result ≡ …` for what it returns and `x.new ≡ …` for what becomes of `x`' "$work/errors" || {
  echo "expected the note to name \`result\` and \`x.new\`"
  cat "$work/errors"
  exit 1
}
attempt "fn f(a: u8, b: u8) -> u8 requires { a < a } { a } $main" --lint-contracts
grep -q 'a bound on `a`, `b`' "$work/errors" || { echo "expected the note to name the parameters"; cat "$work/errors"; exit 1; }

# A reason silences a lint, and the lint's name or the group's says which.
quiet "#[allow(always_true, reason = \"a test\")] fn f(x: u8) -> u8 ensures { ⊤ } { x } $main"
quiet "#[allow(weak_contract, reason = \"a test\")] fn f(x: u8) -> u8 ensures { ⊤ } { x } $main"
warns always_true "#[allow(always_true)] fn f(x: u8) -> u8 ensures { ⊤ } { x } $main"
warns always_true "#[allow(unmet_requires, reason = \"a test\")] fn f(x: u8) -> u8 ensures { ⊤ } { x } $main"

# A result that no clause speaks of is often meant, so it takes the second option.
attempt "fn f(x: &mut u8) -> u8 ensures { x.new ≡ x.old } { 7 } $main" --lint-contracts
! grep -q 'warning' "$work/errors" || { echo "unmentioned_result without its option"; exit 1; }
attempt "fn f(x: &mut u8) -> u8 ensures { x.new ≡ x.old } { 7 } $main" --lint-contracts --lint-contracts-more
grep -q 'warning\[unmentioned_result\]' "$work/errors" || { echo "expected warning[unmentioned_result]"; cat "$work/errors"; exit 1; }
quiet "fn f(x: &mut u8) -> u8 ensures { result ≡ 7 × x.new ≡ x.old } { 7 } $main" --lint-contracts-more
quiet "fn f(x: &mut u8) ensures { x.new ≡ x.old } { } $main" --lint-contracts-more

# Three clauses of the library's, which are not weak.
quiet "fn is_ok(r: &Result<u8, u8>) -> bool
  ensures { result ≡ elim r.now [ Ok _ ↦ true | Err _ ↦ false ] } { match r { Ok(_) => true, Err(_) => false } }
  fn ok(r: Result<u8, u8>) -> Option<u8>
  ensures { result ≡ elim r [ Ok value ↦ Some value | Err _ ↦ None ] } { match r { Ok(v) => Some(v), Err(_) => None } }
  fn unwrap_or(r: Result<u8, u8>, default: u8) -> u8
  ensures { result ≡ elim r [ Ok value ↦ value | Err _ ↦ default ] } { match r { Ok(v) => v, Err(_) => default } }
  $main" --lint-contracts-more

# Only the theorem step takes the options.
if proving_step contracts app "$work/app.rt" --lint-contracts 2> "$work/errors" || ! grep -q 'takes `--lint-contracts`' "$work/errors"; then
  echo "expected an error with: takes \`--lint-contracts\`"
  cat "$work/errors"
  exit 1
fi

# An escaped quote in a reason does not end the string: the first two silence the lint, and the third silences
# `always_true` only, so `unmet_requires` still warns.
quiet "#[allow(always_true, reason = \"one \\\" quote\")] fn f(x: u8) -> u8 ensures { ⊤ } { x } $main"
quiet "#[allow(always_true, reason = \"the \\\"]\\\" case\")] fn f(x: u8) -> u8 ensures { ⊤ } { x } $main"
warns unmet_requires "#[allow(always_true, reason = \"a \\\", unmet_requires, \\\"\")] fn f(x: u8) -> u8 requires { x < x } { x } $main"

