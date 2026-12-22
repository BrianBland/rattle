#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""What the workflow runs.

    python3 tools/tasks/run.py event     # one issue comment: the event file names the issue, nothing else is trusted
    python3 tools/tasks/run.py sweep     # the scheduled run: unanswered commands, pull requests, leases

Text of comments reaches this program only through GitHub's API, as data. The token is the
workflow's own GITHUB_TOKEN; there is no other secret.
"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import api  # noqa: E402
import bot  # noqa: E402


def main(argv=None, client=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1 or argv[0] not in ("event", "sweep"):
        print(__doc__, file=sys.stderr)
        return 2
    client = client or api.Client.from_env()
    if not client.token:
        print("run.py: GITHUB_TOKEN is not set", file=sys.stderr)
        return 2
    b = bot.Bot(client)
    if argv[0] == "event":
        with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as f:
            event = json.load(f)
        b.attempt("event", b.handle_event, event)
        ok = not b.errors
    else:
        ok = b.sweep()
    for e in b.errors:
        print(f"::error::{e}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
