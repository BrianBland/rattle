-- Copyright 2026 Open Rattle contributors
-- SPDX-License-Identifier: Apache-2.0
import X86.Chip.Claim
import X86.Cycle
import X86.Decode.Encodable

/-! Runs single instructions on the model, for `compare.py`. An input line is `CODE FLAGS R0 .. R15 M0 .. M3`
in hexadecimal: the bytes of one instruction, RFLAGS, the registers in the order of their numbers, and 32 bytes
of memory from `window` on as four little-endian numbers.

The argument says what the model is held to, as `Evidence` does. A vendor (`intel`, `amd`) means its
manual, which leaves some flags open. A chip (`zen3`) means that chip as `Chip/Standing` and `Chip/Results`
describe it, which leaves nothing open here.

The output line is `FLAGS R0 .. M3 FLAGS R0 .. M3`. The first half has the bits that are 1 in every
outcome that the model allows, the second those that are 1 in at least one, so a bit on which they differ is
open. How open bits depend on each other is lost. If the model has no answer, the line is `!` and why.

`x86-oracle family SIGNATURE` prints the chip that the model takes a CPUID signature for, or `none`. -/

open X86

def chips : List (String × Chip) :=
  [("skylake", .skylake), ("cascadeLake", .cascadeLake), ("iceLake", .iceLake),
   ("sapphireRapids", .sapphireRapids), ("emeraldRapids", .emeraldRapids),
   ("graniteRapids", .graniteRapids), ("zen1", .zen1), ("zen2", .zen2), ("zen3", .zen3),
   ("zen4", .zen4), ("zen5", .zen5)]

/-- What the model is held to: a processor for each way to fill in undefined bits, and the profile. -/
structure Held where
  cpus : List CpuModel
  profile : Profile

def processor (vendor : Vendor) (result : ChipResult → (n : Nat) → List Nat → Bits n) : CpuModel where
  vendor := vendor
  cpuid _ _ := ⟨0#32, 0#32, 0#32, 0#32⟩
  result := result
  lacksMsr _ := true
  features := vendor.chipFeatures.contains
  vmx := .absent

/-- Undefined bits are all 0 or all 1. -/
def manual (vendor : Vendor) : Held where
  cpus := [processor vendor fun _ n _ => 0#n, processor vendor fun _ n _ => Bits.allOnes n]
  profile := vendor.profile

def measured (chip : Chip) : Held :=
  let vendor : Vendor := if chip.isIntel then .intel else .amd
  { cpus := [processor vendor fun u n inputs => ((Evidence.measured chip).knownResult u n inputs).getD 0#n]
    profile := vendor.profile.seenOn chip }

def held (name : String) : Option Held :=
  match name with
  | "intel" => some (manual .intel)
  | "amd" => some (manual .amd)
  | _ => (chips.lookup name).map measured

/-- Where `cpu.c` puts the instruction. -/
def codeStart : Nat := 0x20000000

/-- The data that a case has: 16 bytes at the end of one page and 16 at the start of the next. -/
def window : Loc := List.range' 0x20010FF0 32

/-- User code in 64-bit mode. -/
def registers (gpr : List (Bits 64)) (rflags : Bits 64) : Regs :=
  let data := Segment.flatData (.ofBits 0x2B#16) ring3
  { gpr := gpr.zipIdx.foldl (fun t x => t.set (.ofNumber x.2) x.1) (.const 0#64)
    vec := .const 0#512, mask := .const 0#64, rip := Bits.ofNat 64 codeStart, flags := .ofBits rflags
    systemFlags := .ofBits 0x202#64
    mxcsr := .initial, pkru := 0#32, ssp := 0#64, x87 := .initial, tiles := .initial
    cs := .flatCode64 (.ofBits 0x33#16) ring3
    ss := data, ds := data, es := data, fs := data, gs := data
    ldtr := .empty (.null ring0), tr := ⟨⟨.null ring0, ⟨0#64, 0xFFFF#32⟩, 0x8B#16⟩, .b32⟩
    gdtr := ⟨0#64, 0#16⟩, idtr := ⟨0#64, 0#16⟩, cpl := ring3
    cr0 := .ofBits 0x80000011#64, cr2 := 0#64, cr3 := .ofBits 0#64
    cr4 := .ofBits 0x20#64, cr8 := 0#4, xcr0 := (Xcr0.ofBits 1#64).get rfl
    efer := .known 0x500#64, debug := .initial, xss := 0#64
    xfd := 0#64, xfdErr := 0#64, pkrs := 0#32, uintr := .initial, virt := .initial
    pasid := 0#64, userMsrCtl := 0#64
    star := .ofBits 0#64, lstar := 0#64, cstar := 0#64, fmask := 0#64, kernelGsBase := 0#64
    sysenter := ⟨.null ring0, 0#64, 0#64, 0#16⟩, tscAux := 0#32, tscAdjust := 0#64
    cet := .initial, fred := .initial
    pat := 0x0007040600070406#64, hidden := .initial }

/-- Whether a choice is only about the pieces of a memory access and their order. -/
def aboutPieces : Choice → Bool
  | .tearInLine | .tearAligned16 | .tearUnpromised | .tearInsideLine | .storeTearsMidLine | .tearInsideWord
  | .tearIntoBytes | .accessesReorder | .loadsReorder | .storesReorder | .laterFaultFirst
  | .linesTranslatedApart | .pagesTranslatedTwice => true
  | _ => false

/-- The registers and the memory at the end, for each way to answer that the profile admits. The processor's
own function gives an undefined flag, so that a result is `free` is never taken up: `manual` tries both values
anyway. An address is its own translation, and nothing else uses the memory, so a store lands at once. An
instruction that asks for other memory or anything else gets no answer.

The ways to cut an access into pieces and to order them are too many to try, so `torn` picks one of two: whole
and in order, or as many pieces as the profile admits, the last first. A way left out here can show as a
difference, but can't hide one. -/
def outcomes (p : Profile) (torn : Bool) (m : Contents) : Prog Regs → Except String (List (Regs × Contents))
  | .ret r => .ok [(r, m)]
  | .exit (.raise _) => .error "it raises an exception"
  | .exit (.stuck _) => .error "the model makes no claim about it"
  | .exit _ => .error "it stops the processor"
  | .ask (.choice d) k => do
    if aboutPieces d then return ← outcomes p torn m (k (if (p d).admits torn then torn else !torn))
    let no ← if (p d).admits false then outcomes p torn m (k false) else pure []
    let taken := (p d).admits true && !(d matches .free _ && (p d).admits false)
    let yes ← if taken then outcomes p torn m (k true) else pure []
    return no ++ yes
  | .ask (.any bound) k => outcomes p torn m (k (if torn then bound else 0))
  | .ask (.translate la _) k => outcomes p torn m (k (.ok la.toNat))
  | .ask (.load loc) k => do
    inWindow loc
    outcomes p torn m (k (m.read _ loc))
  | .ask (.store _ bytes) k => do
    inWindow bytes.loc
    outcomes p torn (m.write bytes) (k ())
  | .ask (.rmw _ loc f) k => do
    inWindow loc
    let old := m.read _ loc
    outcomes p torn (m.write (loc.place (f old))) (k old)
  | .ask _ _ => .error "it asks for more than registers and memory"
where
  inWindow (loc : Loc) : Except String Unit :=
    if loc.all window.contains then .ok () else .error "it reaches memory outside the window"

def parseHex (s : String) : Option Nat :=
  if s.isEmpty then none else
    s.toList.foldlM (init := 0) fun n c =>
      if c.isDigit then some (16 * n + (c.toNat - '0'.toNat))
      else if 'a' ≤ c && c ≤ 'f' then some (16 * n + (c.toNat - 'a'.toNat + 10))
      else none

def parseBytes : List Char → Option (List Byte)
  | [] => some []
  | a :: b :: rest => do
    let x ← parseHex (.ofList [a, b])
    return Bits.ofNat 8 x :: (← parseBytes rest)
  | _ => none

def hex (x : Bits 64) : String := .ofList (Nat.toDigits 16 x.toNat)

/-- The window as four numbers. -/
def words (m : Contents) : List (Bits 64) :=
  (List.range 4).map fun n => m.read 64 ((window.drop (8 * n)).take 8)

def filled (words : List (Bits 64)) : Contents :=
  words.zipIdx.foldl (fun m x => m.write (Loc.place ((window.drop (8 * x.2)).take 8) x.1)) (.const 0#8)

def numbers (x : Regs × Contents) : List (Bits 64) :=
  x.1.flags.toBits :: ((List.range 16).map fun n => x.1.gpr.get (.ofNumber n)) ++ words x.2

def runOn (h : Held) (code : List Byte) (r : Regs) (m : Contents) (cpu : CpuModel) :
    Except String (List (Regs × Contents)) := do
  let some i := decodeBytes { cpu, mode := r.mode, apxEnabled := false, allSegments := false } code
    | .error "the model does not decode it"
  let past := { r with rip := r.rip + Bits.ofNat 64 code.length }
  let run := (i.runWithTraps r).run cpu past
  return (← outcomes h.profile false m run) ++ (← outcomes h.profile true m run)

def answer (h : Held) (line : String) : Except String String := do
  let code :: rest := line.splitOn " " | .error "an empty line"
  let some code := parseBytes code.toList | .error "the bytes cannot be read"
  let some (flags :: state) := rest.mapM parseHex | .error "a number cannot be read"
  if state.length != 20 then .error "not 16 registers and 4 numbers of memory"
  let (gpr, memory) := (state.map (Bits.ofNat 64)).splitAt 16
  let r := registers gpr (Bits.ofNat 64 flags)
  let first :: more := (← h.cpus.mapM (runOn h code r (filled memory))).flatten.map numbers | .error "no outcome"
  let both := more.foldl (·.zipWith (· &&& ·) ·) first
  let either := more.foldl (·.zipWith (· ||| ·) ·) first
  return " ".intercalate ((both ++ either).map hex)

partial def loop (h : Held) (input output : IO.FS.Stream) : IO Unit := do
  let line ← input.getLine
  if line.isEmpty then return
  match answer h line.trimAscii.toString with
  | .ok s => output.putStrLn s
  | .error e => output.putStrLn ("! " ++ e)
  loop h input output

def main : List String → IO UInt32
  | ["family", signature] => do
    let some x := parseHex signature | IO.eprintln "the signature is not hexadecimal"; return 2
    IO.println (((chips.find? (·.2.includes (Bits.ofNat 32 x))).map (·.1)).getD "none")
    return 0
  | [name] => do
    let some h := held name | IO.eprintln s!"no vendor or chip {name}"; return 2
    loop h (← IO.getStdin) (← IO.getStdout)
    return 0
  | _ => do
    IO.eprintln "usage: x86-oracle VENDOR|CHIP, or x86-oracle family SIGNATURE"
    return 2
