# SPDX-FileCopyrightText: © 2024 Tiny Tapeout
# SPDX-License-Identifier: Apache-2.0
# TinyTapeout test for the protocol emulator (tt_um_dz3ai_protocol_emulator).
#
# The only input is ui_in[0] (UART RX). The image built by tools/o4build.py -
# the SERV program and the sequencer schedule - is loaded over it at the
# production rate (115200 baud from a 50 MHz clock), and the pins are checked
# against the schedule: out = {uio_out, uo_out} takes entry i at cycle T_i and
# keeps it until the next entry; the last entry is held.
import os
import sys

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import o4build   # noqa: E402
import o4sched   # noqa: E402

CLK_NS = 20                 # 50 MHz
BAUD_DIV = 434              # 50 MHz / 115200

# (T, out[15:0], oe[7:0]): distinct, non-zero patterns on both output buses
STEPS = [
    (4, 0x00A5, 0x0F),
    (24, 0x5A01, 0xF0),
    (60, 0xBEEF, 0x3C),
    (100, 0x1C0D, 0xFF),
]
AFTER, BEFORE = 1, 2        # sample cycles after an entry starts / before the next


def image():
    """The loader byte stream for STEPS (see tools/o4build.py)."""
    s = o4sched.Schedule()
    for t, out, oe in STEPS:
        s.at(t, out, oe)
    program = o4build.o4asm.assemble(o4build.control_program(s.count())).to_bytes()
    return o4build.frame(0x0000, program) + o4build.frame(0x1000, s.to_bytes()) + o4build.END16


@cocotb.test()
async def test_project(dut):
    cocotb.start_soon(Clock(dut.clk, CLK_NS, unit="ns").start())

    dut.ena.value = 1
    dut.ui_in.value = 0xFF          # idle UART line
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 10)
    dut.rst_n.value = 1

    # ---- load: start (0), 8 data bits LSB first, stop (1) per byte. The last
    # byte is not given its stop bit here: the loader is done half a bit after
    # the last data bit and SERV may start the sequencer within the stop-bit
    # time, so the pins are watched from then on (the line stays idle high).
    data = image()
    for n, b in enumerate(data):
        for i in range(10 if n < len(data) - 1 else 9):
            bit = 0 if i == 0 else 1 if i == 9 else (b >> (i - 1)) & 1
            dut.ui_in[0].value = bit
            await ClockCycles(dut.clk, BAUD_DIV)
    dut.ui_in[0].value = 1

    def pins():
        return int(dut.uo_out.value) | (int(dut.uio_out.value) << 8), int(dut.uio_oe.value)

    # ---- SERV boots, writes COUNT and START; the pins are 0 until the first
    # schedule entry is driven
    first = (STEPS[0][1], STEPS[0][2])
    for _ in range(20_000):
        await FallingEdge(dut.clk)
        if pins() == first:
            break
    else:
        assert False, "the sequencer never drove the first schedule entry"

    # ---- from here on, count cycles relative to the first entry (cycle T_0)
    pos = 0

    async def goto(cycle):
        nonlocal pos
        while pos < cycle:
            await FallingEdge(dut.clk)
            pos += 1

    t0 = STEPS[0][0]
    for i, (t, out, oe) in enumerate(STEPS):
        want = (out, oe)
        await goto(t - t0 + AFTER)
        assert pins() == want, f"entry {i}: pins {pins()}, expected {want}"
        nxt = STEPS[i + 1][0] if i + 1 < len(STEPS) else t + 40
        await goto(nxt - t0 - BEFORE)
        assert pins() == want, f"entry {i} did not hold until cycle {nxt}: pins {pins()}"
