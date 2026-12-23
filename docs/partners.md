# Partner projects

Projects of other people that are built with a published Rattle compiler, so that anyone can see whether the release builds real programs, how long it takes, and whether a build gives the same bytes twice. The list is `tools/partners/projects.json`: the project, its address, a pinned commit, and its Bazel targets. A project is on it only after its author agreed.

Each target is built twice, each time with a new output volume and a new product volume, in a container without network. The table has what the last run found.

<!-- results: python3 tools/partners/check.py --table results.jsonl -->
| project | target | exit | seconds (run 1, 2) | peak memory | size | same bytes twice | compiler |
|---|---|---|---|---|---|---|---|
| bob | `//:bob` | 0, 0 | 17, 18 | 1.1 GiB | 1.17 MB | yes | `49a6dd26898f` |
| bob | `//:bob_proved` | 0, 0 | 540, 691 | 8.9 GiB | 1.59 MB | yes | `49a6dd26898f` |

The run of this table: preview 2 as it was published (`rattle-x86_64-linux.tar.xz`), before Cascabel joined the list, on a machine that did other work beside it. So the seconds are rough, and the rest isn't.

"Peak memory" is the largest sum of the resident sizes of all processes in the container, sampled every two seconds. "Same bytes twice" says whether the two products of one target have the same SHA-256. The compiler is named by the first 12 digits of its SHA-256; `results.jsonl` of a run has the full hashes, the exit status of both runs and the size.

## The projects

| project | what it does | how it is checked |
|---|---|---|
| [Bob](https://github.com/Bndrwe/bob) | A 3D modeling, lighting and rendering engine for AI agents | Proved in part: its `BUILD.bazel` says that `//:bob_proved` proves every operator, index and float operation in `src/` safe, and the contracts of its `kernel`. The release binary `//:bob` is built with the proofs skipped |
| [Cascabel](https://github.com/jsl/cascabel) by [Justin Leitgeb](https://github.com/jsl) | A web framework for Rattle | At the project's own compiler pin the [core contracts are proved](https://github.com/jsl/cascabel/blob/9c306294f909b70a8d8f114bd432158e3522557f/core/PROOF-STATUS.md). The notes app has a self-check that the partner build does not run. The server is experimental and has no whole-server proof. |

[Cascabel's listing](https://github.com/rattle-foundation/rattle/issues/327) adds two targets for the next run. The `module` layout overrides the project's Rattle module with the release checkout during fetch, build and product lookup. For a target with several outputs, such as the core library, the byte comparison covers only the first file from `bazel cquery --output=files`. The build still checks the whole target.

"Proved" means that AnTT checks a stated property, and only that property; "tested" means that tests run it; "experiment" means that its author does not offer it for use yet. The words about a project are about the pinned commit.

The [README](../README.md#working-with) also names projects that we work with and that this check does not build. Elsewhere, [rattlebell](https://rattlebell.com) is an independent registry of Rattle packages, not run by this project.

## Ask to be listed

[Open an issue](https://github.com/rattle-foundation/rattle/issues/new/choose) as the author of the project, or with its author's yes written in the issue. Give its name, its address, what it does, whether it is proved, tested or an experiment, the commit to pin and the Bazel targets to build.

A listing is no review and no recommendation. Nobody here has audited a listed project, and a build that passes says that it builds, not that it is correct or safe. The author can ask to be taken off at any time.

## We use this in earnest

Nobody is listed here yet. The [README](../README.md#status) advises against production use today.

## Repeat it

You need Docker, Python 3.9 or newer, and the package of a release (`rattle-x86_64-linux`, as a `.tar.xz` or a `.tar.gz`):

    python3 tools/partners/check.py --package rattle-x86_64-linux.tar.xz --out results.jsonl
    python3 tools/partners/check.py --table results.jsonl

The script reads the package as a stream and refuses a name outside its folder and a link that is absolute, uses `..` or leaves the folder. It fetches this repository at the commit that the package was built from, and each project at its pinned commit. Then, for each target, twice: `bazel fetch` with network, and `bazel build` without. `--only NAME` runs one project (an unknown name is refused); `--docker "docker -H ssh://host"` uses Docker on another machine (a command that starts with `ssh` is refused: ssh would run half of a script outside the container); `--cpus` and `--memory` set the limits (a proof of a large project wants 12 GB).

What this trusts, and what it does not. Nothing of a project runs on your machine: everything runs in containers, as an ordinary user, with no capabilities. The git fetch runs no code of the project. **`bazel fetch` does run code of the project**: it evaluates the project's `MODULE.bazel` and repository rules, which can start any program, and it has network. It sees only the volumes of that one run of that one project (sources, repository cache, output folder), holds no credential, and can write neither this repository's checkout nor the Bazel binary, which are mounted read-only. A project's own `tools/bazel` wrapper is never run (`BAZELISK_SKIP_WRAPPER=1`). The builds have no network at all, and each of the two runs of a target gets new volumes for the sources, the repository cache, the output and the product, with a new checkout and a new `bazel fetch` (so the project is downloaded twice per target); the only volumes that both builds see are the checkout of this repository and the Bazel binary, and both are read-only in a build. So the second build has nothing of the first to read. The hashes of the products and of Bazel are taken afterwards in a container that runs none of the project's code. Seconds and peak memory are read inside the build container, so a project's own code could misstate them. Treat a project you do not know as untrusted, and run the script on a machine that you can throw away.
