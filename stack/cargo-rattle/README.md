# cargo rattle (command side)

The command half of [Rattle's package design](../../rfcs/0000-packages.md)
(RFC `0000-packages.md`). AlxcBTW's `rattle/bazel/crates.bzl` is the fetch
half: Bazel reads a package's manifest as data, checks the archive's sha256,
and proves the crates from their source. This is the other half — the tools an
author and a user run outside Bazel:

```console
$ cargo rattle pack [FOLDER]    # make NAME-VERSION.zip; print its sha256
$ cargo rattle add URL          # download, check sha256, write the dependency entry
$ cargo rattle proof-status     # render the verdict table: what proved what
$ cargo rattle publish [FOLDER] # check a package against the index's rules; print its entry
$ cargo rattle yank NAME VERSION REASON   # the entry that yanks a version (or --undo)
```

## Install

The name follows Cargo's rule for extra commands: any program named
`cargo-NAME` on `PATH` runs as `cargo NAME`. Put `stack/cargo-rattle/cargo-rattle`
on `PATH` (or link it into `~/.cargo/bin`), then run `cargo rattle add URL`.
Without Cargo, run `cargo-rattle add URL` directly; both forms do the same.

A package is a `.zip` of source files with a manifest, `Rattle.json`, at the
root of its one top folder. Nothing in it runs when it is fetched.

## Why this crate exists first

`cargo rattle add` takes a URL because there is no index yet (that is issue #405's
job). The fetch half already ships in `crates.bzl`; the command half has no
home, and without it a package author has no way to produce the archive Bazel
expects. Landing it under `stack/` keeps the two halves of one design together.

## Publishing to the index

The package index ([rfcs/0000-package-index.md](../../rfcs/0000-package-index.md)) is a
Git repository, `openrattleorg/crates-index`, with one JSON Lines file for each
package. Publishing is adding one line to one file. `publish` and `yank` make that
line and check it, on your machine, by the rules that the index's validator
(`.github/scripts/crate_index.py`) applies to the pull request, so that a refusal
comes before the pull request and not after it.

```console
$ cargo rattle publish --url https://github.com/you/http/releases/download/v0.1.0/http-0.1.0.zip --license Apache-2.0
cargo rattle: wrote http-0.1.0.zip (48211 bytes); upload exactly this file
cargo rattle: publish http 0.1.0 (sha256 53d6..., 48211 bytes)
  ok    the record is valid, and is the one that the validator builds from the manifest in the archive
  ...
{"t":"owners","github":[{"id":1000001,"login":"you"}]}
{"t":"version","vers":"0.1.0","url":"https://github.com/you/http/...","sha256":"53d6...","size":48211,...}
Nothing was sent.
```

1. `cargo rattle publish` packs the folder (as `pack` does) and prints the entry. It
   needs `--url`, where the archive will be uploaded (a release asset: not GitHub's
   archive of a tag), and a license (`--license`, or `license` in `rattle.toml`).
   `--description` and `--repository` are optional. Without `--url`, the URL of a
   `github.com` `--repository` gives the release asset of this version.
2. Upload the archive it wrote. The same folder packs to the same bytes, so what you
   upload is what `publish` checked.
3. `cargo rattle publish --submit` (same arguments) asks the URL for the archive,
   refuses if the bytes are not the ones it hashed, and then, with your own `gh`
   login, forks the index, adds the line on a branch and opens the pull request.
   It prints those four steps before it takes the first. The bot then validates and
   merges. By hand, you add the printed line to the printed file yourself.

`publish` takes a folder, a `.zip` that `pack` made, or (as the RFC writes it) the
`https://` URL of an uploaded archive, which it downloads. `yank NAME VERSION REASON`
and `yank NAME VERSION --undo` (or `unyank NAME VERSION`) make the `yank` and
`unyank` records the same way. Nothing is ever sent without `--submit`; the only
other thing that calls `gh` is `gh api user`, a read, to learn your numeric id. Give
`--owner ID=LOGIN` to work without `gh`.

The index is read from `--index`: a folder (a checkout of the index repository) or an
address (default: the `main` of the repository on `raw.githubusercontent.com`). What
is checked: the record's every field (version, URL spelling, sha256, size 22 bytes to
32 MiB, crates named after the package, `requires`, `rattle`, description, SPDX
license, repository); the manifest's keys; the names in the archive (V5: one top
folder, no `..`, no Windows device or Bazel file name, depth and length); the host of
the URL against `hosts.txt`; the name against `reserved.txt` and, for a folder index,
against the other names (V2); that the version is new, and that you are an owner of an
existing package; that each `requires` exists and is not yanked. What only the bot
can check is left to it, and `publish` says so: the contents of the zip beyond its
names, a name's likeness to others when the index is an address, and what the URL
serves for the bot.

## Design notes

- **Package names are crate names.** `crates.bzl` accepts lowercase letters
  and digits starting with a letter; dashes (the `rattle-*` repo convention)
  are refused, so a package is named by its crate, not by its repo. `pack`
  says so when it refuses.
- **`pack` synthesises a manifest** from `rattle.toml` + `BUILD.bazel` when no
  `Rattle.json` is present, so an existing repo can be packed today without
  first adopting the new format.
- **Build wiring is excluded from packages.** `crates.bzl` regenerates the
  build file from the manifest, so a package carries none: `pack` skips
  `BUILD.bazel`, `.bzl` files, and workspace metadata (plus `.git`).
- **`add` writes what Bazel re-checks.** The dependency entry holds the
  archive's sha256; Bazel checks the hash at build time, so nothing in the
  manifest has to be believed.
- **32 MiB cap** mirrors `crates.bzl`'s `MOST_BYTES`: a package is source
  code, not a binary distribution.
- **`pack` is reproducible.** The manifest's entry has a fixed time, so packing an
  unchanged folder twice gives the same sha256 (the files carry their own times).
  That is what lets `publish --submit` check an upload against a second packing.
- **The rules are copied, not imported.** `stack/` programs do not read `.github/`,
  so the index rules in `cargo-rattle` are a copy of the validator's, and the tests
  hold both to the validator's own vectors (`tests/fixtures/index_build.json`) and,
  when the validator is in the tree, to its verdict on every entry that `publish` and
  `yank` print.

## Tests

`tests/test_cargo_rattle.py` covers the paths that can fail quietly: packing a
manifest-authored and a synthesised package, the 32 MiB refusal, the name
rules, malformed archives, a missing manifest, a checksum mismatch, and
`proof-status` rendering. Run them with:

```console
$ python3 -m unittest discover -s tests -v
```

`tests/test_publish.py` covers `publish`, `yank` and `unyank`: each rule of the
index that an entry can break has a package that breaks it and is refused with the
validator's code (`license-form`, `name-reserved`, `url-host`, `requires-yanked`,
`zip-name-windows`, ...), a good package gives the exact line, and nothing reaches
`gh` or the network without `--submit` (both are replaced by fakes that record their
calls; no test opens a connection). `tests/fixtures/` holds copies of the index's
first files (see `NOTE.txt` there).

## Status

v0.1.0. `add` is URL-only until the reader of the index lands (`add NAME`,
`update`); `publish` and `yank` make the index's entries. The receipt format (issue #4,
`rattle-pm`) and the index (issue #405) are the next two steps, and this crate is
the surface both land on.