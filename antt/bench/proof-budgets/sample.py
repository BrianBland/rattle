# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Measure independent fact-list edits in a disposable copy of native.Bits."""

import csv
import json
from pathlib import Path
import subprocess
import sys


SAMPLES = {
    "two-pow-lt-two-pow": (
        "two-pow-pos i", "pow-suc 2 i", "two-pow-le-two-pow (suc i) j h",
    ),
    "mul-two-pow-lt-two-pow": (
        "mul-lt-mul_of_pos_right p (two-pow-pos k)", "pow-add 2 n k",
        "two-pow-le-two-pow (n + k) w q",
    ),
    "lt-two-pow_self": ("lt-two-pow_self n", "pow-suc 2 n"),
    "mod-mul-two": ("mod-zero n", "mod-zero (n / 2)"),
    "bit_and-le_right": ("bit_and_comm a b", "bit_and-le_left b a"),
    "le-bit_or_right": ("bit_or-add-bit_and a b", "bit_and-le_right a b"),
    "bit_or-eq-zero_iff": (
        "bit_or-add-bit_and a b", "le-bit_or_left a b", "le-bit_or_right a b",
    ),
    "bit_xor-lt-two-pow": ("bit_xor-le-bit_or a b", "bit_or-lt-two-pow k a b p q"),
}


def call(facts):
    return "omega (" + ", ".join(facts) + ")"


def report(antt, file):
    result = subprocess.run([antt, "report", "--no-cache", file], stdout=subprocess.PIPE, timeout=180)
    if result.returncode not in (0, 1, 3):
        raise RuntimeError(f"antt report exited {result.returncode}")
    data = json.loads(result.stdout)
    if data["caught"]:
        raise RuntimeError("AnTT reported a caught failure")
    rows = {row["name"]: row for row in data["declarations"] if row["name"] in SAMPLES}
    if rows.keys() != SAMPLES.keys():
        raise RuntimeError(f"sample declarations missing: {SAMPLES.keys() - rows.keys()}")
    return result.returncode, rows


def output(writer, name, variant, exit_status, row, line):
    steps = row["steps"]
    task = steps["largest_task"]
    calls = (steps["spent"] or {}).get("tactic_calls", [])
    tactic_steps = [
        call["steps"] for call in calls
        if call["span"]["start"][0] == line and call["tactic"] == "omega"
    ]
    writer.writerow([name, variant, row["status"], exit_status, task["elaboration"],
                     task["kernel"], max(tactic_steps) if tactic_steps else ""])


def main():
    root = Path(sys.argv[1]).resolve()
    work = (root / "lib/native/src/Bits.antt").resolve()
    if not root.is_relative_to(Path("/dev/shm")) or not work.is_relative_to(root):
        raise ValueError("sample edits must use an archived tree in /dev/shm")
    old = work.read_bytes()
    text = old.decode("utf-8")
    antt = root / "target/release/antt"
    writer = csv.writer(sys.stdout, dialect="excel-tab", lineterminator="\n")
    writer.writerow(["declaration", "variant", "status", "exit_status", "elaboration_max",
                     "kernel_max", "reported_tactic_steps"])
    status, original = report(antt, work)
    if status:
        raise RuntimeError("the unmodified sample file was refused")
    try:
        for name, facts in SAMPLES.items():
            target = call(facts)
            if text.count(target) != 1:
                raise ValueError(f"expected exactly one original call for {name}")
            line = text.count("\n", 0, text.index(target)) + 1
            output(writer, name, "original", status, original[name], line)
            for variant, changed_facts in (
                ("reversed", facts[::-1]),
                ("extra", (*facts, "two-pow-pos 0")),
            ):
                work.write_bytes(text.replace(target, call(changed_facts)).encode("utf-8"))
                exit_status, rows = report(antt, work)
                if rows[name]["reused"]:
                    raise RuntimeError(f"AnTT reused the edited declaration {name}")
                output(writer, name, variant, exit_status, rows[name], line)
                sys.stdout.flush()
    finally:
        work.write_bytes(old)


if __name__ == "__main__":
    main()
