#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
# Copies the hooks of this folder into .git/hooks. Run it on main, and again when a hook says that it is old.
#
# Do not point core.hooksPath at this folder: Git would then run whatever hook the checked-out branch has here, and
# that is code of whoever wrote the branch. This takes that setting back if an earlier version of the docs gave it to you.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
cd "$here"
case $(git config --local --get core.hooksPath || true) in
  "") ;;
  tools/hooks|"$here") git config --local --unset-all core.hooksPath; echo "install.sh: core.hooksPath is unset" ;;
  *) echo "install.sh: core.hooksPath names another folder, so nothing was changed" >&2; exit 1 ;;
esac
to=$(git rev-parse --path-format=absolute --git-path hooks)
mkdir -p "$to"
for hook in pre-commit pre-push; do
  if [ -e "$to/$hook" ] && ! grep -q MISTAKES.yaml "$to/$hook"; then
    echo "install.sh: $to/$hook is not one of ours, so it stays" >&2; exit 1
  fi
done
for hook in pre-commit pre-push; do install -m 755 "$hook" "$to/$hook"; done
echo "install.sh: pre-commit and pre-push are in $to"
