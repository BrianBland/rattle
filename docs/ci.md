# How CI works

CI answers two questions: is something wrong (in about five minutes), and is it safe to merge (once, in the
merge queue, for a whole group of changes). Everything is written down in files you can run yourself.

## On your machine

    python3 tools/check.py            # the first stage, for what your change touches
    python3 tools/check.py --quick    # only the checks that need no build, a minute or two
    python3 tools/check.py --plan     # what your change selects: crates, stack crates, Bazel packages, models
    python3 tools/check.py --only ID  # one step, by the id a failed run names

When a run fails, its summary page lists each failed step with the one command that shows it on your machine.

## Pull requests

| Stage | Jobs | Takes |
|---|---|---|
| plan | which crates, packages and models the change can affect (`tools/ci/plan.py`), from the dependency graph; anything it cannot place selects everything | seconds |
| 1 | formatting, clippy for the affected crates, repository checks (names, links, Windows paths, secrets, project documents), workflow lint (actionlint, zizmor, `tools/ci/workflow_rules.py`), unit tests of the scripts, the tests of the affected stack crates and of the quick antt crates | about 5 minutes |
| 2 | only after stage 1 passed, only for the paths concerned: the remaining antt tests in shards of equal measured time, the release build and `antt check lib`, the planted bugs (`stack/controls.py`) of the stack crates the change reaches, the x86 runner tests | 5 to 15 minutes |
| `ci-ok` | the one required check. Green only if every job the plan required succeeded. A required job that was skipped or cancelled fails it | seconds |
| `description` | the pull request text: `## Soundness` for the trusted base, the model declaration, no key or token in a commit | seconds |

A draft pull request runs stage 1 only. Marking it ready starts stage 2.

### Measured

A pull request that touches AnTT and `stack/` (run 51127236268, standard runners with 4 CPUs, cold cache; 32 jobs, none red):

| Part | Minutes |
|---|---|
| plan | under 1 |
| stage 1, the longest job (the quick AnTT crates) | 9 |
| stage 1, everything else | 1 to 3 |
| release build and `antt check lib` | 13 |
| AnTT test shards, 4 of them | 14 to 19 |
| stack planted bugs, 13 parts | 9 to 11 |
| `ci-ok` | under 1 |
| whole run | 29 |

Stage 1 answers in about 9 minutes with a cold cache (a warm one is not measured yet: `main` writes the cache only once this is merged); the whole run is 29. The planted bugs are cut into parts of about 420 seconds, so a change that reaches more `stack/` crates gets more parts and not a longer run. A crate that is new to `stack/` is picked up from `test.sh`, with its controls counted at the mean time per control (`tools/ci/stack_scope.py`).

### Caches

Only a run on `main` can save a cache that other runs read, so `.github/workflows/cache.yml` builds AnTT on every push to `main` (and weekly, because GitHub drops a cache that nothing has read for 7 days) and saves it under the keys that `ci.yml` restores: `antt-release`, `antt-test` and `antt-check`. A push to `main` is never cancelled by a later one; the later run waits, and of several waiting runs only the newest starts. `ci.yml` only restores: its `save-if` is true on `main` only, and it does not run there, so a pull request, a fork's too, writes no cache that `main` or another pull request could read. Until the first run of `cache.yml` has finished on `main`, every run builds AnTT from nothing (about 16 minutes for the release build alone). The caches of the three keys share the 10 GB of the repository with the caches of other workflows; GitHub removes the least recently used first, and `Swatinem/rust-cache` keeps only what it can reuse (no sources of the workspace itself). The size of each cache is not measured yet; the log of `cache.yml` shows it after the first run.

## The merge queue

A pull request that passed is put in the merge queue. The queue builds it merged into the newest `main`, together
with the changes queued before it, and runs stage 1 again, the long landing gate (`devloop.sh --landing`, about an
hour), the macOS release build, and every planted bug of `stack/` if `stack/` changed. Only then does it merge.
Nobody merges `main` into a branch to keep it current, and a merge does not start the other pull requests again.

## Rules every workflow keeps (`tools/ci/workflow_rules.py`)

Every action is pinned to a full commit; `permissions: {}` at the top; no write permission except where named; no
`pull_request_target` or `workflow_run`; no secret and no self-hosted runner in a workflow a pull request starts;
a time limit on every job; a concurrency group on every workflow; `persist-credentials: false` on every checkout;
no text a pull request author chose inside a script. The plan and the gate are taken from the base of the change, so
a change cannot loosen the rule that judges it.

A test program that takes more than 400 seconds on the build machine and cannot be cut (the programs that `devloop.sh` already leaves out of its landing gate, for example) is not in a pull request's shards: one program can outlast the job's limit on a 4-CPU runner. The merge queue runs it, in the landing gate.

A long program with many tests is cut instead. `antt-elab`'s unit tests are one program of 6,388 tests that takes 28 minutes on 4 CPUs. `tools/ci/timings.json` counts the tests of each program and names the slow ones; `tools/ci/shards.py` cuts a program above 400 seconds into pieces of about 300 seconds, by test name. A piece lists the tests of the program, sorts the names, gives the slow ones to the emptiest piece first and every other test to the n-th place, and runs its share with `--exact`. Every test runs in exactly one piece, with the same assertions. The pieces are placed on the shards like any other program. `tools/ci/timings.json` holds the times and counts; `python3 tools/ci/timings.py LOG` rebuilds it (run the log with `-- -Zunstable-options --report-time` to keep the slow tests by name).

## Testing a change to the CI itself

The plan and the gate always come from the base of a pull request, so a change to `tools/ci/` or the workflows is judged by the old version: run `ci.yml` by hand on the branch (Actions, ci, Run workflow) to test the new one, and `ci-ok` on such a pull request says so.

The one exception is the pull request that brings `tools/ci/` itself: its base has no such folder, so `plan` and `ci-ok` take the change's own copy and say so in their summary. That can happen once.

## What does not run yet

The plan names the Bazel packages and the Lean models a change reaches, and the summary says "not run in CI yet" next to them: no job builds or checks either, so a broken proof in `rattle/` or in a model is not caught by `ci-ok`. The tool that runs the proofs a change reaches is issue 23.

The `stack/` jobs build with the `rustc` that the runner image carries, not with a pinned release: `stack/` has no toolchain file, and the version that builds it cleanly is not recorded anywhere yet. A new Rust release can therefore turn a `stack/` job red without a change here. Each job prints `rustc --version` first, so the log says which one it was. Pinning it is one `rustup toolchain install` line and an environment variable once a version is chosen on purpose.

## Who approves

The ruleset asks for a pull request, the required checks (`ci-ok`, `description`), no deletion, no force push and the merge queue. It does not say who approves: that is in GOVERNANCE.md, and the approval settings of the ruleset are off. Enforcing it for the trusted paths is the open step: a small change of its own after the governance change, because `CODEOWNERS` has to lose its `*` line first; then `require_code_owner_review` can be turned on in `rulesets/main.json`.

## Settings on GitHub

The settings that cannot live in a file are `.github/rulesets/*.json` and the commands below, which a repository
administrator runs once (replace OWNER/REPO):

    gh api -X PUT repos/OWNER/REPO/actions/permissions -F enabled=true -f allowed_actions=selected -F sha_pinning_required=true
    gh api -X PUT repos/OWNER/REPO/actions/permissions/selected-actions -F github_owned_allowed=true -F verified_allowed=false \
      -f 'patterns_allowed[]=Swatinem/rust-cache@*' -f 'patterns_allowed[]=zizmorcore/zizmor-action@*'
    gh api -X PUT repos/OWNER/REPO/actions/permissions/workflow -f default_workflow_permissions=read -F can_approve_pull_request_reviews=false
    gh api -X PUT repos/OWNER/REPO/actions/permissions/fork-pr-contributor-approval -f approval_policy=all_external_contributors
    gh api -X POST repos/OWNER/REPO/rulesets --input .github/rulesets/main.json
    gh api -X POST repos/OWNER/REPO/rulesets --input .github/rulesets/tags.json
