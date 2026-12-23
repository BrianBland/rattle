#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Plants bugs in a copy of the model, one at a time, and requires compare.py to find each.

    plant.py [compare.py options, e.g. --cc clang]

A comparison that has never failed has not shown that it can. Run `lake build` first: the copy starts from
what is built. Exit status 0 if every bug is found in a form that it can reach, 1 if one is not, 2 if a
bug cannot be planted."""
import os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SHIFTS = ("rol", "ror", "rcl", "rcr", "shl", "shr", "sar")
# what the bug is, the file under X86/, the text, its replacement, the mnemonics that can show it (none: all)
BUGS = [
    ("OF after an addition looks at the operands only", "Arith/Scalar.lean",
     "of := Bits.msb ((a ^^^ x) &&& (b ^^^ x)) }", "of := Bits.msb ((a ^^^ b) &&& (b ^^^ x)) }", ("add", "adc", "inc")),
    ("PF leaves out bit 7", "Arith/Scalar.lean",
     "pf := ((List.range 8).filter", "pf := ((List.range 7).filter", ()),
    ("INC changes CF", "Arith/Scalar.lean",
     "{ addFlags a 1#n x f with cf := f.cf }", "addFlags a 1#n x f", ("inc",)),
    ("a 64-bit shift uses five bits of its count", "Arith/Scalar.lean",
     "| .b64 => 6", "| .b64 => 5", SHIFTS),
    ("a 32-bit result keeps the upper half of the register", "Insn/ReadWrite.lean",
     "setGpr g (if sz.bits <ᵇ 32 then", "setGpr g (if sz.bits ≤ᵇ 32 then", ()),
    ("AH, CH, DH and BH are taken for SPL, BPL, SIL and DIL and the reverse", "Decode/Field.lean",
     "let high := if (← head).rex then none", "let high := if !(← head).rex then none", ()),
]


def main():
    found = 0
    with tempfile.TemporaryDirectory() as folder:
        for part in (("x86", "lean"), ("x86-oracle",)):
            shutil.copytree(os.path.join(HERE, "..", *part), os.path.join(folder, *part))
        ours = os.path.join(folder, "x86-oracle")
        program = os.path.join(ours, ".lake", "build", "bin", "x86-oracle" + ".exe" * (os.name == "nt"))
        for name, source, old, new, mnemonics in BUGS:
            path = os.path.join(folder, "x86", "lean", "X86", *source.split("/"))
            with open(path, encoding="utf-8", newline="") as f:
                text = f.read()
            if text.count(old) != 1:
                print(f"`{old}` is in {source} {text.count(old)} times, not once", file=sys.stderr)
                return 2
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(text.replace(old, new))
            b = subprocess.run(["lake", "build"], cwd=ours, capture_output=True, text=True, encoding="utf-8")
            if b.returncode:
                print(f"the model does not build with this bug: {name}\n{b.stdout[-3000:]}{b.stderr[-1000:]}", file=sys.stderr)
                return 2
            r = subprocess.run([sys.executable, "-I", os.path.join(HERE, "compare.py"), "--count", "200", *sys.argv[1:],
                                "--oracle", program], capture_output=True, text=True, encoding="utf-8")
            first = next((line for line in r.stdout.splitlines() if line.startswith("DIFFERENCE ")), "")
            hit = first.split(" in ")[-1].split("_")[0] if first else ""
            ok = r.returncode == 1 and first and (not mnemonics or hit in mnemonics)
            found += bool(ok)
            print(f"{'FOUND ' if ok else 'MISSED'}  {name}\n        exit {r.returncode}; {first or 'no difference'}", flush=True)
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(text)
    print(f"{found} of {len(BUGS)} planted bugs found")
    return 0 if found == len(BUGS) else 1


if __name__ == "__main__":
    sys.exit(main())
