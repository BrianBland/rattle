# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Collect per-declaration task costs from an existing AnTT project report."""

import argparse
import csv
import json
import os
from pathlib import Path
import subprocess
import sys


def collect(antt, project, report):
    limit = report["limits"]["steps"]
    if report["exit_status"] or report["caught"] or report["cache_write_failure"]:
        raise ValueError("a complete, successful project report is required")
    sources = project / "src"
    source_by_target = {file.resolve(): file for file in sources.rglob("*.antt")}
    for module in report["modules"]:
        if not module["file"]:
            continue
        file = Path(os.path.abspath(module["file"]))
        if not file.is_relative_to(sources):
            file = source_by_target.get(file.resolve())
            if file is None:
                continue
        if module["steps"] is None:
            raise ValueError(f"project report reused {file}; start with an empty cache")
        result = subprocess.run(
            [antt, "report", file], stdout=subprocess.PIPE, check=True
        )
        data = json.loads(result.stdout)
        if data["caught"]:
            raise ValueError(f"AnTT caught a failure while reporting {file}")
        for declaration in data["declarations"]:
            steps = declaration["steps"]
            task = steps["largest_task"]
            spent = steps["spent"] or {}
            line = declaration["span"]["start"][0]
            most = max(task["elaboration"], task["kernel"])
            yield (
                most, limit, module["name"], declaration["name"],
                file.relative_to(project).as_posix(), line,
                declaration["kind"], declaration["status"],
                task["elaboration"], task["kernel"], steps["generated"],
                max((call["steps"] for call in spent.get("tactic_calls", [])), default=None),
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("antt", type=Path)
    parser.add_argument("project", type=Path)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    if not os.environ.get("ANTT_CACHE_DIR"):
        parser.error("set ANTT_CACHE_DIR to the cache filled by the project report")
    report = json.loads(args.report.read_bytes())
    rows = sorted(
        collect(args.antt.resolve(), args.project.resolve(), report),
        key=lambda row: (-row[0], row[2:6]),
    )
    if not rows:
        parser.error("no declarations in the project report")
    out = csv.writer(sys.stdout, dialect="excel-tab", lineterminator="\n")
    out.writerow([
        "largest_task_steps", "step_limit", "module", "declaration", "file", "line",
        "kind", "status", "elaboration_max", "kernel_max", "generated_steps_total",
        "largest_reported_tactic_steps",
    ])
    out.writerows(rows)


if __name__ == "__main__":
    main()
