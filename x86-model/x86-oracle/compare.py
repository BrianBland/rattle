#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Runs x86-64 instructions on this processor (cpu.c) and on the Lean model (Main.lean), and compares.

    compare.py [--count N] [--seed S] [--form NAME ...] [--chip CHIP] [--cc CC] [--oracle PATH] [--show K] [--list]

For each form (a mnemonic with an operand shape, say `add_rr`) it makes N random cases from the seed,
runs them on both, and compares the six status flags and 15 registers. It asks the model twice:
- held to the manual of the processor's vendor. A flag that this leaves open may have either value, and
  the report counts those by form;
- held to the processor's own family, if it is one that the model describes. This leaves nothing open.
  `--chip zen3` asks for a family that the processor does not report, which the model does not claim.
It prints the first difference with the bytes, the text and the states.

Exit status: 0 if every case agrees, 1 if one differs or the model has no answer for it, 2 if the
comparison itself fails (a build, a missing program, the processor stopped on a case)."""
import argparse, os, random, re, shlex, subprocess, sys, tempfile, traceback

HERE = os.path.dirname(os.path.abspath(__file__))
FLAGS = {"CF": 1, "PF": 4, "AF": 0x10, "ZF": 0x40, "SF": 0x80, "OF": 0x800}
STATUS = sum(FLAGS.values())
SIZES = (8, 16, 32, 64)
NAMES = "rax rcx rdx rbx rsp rbp rsi rdi r8 r9 r10 r11 r12 r13 r14 r15".split()
NUMBERS = [n for n in range(16) if n != 4]  # RSP is the processor's own
rnd = random.Random()


class HarnessError(Exception):
    pass


class Reg:
    """A register operand: its number in the encoding, its size, and whether it is one of AH, CH, DH and BH."""

    def __init__(self, number, size, high=False):
        self.number, self.size, self.high = number, size, high

    def __str__(self):
        name = NAMES[self.number]
        if self.high:
            return name[1] + "h"
        if self.number >= 8:
            return name + {8: "b", 16: "w", 32: "d", 64: ""}[self.size]
        if self.size == 8:
            return name[1] + "l" if self.number < 4 else name[1:] + "l"
        return {16: name[1:], 32: "e" + name[1:], 64: name}[self.size]

    def code(self):
        return self.number + 4 if self.high else self.number

    def put(self, regs, value):
        shift = 8 if self.high else 0
        mask = (1 << self.size) - 1 << shift
        regs[self.number] = regs[self.number] & ~mask | value << shift & mask


class Case:
    def __init__(self, form, code, text, regs, flags):
        self.form, self.code, self.text, self.regs, self.flags = form, code, text, regs, flags

    def line(self):
        return f"{self.code.hex()} {self.flags:x} " + " ".join(f"{r:x}" for r in self.regs)


def number(size):
    """A value of `size` bits: near a boundary, small, or any."""
    top = 1 << size
    edges = [0, 1, 2, top - 1, top - 2, top // 2, top // 2 - 1, top // 2 + 1, 15, 16, 255 % top]
    return rnd.choice([rnd.choice(edges), rnd.getrandbits(size), rnd.getrandbits(rnd.randint(1, size))])


def partner(size, b):
    """A value that carries, borrows, overflows or cancels with `b` exactly at the edge, or any."""
    top = 1 << size
    return rnd.choice([number(size), number(size), b, -b % top, (-b - 1) % top, (b - 1) % top, (b + 1) % top,
                       (top // 2 - b) % top, (b + top // 2) % top, ~b % top])


def registers():
    regs = [number(64) for _ in range(16)]
    regs[4] = 0
    return regs


def flags():
    return rnd.getrandbits(12) & STATUS


def pick(size, count):
    """`count` register operands that one instruction can have: AH, CH, DH and BH exclude a REX prefix."""
    if size == 8 and rnd.random() < .3:
        return [Reg(rnd.randrange(4), 8, rnd.random() < .6) for _ in range(count)]
    return [Reg(rnd.choice(NUMBERS), size) for _ in range(count)]


def encode(size, opcode, rm, reg, imm=b"", rexless=False):
    """`opcode` with a register as r/m. `reg` is a register, or the digit that extends the opcode."""
    digit = reg if isinstance(reg, int) else reg.code()
    rex = (size == 64) << 3 | (digit >> 3) << 2 | rm.code() >> 3
    # SPL, BPL, SIL and DIL are those only with a REX prefix, which is otherwise there at random.
    low = [r for r in (rm, reg) if isinstance(r, Reg) and r.size == 8 and not r.high and 4 <= r.number < 8]
    high = [r for r in (rm, reg) if isinstance(r, Reg) and r.high]
    want = rex or low or (not high and not rexless and rnd.random() < .1)
    return (b"\x66" * (size == 16) + (bytes([0x40 | rex]) if want else b"") + opcode
            + bytes([0xC0 | (digit & 7) << 3 | rm.code() & 7]) + imm)


def little(value, size):
    return (value % (1 << size)).to_bytes(size // 8, "little")


FORMS = {}


def form(name, make):
    def case(size=None):
        code, text, regs = make(size or rnd.choice(SIZES))
        return Case(name, code, text, regs, flags())
    FORMS[name] = case


def two_registers(mnemonic, base, swapped=True):
    """`base` with a byte or a full operand, and at base + 2 the same with the operands exchanged."""
    def make(size):
        regs, (a, b) = registers(), pick(size, 2)
        y = number(size)
        b.put(regs, y)
        if (a.number, a.high) != (b.number, b.high):
            a.put(regs, partner(size, y))
        if swapped and rnd.random() < .5:
            code = encode(size, bytes([base + 2 + (size > 8)]), b, a)
        else:
            code = encode(size, bytes([base + (size > 8)]), a, b)
        return code, f"{mnemonic} {a}, {b}", regs
    form(mnemonic + "_rr", make)


def with_constant(mnemonic, group, digit, accumulator):
    """`group` is the opcode for bytes. ADD and the like also have 0x83, a sign-extended byte."""
    def make(size):
        regs, (a,) = registers(), pick(size, 1)
        wide = min(size, 32)
        value = number(wide)
        shape = rnd.choice(["full", "short", "accumulator"])
        if shape == "short" and group == 0x80 and size > 8:
            value = number(8)
            value -= (value >> 7) << 8
            code = encode(size, b"\x83", a, digit, little(value, 8))
        else:
            value -= (value >> wide - 1) << wide if size == 64 else 0
            if shape == "accumulator":
                a = Reg(0, size)
                code = (b"\x66" * (size == 16) + b"\x48" * (size == 64) + bytes([accumulator + (size > 8)])
                        + little(value, wide))
            else:
                code = encode(size, bytes([group + (size > 8)]), a, digit, little(value, wide))
        a.put(regs, partner(size, value % (1 << size)))
        return code, f"{mnemonic} {a}, {value:#x}", regs
    form(mnemonic + "_ri", make)


def one_register(mnemonic, group, digit):
    def make(size):
        regs, (a,) = registers(), pick(size, 1)
        a.put(regs, number(size))
        return encode(size, bytes([group + (size > 8)]), a, digit), f"{mnemonic} {a}", regs
    form(mnemonic + "_r", make)


def shift(mnemonic, digit):
    def count(size):
        return rnd.choice([0, 1, 2, size - 1, size, size + 1, 31, 32, 63, 64, 255, rnd.getrandbits(8)]) % 256

    def by_one(size):
        regs, (a,) = registers(), pick(size, 1)
        a.put(regs, number(size))
        return encode(size, bytes([0xD0 + (size > 8)]), a, digit), f"{mnemonic} {a}, 1", regs

    def by_constant(size):
        regs, (a,) = registers(), pick(size, 1)
        a.put(regs, number(size))
        n = count(size)
        return encode(size, bytes([0xC0 + (size > 8)]), a, digit, bytes([n])), f"{mnemonic} {a}, {n}", regs

    def by_cl(size):
        regs, (a,) = registers(), pick(size, 1)
        a.put(regs, number(size))
        Reg(1, 8).put(regs, count(size))  # last, as `a` may be CL
        return encode(size, bytes([0xD2 + (size > 8)]), a, digit), f"{mnemonic} {a}, cl", regs
    form(mnemonic + "_1", by_one)
    form(mnemonic + "_i", by_constant)
    form(mnemonic + "_cl", by_cl)


for digit, mnemonic in enumerate("add or adc sbb and sub xor cmp".split()):
    two_registers(mnemonic, digit << 3)
    with_constant(mnemonic, 0x80, digit, digit << 3 | 4)
two_registers("test", 0x84, swapped=False)
with_constant("test", 0xF6, 0, 0xA8)
for mnemonic, group, digit in [("inc", 0xFE, 0), ("dec", 0xFE, 1), ("not", 0xF6, 2), ("neg", 0xF6, 3)]:
    one_register(mnemonic, group, digit)
for digit, mnemonic in [(0, "rol"), (1, "ror"), (2, "rcl"), (3, "rcr"), (4, "shl"), (5, "shr"), (7, "sar")]:
    shift(mnemonic, digit)


def widening(mnemonic, digit):
    def make(size):
        regs, (a,) = registers(), pick(size, 1)
        Reg(0, size).put(regs, number(size))
        a.put(regs, number(size))
        return encode(size, bytes([0xF6 + (size > 8)]), a, digit), f"{mnemonic} {a}", regs
    form(mnemonic + "_r", make)


widening("mul", 4)
widening("imul", 5)


def imul_rr(size):
    size = max(size, 16)
    regs, (a, b) = registers(), pick(size, 2)
    a.put(regs, number(size))
    b.put(regs, number(size))
    return encode(size, b"\x0F\xAF", b, a), f"imul {a}, {b}", regs


def imul_rri(size):
    size = max(size, 16)
    regs, (a, b) = registers(), pick(size, 2)
    b.put(regs, number(size))
    wide = rnd.choice([8, min(size, 32)])
    value = number(wide)
    value -= (value >> wide - 1) << wide
    code = encode(size, b"\x6B" if wide == 8 else b"\x69", b, a, little(value, wide))
    return code, f"imul {a}, {b}, {value:#x}", regs


form("imul_rr", imul_rr)
form("imul_rri", imul_rri)


def build(cc, folder):
    out = os.path.join(folder, "cpu.exe")
    command = shlex.split(cc) + ["-O1", "-o", out, os.path.join(HERE, "cpu.c")]
    try:
        r = subprocess.run(command, capture_output=True, text=True)
    except OSError as e:
        raise HarnessError(f"the C compiler does not run: {e}")
    if r.returncode:
        raise HarnessError("cpu.c did not build:\n" + r.stderr[-3000:])
    return out


def run(command, cases):
    try:
        return subprocess.run(command, input="".join(c.line() + "\n" for c in cases), capture_output=True, text=True)
    except OSError as e:
        raise HarnessError(f"{command[0]} does not run: {e}")


def on_processor(cc, cases):
    """The name of the processor, and for each case the flags and the registers after it."""
    with tempfile.TemporaryDirectory() as folder:
        r = run([build(cc, folder)], cases)
    lines = r.stdout.splitlines()
    if r.returncode or len(lines) != len(cases) + 1:
        at = len(lines) - 1
        case = f"{cases[at].code.hex()}  {cases[at].text}" if 0 <= at < len(cases) else "none"
        raise HarnessError(f"the processor stopped after {max(at, 0)} of {len(cases)} cases, status {r.returncode}; "
                           f"the next was {case}\n{r.stderr[-500:]}")
    return lines[0], [[int(x, 16) for x in line.split()] for line in lines[1:]]


def held_to(oracle, processor, chip):
    """What to hold the model to: the names of the vendor and, if the model describes it, of the family."""
    m = re.match(r"(GenuineIntel|AuthenticAMD), .*, signature ([0-9a-f]+)", processor)
    if not m:
        raise HarnessError(f"the model has only Intel's and AMD's processors, and this is: {processor}")
    r = run([oracle, "family", m[2]], [])
    if r.returncode or not r.stdout.strip():
        raise HarnessError(f"the model does not name the family of {m[2]}: status {r.returncode}\n{r.stderr[-500:]}")
    family = r.stdout.strip()
    return [{"GenuineIntel": "intel", "AuthenticAMD": "amd"}[m[1]]] + [c for c in [chip or family] if c != "none"]


def on_model(oracle, name, cases):
    """For each case the bits that are 1 in every outcome and those that are in some, or why there is no answer."""
    r = run([oracle, name], cases)
    lines = r.stdout.splitlines()
    if r.returncode or len(lines) != len(cases):
        raise HarnessError(f"the model gave {len(lines)} answers to {len(cases)} cases, status {r.returncode}\n"
                           + r.stderr[-1500:])
    answers = []
    for line in lines:
        if line.startswith("! "):
            answers.append(line[2:])
            continue
        x = [int(x, 16) for x in line.split()]
        if len(x) != 34:
            raise HarnessError(f"the model gave {len(x)} numbers in place of 34: {line[:200]}")
        answers.append((x[:17], x[17:]))
    return answers


def differences(real, answer):
    """What differs, and the flags that the model leaves open."""
    if isinstance(answer, str):
        return [f"no answer: {answer}"], 0
    every, some = answer
    wrong = [f"{NAMES[i]}: processor {real[1 + i]:#x}, model {every[1 + i]:#x}" + (" (or more)" if every[1 + i] != some[1 + i] else "")
             for i in NUMBERS if not real[1 + i] == every[1 + i] == some[1 + i]]
    free = every[0] ^ some[0]
    wrong += [f"{name}: processor {int(bool(real[0] & bit))}, model {int(bool(every[0] & bit))}"
              for name, bit in FLAGS.items() if not free & bit and (real[0] ^ every[0]) & bit]
    return wrong, free


def show(state):
    names = " ".join(n for n, bit in FLAGS.items() if state[0] & bit) or "none"
    return f"flags {names}\n    " + " ".join(f"{NAMES[i]}={state[1 + i]:#x}" for i in NUMBERS)


def report(name, forms, count, cases, real, answers, limit):
    """Prints what differs and the counts by form. The number of cases that differ."""
    bad, open_flags, shown = dict.fromkeys(forms, 0), {n: {} for n in forms}, 0
    for c, r, m in zip(cases, real, answers, strict=True):
        wrong, free = differences(r, m)
        for flag, bit in FLAGS.items():
            if free & bit:
                open_flags[c.form][flag] = open_flags[c.form].get(flag, 0) + 1
        if not wrong:
            continue
        bad[c.form] += 1
        if shown < limit:
            shown += 1
            print(f"DIFFERENCE from {name} in {c.form}: {c.code.hex()}  {c.text}\n  " + "\n  ".join(wrong))
            print("  before: " + show([c.flags] + c.regs))
            print("  processor after: " + show(r))
            if not isinstance(m, str):
                print("  model after: " + show(m[0]))
    total = sum(bad.values())
    print(f"model of {name}: {len(cases) - total} of {len(cases)} cases agree")
    for n in forms:
        free = ", ".join(f"{k} {v}" for k, v in open_flags[n].items())
        print(f"  {n:9} {count - bad[n]:6} agree" + (f", {bad[n]} differ" if bad[n] else "") + (f"; open: {free}" if free else ""))
    return total


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--count", type=int, default=500, help="cases for each form")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--form", nargs="+", help="only these forms")
    p.add_argument("--chip", help="hold the model to this family, whatever the processor reports")
    p.add_argument("--cc", default=os.environ.get("CC", "gcc" if os.name == "nt" else "cc"), help="C compiler for cpu.c")
    p.add_argument("--oracle", default=os.path.join(HERE, ".lake", "build", "bin", "x86-oracle" + ".exe" * (os.name == "nt")))
    p.add_argument("--show", type=int, default=1, help="how many differences to print in full")
    p.add_argument("--list", action="store_true", help="list the forms and stop")
    a = p.parse_args()
    if a.list:
        print("\n".join(FORMS))
        return 0
    names = a.form or list(FORMS)
    unknown = [n for n in names if n not in FORMS]
    if unknown or a.count < 1:
        raise HarnessError(f"no form {unknown[0]}; --list shows them" if unknown else "--count must be 1 or more")
    if not os.path.exists(a.oracle):
        raise HarnessError(f"there is no {a.oracle}: run `lake build` in {HERE}")
    cases = []
    for n in names:
        rnd.seed(f"{a.seed}/{n}")  # so the cases of a form do not depend on which others run
        cases += [FORMS[n]() for _ in range(a.count)]
    processor, real = on_processor(a.cc, cases)
    print(f"processor: {processor}\nseed {a.seed}, {a.count} cases for each of {len(names)} forms")
    oracle = os.path.abspath(a.oracle)
    held = held_to(oracle, processor, a.chip)
    if len(held) == 1:
        print("the model does not describe this family, so only the manual is compared")
    bad = [report(h, names, a.count, cases, real, on_model(oracle, h, cases), a.show) for h in held]
    return 1 if any(bad) else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except HarnessError as e:
        print(e, file=sys.stderr)
        sys.exit(2)
    except Exception:  # Python would exit with 1, which says that a case differs
        traceback.print_exc()
        sys.exit(2)
