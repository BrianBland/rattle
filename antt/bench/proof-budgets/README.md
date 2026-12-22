# Proof step budgets

Run the inventory with the pinned AnTT release build. From `antt/`, give each
project an empty cache. Keep that cache through the ranking command so the
per-file reports can read the original counts without checking imports again.

```bash
for project in lib lib/native; do
    name=${project##*/}
    export ANTT_CACHE_DIR=$(mktemp -d)
    target/release/antt report -j 2 "$project" > "$name.json" || exit
    python3 bench/proof-budgets/rank.py target/release/antt "$project" "$name.json" > "$name.tsv" || exit
done
```

Each row gives a declaration's largest elaboration and kernel tasks separately.
The sort uses the larger task, since the budget is applied per task. The total
for generated declarations is a separate column. The tactic column gives the
largest call retained by the existing report. A blank means the report supplied
no call measurement. AnTT keeps up to five expensive calls for an elaboration
that spent at least 10,000 steps.

The sample uses eight declarations of `native.Bits` with explicit `omega` fact
lists. It reverses the list and then appends the closed true fact `two-pow-pos 0`
in separate runs. Each run changes one call. The rest of the module comes from
the original text. The sample records the declaration's result and largest tasks,
and the call cost when AnTT records it. Every sample run disables caching and
uses the default limits.

Run the sample from a disposable Linux archive with the original symlinks. From
the repository root, with the release checker already built in your checkout:

```bash
sample=$(mktemp -d /dev/shm/antt-proof-budgets.XXXXXXXX)
git archive HEAD antt | tar -xf - -C "$sample"
mkdir -p "$sample/antt/target/release"
cp antt/target/release/antt "$sample/antt/target/release/antt"
ANTT_CACHE_DIR=$(mktemp -d) python3 antt/bench/proof-budgets/sample.py "$sample/antt" > sample.tsv
```

## Baseline

Measured on `5a3846a69bdded8ef6398cb7ef128b49b8bee701`, with the pinned Linux
release build, default limits, and two jobs. Both projects were accepted and
neither reported a task at a limit. The `native` rows below exclude the `std`
modules that it imports.

| Library | Admitted declarations | Largest task | Share of 50 million | Largest kernel task |
| --- | ---: | --- | ---: | --- |
| `std` | 2,178 | `List.Permutation.inv_core`, 27,935 | 0.0559% | `List.Defs.PermD.exists_sublist`, 1,333 |
| `native` | 1,423 | `Int.Examples.either`, 35,277 | 0.0706% | `List.a_slice_of_a_slice`, 5,270 |

The largest recorded tactic call was `grind linear` in `native.Int.Examples.either`,
at 35,551 steps. That is 0.356% of the default tactic ceiling of 10 million steps.
Tactic counts and task counts use different meters.

## Changing fact lists

All eight reordered calls and all eight extended calls were admitted. The runs
below used the same compiler revision with release LTO disabled. Each cell gives
the largest elaboration task and the largest kernel task, in that order.

| Declaration in `native.Bits` | Original | Reversed | Extra fact |
| --- | ---: | ---: | ---: |
| `two-pow-lt-two-pow` | 188 / 95 | 190 / 101 | 210 / 95 |
| `mul-two-pow-lt-two-pow` | 280 / 104 | 280 / 104 | 303 / 104 |
| `lt-two-pow_self` | 365 / 106 | 365 / 111 | 368 / 106 |
| `mod-mul-two` | 1,423 / 297 | 1,425 / 297 | 1,445 / 297 |
| `bit_and-le_right` | 125 / 65 | 125 / 71 | 150 / 65 |
| `le-bit_or_right` | 150 / 95 | 150 / 95 | 150 / 95 |
| `bit_or-eq-zero_iff` | 310 / 203 | 310 / 203 | 335 / 203 |
| `bit_xor-lt-two-pow` | 220 / 82 | 220 / 87 | 240 / 82 |

The largest increase was 25 elaboration steps with the extra fact. Fact order
changed some costs, so the resulting proof terms can take different amounts of
work to check. These measurements cover one family of tactic calls in one module.
They give no evidence for adding a cost-regression gate at this revision.
