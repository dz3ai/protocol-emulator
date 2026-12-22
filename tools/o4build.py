#!/usr/bin/env python3
"""Build a loadable image for the O4 protocol emulator.

    o4build.py SCHEDULE.py [-p PROGRAM.S] [-o OUT] [--clk-hz 50000000]

SCHEDULE.py is a Python file with either ``build(s)`` (called with a fresh
``o4sched.Schedule``) or a module-level ``STEPS`` list of ``(out, oe, cycles)``
tuples. PROGRAM.S is a SERV assembly file (``o4asm``); by default the
standard control program is generated:

    t1 = SCHEDULE_COUNT  -> SEQ_CTRL (0x8000_0000)
    t1 = 1               -> SEQ_START (0x8000_0004)
    loop forever

``SCHEDULE_COUNT`` is predefined for custom programs too.

Outputs (``OUT`` defaults to the schedule path without extension):
    OUT.frames.bin   everything to send over the UART, loader protocol v1.2
    OUT.prog.lst     program listing / disassembly
    OUT.sched.lst    schedule table

Send with o4send.py, or any serial tool: the bytes go out as they are.
"""
import argparse
import importlib.util
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import o4asm   # noqa: E402
import o4sched  # noqa: E402

MMIO_BASE = 0x80000000
M1_ADDR, M2_ADDR = 0x0000, 0x1000        # loader frame addresses (byte addressed)
M1_WORDS, M2_WORDS = 1024, 1024
START16, END16 = b"\xC0\xDE", b"\xD0\xF0"
CLOCK_HZ = 50_000_000

def control_program(count):
    """The standard program: COUNT then START, then spin."""
    return f"""
    li   t1, {count}
    lui  t0, {MMIO_BASE >> 12:#x}
    sw   t1, 0(t0)          # SEQ_CTRL  = COUNT
    li   t1, 1
    sw   t1, 4(t0)          # SEQ_START
here:
    j    here
"""


def frame(addr, payload):
    """One loader block: [start16][addr32][len16][data]."""
    if len(payload) > 0xFFFF:
        raise ValueError(f"block of {len(payload)} bytes is longer than one frame")
    return START16 + addr.to_bytes(4, "little") + len(payload).to_bytes(2, "little") + payload


def load_schedule(path):
    spec = importlib.util.spec_from_file_location("o4_schedule", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    s = o4sched.Schedule()
    if hasattr(mod, "build"):
        mod.build(s)
    else:
        for out, oe, cycles in mod.STEPS:
            s.hold(out, oe, cycles)
    return s


def build(schedule_path, program_path=None, out=None, clk_hz=CLOCK_HZ):
    sched = load_schedule(schedule_path)
    count = sched.count()
    if program_path:
        source = f".equ SCHEDULE_COUNT, {count}\n" + open(program_path).read()
    else:
        source = control_program(count)
    prog = o4asm.assemble(source, base=M1_ADDR)
    if len(prog) > M1_WORDS:
        raise ValueError(f"program is {len(prog)} words, SRAM m1 holds {M1_WORDS}")
    if len(sched.words()) > M2_WORDS:
        raise ValueError("schedule does not fit SRAM m2")   # Schedule already limits entries

    frames = frame(M1_ADDR, prog.to_bytes()) + frame(M2_ADDR, sched.to_bytes()) + END16
    out = out or os.path.splitext(schedule_path)[0]
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(f"{out}.frames.bin", "wb") as f:
        f.write(frames)
    with open(f"{out}.prog.lst", "w") as f:
        f.write(prog.listing + "\n")
    with open(f"{out}.sched.lst", "w") as f:
        f.write(sched.table() + "\n")
    us = sched.end / (clk_hz / 1e6)
    return dict(words=len(prog), entries=count, end_cycle=sched.end, end_us=us, frames=len(frames), out=out)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("schedule")
    ap.add_argument("-p", "--program", help="SERV assembly (default: the control program)")
    ap.add_argument("-o", "--out", help="output base name")
    ap.add_argument("--clk-hz", type=int, default=CLOCK_HZ)
    args = ap.parse_args()
    r = build(args.schedule, args.program, args.out, args.clk_hz)
    print(f"{r['out']}: program {r['words']} words, schedule {r['entries']} entries, "
          f"ends at cycle {r['end_cycle']} ({r['end_us']:.0f} us at {args.clk_hz / 1e6:g} MHz), "
          f"{r['frames']} bytes to send")


if __name__ == "__main__":
    main()
