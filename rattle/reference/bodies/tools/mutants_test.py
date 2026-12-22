#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""usage: mutants_test.py

Pairs of bodies that differ in which local one read is of, and in which block an `exit` leaves, and whether mutants.py may
say that both mean the same. If it said so too often then a mutant that survives would go unseen."""
import sys
sys.dont_write_bytecode = True
from mutants import outermost, same_reads

def seq(*those): return ['Mir.seq', those[0], seq(*those[1:])] if those else 'Mir.skip'
def copy(a): return ['Mir.copy', a]
def is_copy(a, b): return ['Mir.assign', a, ['Mir.operand', copy(b)]]
def is_sum(a, b, c): return ['Mir.assign', a, ['Mir.binary', ['Mir.add', 'Mir.strict'], 'Mir.usize', copy(b), copy(c)]]
def back(a): return ['Mir.return', copy(a)]
def leave(depth): return ['Mir.exit', str(depth)]

READS = {  # The read of `r` is of 1 in one body and of 2 in the other.
    'a-copy': (lambda r: seq(is_copy('2', '1'), back(r)), True),
    'a-copy-of-a-copy': (lambda r: seq(is_copy('3', '1'), is_copy('2', '3'), back(r)), True),
    'a-copy-in-a-loop': (lambda r: seq(['Mir.loop', seq(is_copy('2', '1'), is_sum('1', r, '0'))]), True),
    'two-others': (lambda r: seq(back(r)), False),
    'a-copy-before-the-original-changes': (lambda r: seq(is_copy('2', '1'), is_sum('1', '1', '1'), back(r)), False),
    'a-copy-that-changes': (lambda r: seq(is_copy('2', '1'), is_sum('2', '1', '1'), back(r)), False),
    'a-change-in-an-arm': (lambda r: seq(is_copy('2', '1'), ['Mir.cond', copy('0'), seq(is_sum('1', '1', '1')), 'Mir.skip'], back(r)), False),
    'a-change-in-a-block': (lambda r: seq(is_copy('2', '1'), ['Mir.block', seq(is_sum('2', '1', '1'))], back(r)), False),
    'a-change-later-in-the-loop': (lambda r: seq(is_copy('2', '1'), ['Mir.loop', seq(is_sum('3', r, '0'), is_sum('1', '1', '1'))]), False),
    'a-change-in-the-loop-before': (lambda r: seq(is_copy('2', '1'), ['Mir.loop', seq(is_sum('1', '1', '1'))], back(r)), False),
    'a-copy-by-a-call': (lambda r: seq(is_copy('2', '1'), ['Mir.call', '1', ['Mir.function', '7', '[]'], '[]'], back(r)), False),
    'a-copy-in-one-arm': (lambda r: seq(['Mir.cond', copy('0'), seq(is_copy('2', '1')), 'Mir.skip'], back(r)), False),
}
EXITS = {
    'the-last-of-a-block': (seq(['Mir.block', seq(['Mir.block', seq(leave(0))])]), seq(['Mir.block', seq(['Mir.block', seq(leave(1))])]), True),
    'the-last-of-a-loop': (seq(['Mir.loop', seq(['Mir.block', seq(leave(0))])]), seq(['Mir.loop', seq(['Mir.block', seq(leave(1))])]), True),
    'the-loop-and-what-is-around-it': (seq(['Mir.block', seq(['Mir.loop', seq(leave(0))])]), seq(['Mir.block', seq(['Mir.loop', seq(leave(1))])]), False),
    'a-block-with-more-after-it': (seq(['Mir.block', seq(['Mir.block', seq(leave(0))], back('1'))]), seq(['Mir.block', seq(['Mir.block', seq(leave(1))], back('1'))]), False),
    'a-block-in-a-loop-with-more-after-it': (seq(['Mir.loop', seq(['Mir.block', seq(leave(0))], back('1'))]), seq(['Mir.loop', seq(['Mir.block', seq(leave(1))], back('1'))]), False),
}

def main():
    wrong = [name for name, (body, alike) in READS.items() if same_reads(body('1'), body('2')) != alike]
    wrong += [name for name, (a, b, alike) in EXITS.items() if (outermost(a, []) == outermost(b, [])) != alike]
    count = len(READS) + len(EXITS)
    print('\n'.join(f'{it}: judged wrongly' for it in wrong) or f'{count} of {count} pairs of bodies are judged rightly')
    sys.exit(bool(wrong))

if __name__ == '__main__':
    main()
