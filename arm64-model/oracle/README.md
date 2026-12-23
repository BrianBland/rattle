# The A64 model against a processor

`cpu.c` runs one A64 word from a given state of registers, flags and memory on
the processor it is built for and prints the state after it. `compare.py`
makes random cases for every form that the model has, runs them through
`cpu.c`, asks the model through `Main.lean` (the `a64-oracle` executable), and
names the first difference: the word, its text, the state before and both
states after. Issue #136. Where the code comes from: `NOTICE`.

    lake build a64-oracle                          # in arm64-model/
    python3 oracle/compare.py                      # 200 cases per form, seed 1
    python3 oracle/compare.py --form adds_ext --count 5000 --seed 7
    python3 oracle/plant.py                        # four planted bugs, all must be found

Run it on a machine whose processor is ARM64: Linux (`cc` builds `cpu.c`
against `linux/libkern/OSCacheControl.h`, which stands in for the Mac header
so that `cpu.c` itself stays as it is) or macOS. The exit status is 0 when
every case agrees. `.github/workflows/arm64-oracle.yml` does this, and runs the
planted bugs, on `ubuntu-24.04-arm` and `macos-15` for every change to `arm64-model/`.

On any other machine, `--cc "aarch64-linux-gnu-gcc -static" --emulator
qemu-aarch64-static` runs `cpu.c` under `qemu-user`. **That is an emulator. It
shows that the harness works and that the model agrees with qemu's reading of
the manual; it is no evidence about a processor.**

## What is compared

The 22 mnemonics of the model in 38 forms, 64-bit, each with its own edge
values (0, 1, all ones, the sign bit, carry and overflow boundaries, shift
amounts at the width). After one step, `compare.py` compares the pc, NZCV,
x0 to x29 and the 256 bytes of data that stores can reach. `--list` names the
forms; the count per form is printed after each run.

| Forms | Notes |
|---|---|
| `add`, `adds`, `sub`, `subs` as `_imm`, `_reg`, `_ext` | Rn = 31 is SP in `_imm` and `_ext`; Rd = 31 is XZR where NZCV is set (`cmp`, `cmn`), and SP, which cannot be run, where it is not |
| `and`, `orr`, `eor`, `ands` as `_reg`, `_imm` | LSL only; bitmask immediates that name a mask |
| `movz`, `movk` | all four halfwords |
| `ldr`, `str` | unsigned offset, 64-bit, aligned or not; the offset takes any of the 4096 values of `imm12`, the base lies before the data |
| `ldp`, `stp` as `_post`, `_off`, `_pre` | writeback in the two indexed forms |
| `b`, `bl`, `ret` | only the target is seen: `cpu.c` does not report X30 |
| `b_cond`, `cbz`, `cbnz`, `tbz`, `tbnz` | taken and not taken, all sixteen conditions |

SP: `cpu.c` has no SP of its own, so every case that reads SP (`add x0, sp,
#8`) gets the SP of the processor, which `compare.py` learns with one probe
instruction first and hands to the model. Nothing here writes SP, and no
load or store uses it as its base: either would change the stack that
`cpu.c` returns through.

Branch distances are -200 to 200 instructions, because `cpu.c` has 512 slots of
code and a branch must land in one. The higher bits of `imm14` (`tbz`, `tbnz`),
`imm19` (`b.cond`, `cbz`, `cbnz`) and `imm26` (`b`, `bl`) are therefore only
seen as copies of the sign: a bug in a high bit of one of these fields,
which shows only for a far branch, is not found here. (Found in review by
PrivacyOnion.)

Not compared: 32-bit forms, shifts other than LSL, the inverted logical forms,
other loads and stores, vectors, floating point, and sequences of more than
one instruction. The model decodes none of them, apart from the sequences.
