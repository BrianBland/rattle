# tools

Scripts for working on this repository: checks to run before a pull request, git hooks, and a script that merges changes from another tree.

| File | What it does |
|---|---|
| [`check.py`](check.py) | Runs on your machine the repository checks that CI runs: links, names, notes, the scripts' own tests. Start here: `python3 tools/check.py`. It needs Python 3.9 or newer, and it says which steps it could not run. |
| [`hooks/`](hooks) | Optional git hooks. `git config core.hooksPath tools/hooks` turns them on for your clone. |
| [`no-core-in-checkout.sh`](no-core-in-checkout.sh) | Fails if a large core dump lies in the checkout. The pre-commit hook calls it. |
| [`sync/`](sync) | Merges the main branch of a related project into this one, after moving its files to our layout. Maintainers use it; see [`docs/project/SYNC.md`](../docs/project/SYNC.md). |

The checks themselves live in [`.github/scripts`](../.github/scripts). The tools of each part have their own folder: [`antt/tools`](../antt/tools) and [`rattle/tools`](../rattle/tools).
