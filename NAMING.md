# Naming

Open Rattle follows Rust in naming. When Rust has a word for a thing, we use Rust's word. When Rust has none, we use a plain English word that says what the thing does. Never invent a name: no brand, nickname, mascot or pun, for a tool, file, folder, crate, command or concept. A newcomer from Rust should read each name and know the thing.

`python3 -B .github/scripts/naming.py --check` enforces this in CI (the repo checks job):

1. Each folder in `stack/` and each `rattle/bazel/*.bzl` file is named only with words from [Words](#words). To add a word, add its row in the same pull request, with Rust's term or the plain meaning; reviewers see the new word there.
2. A name in [Retired names](#retired-names) may not come back, except in the files its row lists (the history of the decision).

## Rust's names we use

| Ours | Rust's | What it is |
|------|--------|------------|
| `cargo rattle` (the program `cargo-rattle`) | `cargo` | The package manager. Cargo runs any `cargo-NAME` on `PATH` as `cargo NAME` |
| crate | crate | One unit of code that compiles alone |
| package | package | An archive of crates with one manifest |
| `Rattle.json` | `Cargo.toml` | A package's manifest; JSON because Bazel's Starlark has no TOML reader |
| `crates.openrattle.org` | `crates.io` | The package index and its website |
| `openrattleorg/crates-index` | `rust-lang/crates.io-index` | The index repository |
| `crates.bzl` | (none) | The Bazel extension that fetches packages |
| `std` | `std` | The standard library |

## Words

| Word | Meaning |
|------|---------|
| antt | AnTT, the upstream checker of Rattle proofs |
| app | An application |
| assets | Static files an app serves |
| auth | Authentication |
| cargo | Rust's package tool; ours is run through it |
| checked | Checked by a proof or test |
| choice | A choice between rules |
| client | The side that sends requests |
| cloud | Hosting in a cloud |
| compress | Compression |
| crates | Crates, as in Rust |
| crypto | Cryptography |
| datetime | Dates and times |
| db | Database |
| deploy | Deployment |
| dev | Development |
| docs | Documentation |
| files | Files served from a folder |
| foreign | Code from another language |
| guide | The step-by-step guide to building an app with the stack, and the app it builds |
| http | HTTP |
| jobs | Background jobs |
| json | JSON |
| limits | Limits |
| live | Updated live from the server |
| log | Logging |
| logic | Logic (proofs) |
| malloc | Memory allocation |
| metrics | Metrics |
| middleware | Layers around request handlers |
| notes | The example notes app |
| postgres | PostgreSQL |
| primitives | Basic building blocks |
| proofs | Proofs |
| pwa | Progressive web app |
| rattle | Rattle, the language |
| rpc | Remote procedure calls |
| rules | Bazel rules |
| runfiles | Bazel runfiles |
| runtime | Async runtime, as in Rust |
| rust | Rust |
| safety | Safety checks |
| server | The side that answers requests |
| serverless | Functions run by a cloud on demand |
| session | User sessions and cookies |
| src | Source |
| state | App state |
| tls | TLS |
| trusted | Trusted code |
| ui | User interface |
| web | The web and browsers |
| ws | WebSockets |

## Retired names

| Name | Use instead | Kept only in |
|------|-------------|--------------|
| buzztail | `cargo rattle`, crates, `Rattle.json`, `crates.bzl` | rfcs/0000-packages.md, MISTAKES.yaml, .github/scripts/test_naming.py |
| rattle-pkg | `cargo rattle` | rfcs/0000-packages.md |
| packages.openrattle.org | `crates.openrattle.org` | |
