# SPDX-License-Identifier: Apache-2.0
# cocotb sanity for the sequencer (production widths). Schedule: 3 entries
# at T = 4, 10, 20; pins must switch exactly when the cycle counter reaches
# T_i and hold the last entry after done.

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge

ENTRIES = [
    (4,  0xA5A5, 0x0F),   # (T, out[15:0], oe[7:0])
    (10, 0x5678, 0xF0),
    (20, 0xBEEF, 0x3C),
]


async def preload(dut):
    dut.pre_we.value = 1
    for i, (t, o, oe) in enumerate(ENTRIES):
        for _ in range(2):
            await FallingEdge(dut.clk)
        dut.pre_addr.value = 2 * i
        dut.pre_wdata.value = t
        for _ in range(2):
            await FallingEdge(dut.clk)
        dut.pre_addr.value = 2 * i + 1
        dut.pre_wdata.value = (oe << 16) | o
        for _ in range(2):
            await FallingEdge(dut.clk)
    dut.pre_we.value = 0
    dut.pre_addr.value = 0
    dut.pre_wdata.value = 0


@cocotb.test()
async def plays_three_entry_schedule(dut):
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    dut.rst_n.value = 0
    dut.start.value = 0
    dut.count.value = 0
    dut.pre_we.value = 0
    dut.pre_addr.value = 0
    dut.pre_wdata.value = 0
    for _ in range(3):
        await RisingEdge(dut.clk)
    dut.rst_n.value = 1
    await preload(dut)

    dut.count.value = len(ENTRIES)
    dut.start.value = 1
    await RisingEdge(dut.clk)
    dut.start.value = 0

    # cycle counter is 0 during the cycle right after the start latch;
    # sample mid-cycle (falling edge), then advance to the cycle's end
    expected = [(0, 0, 0)] + ENTRIES          # (from_cycle, out, oe)
    for cyc in range(0, 28):
        await FallingEdge(dut.clk)             # mid-cycle: outputs settled
        want = [e for e in expected if e[0] <= cyc][-1]
        out = dut.out.value.to_unsigned()
        oe = dut.oe.value.to_unsigned()
        assert out == want[1] and oe == want[2], (
            f"cycle {cyc}: out={out:#x} oe={oe:#x}, expected "
            f"out={want[1]:#x} oe={want[2]:#x}")
        if cyc < 20:
            assert dut.running.value, f"cycle {cyc}: must be running"
        await RisingEdge(dut.clk)              # end of cycle cyc
    assert dut.done.value, "done must assert after the last entry"
    assert not dut.running.value
    # hold: pins keep the last entry
    for _ in range(20):
        await RisingEdge(dut.clk)
    assert dut.out.value.to_unsigned() == ENTRIES[-1][1]
    assert dut.oe.value.to_unsigned() == ENTRIES[-1][2]
    assert dut.done.value
