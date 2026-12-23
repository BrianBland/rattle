# The x86 model against a processor

Runs single x86-64 instructions on the processor of this machine and in the Lean model, and compares the
status flags and the registers after them. Anyone can run it, and the report names the processor. Issue
[#137](https://github.com/rattle-foundation/rattle/issues/137).

    lake build                                          # in x86-model/x86-oracle/
    python3 compare.py                                  # 500 cases for each form, seed 1
    python3 compare.py --form sar_i --count 5000 --seed 7
    python3 plant.py                                    # six planted bugs in the model, all must be found

It needs Lean (through elan), Python 3.10 or later and a C compiler that takes GNU assembly (`gcc` or `clang`),
on Linux or Windows. On Windows, git must check out symbolic links, since parts of the model are links.

| File | Contents |
|---|---|
| `cpu.c` | Sets the flags and registers, runs one instruction, and prints them after it |
| `Main.lean` | Decodes the same bytes with the model, runs them in 64-bit user mode, and prints what it allows |
| `compare.py` | Makes the cases, runs both, compares, and reports by form |
| `plant.py` | Checks that a wrong model is noticed |

## The two comparisons

The model is asked for each of the two levels of evidence in `x86/lean/X86/Chip/Claim.lean`.

- **The vendor's manual.** The manuals leave some flags undefined, such as AF after AND. The model then allows
  either value, and so does the comparison. The report counts these for each form (`open: AF 500`), because a
  model that leaves too much open would still agree. Read these counts too.
- **The processor's family**, if the model describes it (`Chip.includes`). The model then says what each
  undefined flag is, so nothing is open and every bit has to agree.

`--chip zen3` holds the model to a family that the processor does not report. The model claims nothing for
such a processor, so a difference there is no bug.

## What is compared

All six status flags, and all 16 registers except RSP, for 22 mnemonics in 47 forms and in 8, 16, 32 and 64
bits. `--list` names the forms.

| Forms | Operands |
|---|---|
| `add` `or` `adc` `sbb` `and` `sub` `xor` `cmp` `test` | `_rr` two registers, `_ri` a register and a constant, in each encoding |
| `inc` `dec` `not` `neg` | a register |
| `rol` `ror` `rcl` `rcr` `shl` `shr` `sar` | `_1` by one, `_i` by a constant, `_cl` by CL; counts above the width too |
| `mul` `imul` | `_r` into RDX:RAX; `imul_rr`; `imul_rri` |

Registers include AH, CH, DH and BH, and R8 to R15. Values are often at an edge: 0, all ones, the sign bit,
and pairs that carry, overflow or cancel exactly.

## What is not

Memory operands, RSP, instructions that fault (so DIV too), jumps, vectors, sequences, 16- and 32-bit code, and
the order of memory accesses. RIP is not compared, but an instruction has to be as long for the processor as it
is for the model, or the next bytes stop the run. The model starts from the decoded bytes, so its fetch and its
page walks are not reached.
