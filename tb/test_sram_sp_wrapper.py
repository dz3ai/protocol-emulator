# SPDX-License-Identifier: Apache-2.0
# cocotb unit tests for sram_sp_wrapper, checked against the REAL IHP
# behavioral SRAM model (RM_IHPSG13_1P_core_behavioral_bm_bist.v).
#
# Race-free by construction: a single sequential BFM drives at each falling
# edge and checks after the following posedge's NBA has settled (next falling
# edge). A cycle-accurate golden model mirrors the macro's always block.
#
# Macro semantics under test (from the PDK model source):
#   * MEN/WEN/REN active-high; BM = bit-level write mask (wbe expanded)
#   * read latency exactly 1 cycle; dout holds while idle
#   * cs&we&re -> write-through (dout next cycle = masked merged data)

import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge

MASK = 0xFFFFFFFF


def bm_from_wbe(wbe: int) -> int:
    bm = 0
    for i in range(4):
        if (wbe >> i) & 1:
            bm |= 0xFF << (8 * i)
    return bm


class Golden:
    """Cycle-accurate python model of the macro's always block."""

    def __init__(self):
        self.mem = {}      # addr -> 32b int (written cells only)
        self.dout = None   # expected rdata: int, or None (X / not yet defined)

    def on_posedge(self, cs, we, re, addr, wdata, wbe):
        if cs and we:
            old = self.mem.get(addr, 0)
            bm = bm_from_wbe(wbe)
            new = (old & ~bm & MASK) | (wdata & bm)
            self.mem[addr] = new
            if re:
                self.dout = new
        elif cs and re:
            # unwritten cell reads as X in sim; tests never do this
            self.dout = self.mem.get(addr, None)
        # else: dout holds
        return self.dout


class BFM:
    """Sequential bus-functional model: one SRAM cycle per step()."""

    def __init__(self, dut):
        self.dut = dut
        self.g = Golden()
        for name, val in (("cs", 0), ("we", 0), ("re", 0),
                          ("addr", 0), ("wdata", 0), ("wbe", 0)):
            getattr(dut, name).value = val

    async def step(self, cs=0, we=0, re=0, addr=0, wdata=0, wbe=0):
        """Drive inputs for exactly one cycle, update golden model, check.

        Returns the observed rdata as int, or None while X."""
        d = self.dut
        await FallingEdge(d.clk)
        d.cs.value = cs
        d.we.value = we
        d.re.value = re
        d.addr.value = addr
        d.wdata.value = wdata
        d.wbe.value = wbe
        await FallingEdge(d.clk)  # posedge in between; NBAs settled
        exp = self.g.on_posedge(cs, we, re, addr, wdata, wbe)
        got = d.rdata.value
        if os.environ.get("DEBUG"):
            mem = d.u_macro.i_SRAM_1P_behavioral_bm_bist.memory
            d._log.info("step: cs=%s we=%s re=%s bm=%r rdata=%r dout_in=%r",
                        cs, we, re, d.bm.value, got, d.dout_in.value)
        got_i = got.to_unsigned() if got.is_resolvable else None
        if exp is not None:
            assert got_i == exp, (
                f"rdata mismatch: got {got_i:#010x}, expected {exp:#010x} "
                f"(addr={addr:#x} cs={cs} we={we} re={re})")
        return got_i

    async def idle(self, n=1):
        for _ in range(n):
            await self.step()

    async def write(self, addr, wdata, wbe=0xF):
        await self.step(cs=1, we=1, re=0, addr=addr, wdata=wdata, wbe=wbe)

    async def read(self, addr):
        return await self.step(cs=1, we=0, re=1, addr=addr)


@cocotb.test()
async def power_up_write_readback(dut):
    """Dout undefined until first access; writes/reads work across the
    address range including both extremes."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    bfm = BFM(dut)
    await bfm.idle(2)                 # no expectation while dout is X
    await bfm.write(0x10, 0xDEADBEEF)
    await bfm.write(0x10, 0xCAFEBABA)  # overwrite same cell
    assert await bfm.read(0x10) == 0xCAFEBABA
    await bfm.write(0x3FF, 0x01234567)  # top address
    await bfm.write(0x000, 0x89ABCDEF)  # bottom address
    assert await bfm.read(0x3FF) == 0x01234567
    assert await bfm.read(0x000) == 0x89ABCDEF
    assert await bfm.read(0x10) == 0xCAFEBABA


@cocotb.test()
async def byte_enable(dut):
    """wbe masks exactly the selected bytes; wbe=0 changes nothing."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    bfm = BFM(dut)
    await bfm.write(5, 0xAABBCCDD)
    await bfm.write(5, 0x11223344, wbe=0b0001)
    assert await bfm.read(5) == 0xAABBCC44
    await bfm.write(5, 0x11223344, wbe=0b0010)
    assert await bfm.read(5) == 0xAABB3344
    await bfm.write(5, 0x11223344, wbe=0b1100)
    assert await bfm.read(5) == 0x11223344
    await bfm.write(5, 0xDEADBEEF, wbe=0b0000)  # masked out entirely
    assert await bfm.read(5) == 0x11223344


@cocotb.test()
async def read_latency_exactly_one(dut):
    """Dout must NOT change in the request cycle itself, and must be valid
    one cycle later (not two)."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    bfm = BFM(dut)
    await bfm.write(7, 0x5A5AA5A5)
    v_before = await bfm.read(7)               # establishes a defined dout
    assert v_before == 0x5A5AA5A5
    await bfm.write(8, 0x00C0FFEE)
    # drive a request to addr 8 at the falling edge; dout must still hold the
    # old value at that instant (no same-cycle update)
    await FallingEdge(dut.clk)
    dut.cs.value = 1
    dut.we.value = 0
    dut.re.value = 1
    dut.addr.value = 8
    assert dut.rdata.value.to_unsigned() == 0x5A5AA5A5, (
        f"dout changed in the request cycle: {dut.rdata.value}")
    await FallingEdge(dut.clk)                  # posedge consumed the request
    assert dut.rdata.value.to_unsigned() == 0x00C0FFEE, (
        f"dout not valid one cycle after request: {dut.rdata.value}")
    # and it must HOLD afterwards (not drop two cycles later)
    await FallingEdge(dut.clk)
    assert dut.rdata.value.to_unsigned() == 0x00C0FFEE


@cocotb.test()
async def back_to_back_reads_no_bubble(dut):
    """Consecutive-cycle reads (sequencer prefetch pattern): after the first
    result, every cycle must yield the next address's data."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    bfm = BFM(dut)
    for a in range(16):
        await bfm.write(a, 0x10000 + a)
    for a in range(16):                          # re held every cycle
        got = await bfm.step(cs=1, we=0, re=1, addr=a)
        assert got == 0x10000 + a, f"stream cycle {a}: {got:#x}"


@cocotb.test()
async def write_through(dut):
    """cs&we&re same cycle: dout next cycle = the masked MERGED data."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    bfm = BFM(dut)
    await bfm.write(9, 0xAABBCCDD)
    await bfm.write(9, 0x11112222, wbe=0b0011)   # mem = 0xAABB2222
    got = await bfm.step(cs=1, we=1, re=1, addr=9,
                         wdata=0x44448888, wbe=0b1100)
    assert got == 0x44442222, f"write-through dout {got:#x}"
    assert await bfm.read(9) == 0x44442222       # memory holds merged value


@cocotb.test()
async def dout_holds_when_idle(dut):
    """cs=0 or enabled-but-idle: dout keeps its last value."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    bfm = BFM(dut)
    await bfm.write(3, 0x13579BDF)
    assert await bfm.read(3) == 0x13579BDF
    for _ in range(5):
        await bfm.step(cs=0, we=0, re=0)         # deselected
    for _ in range(2):
        await bfm.step(cs=1, we=0, re=0)         # selected but idle
    assert dut.rdata.value.to_unsigned() == 0x13579BDF


@cocotb.test()
async def deselected_write_ignored(dut):
    """cs=0: even we=1 must not modify memory."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    bfm = BFM(dut)
    await bfm.write(4, 0x0F0F0F0F)
    await bfm.step(cs=0, we=1, re=0, addr=4, wdata=0xFFFFFFFF)  # must not stick
    assert await bfm.read(4) == 0x0F0F0F0F


@cocotb.test()
async def random_ops(dut):
    """200 random ops vs golden model; full-word write on first touch of a
    cell (avoids X-vs-model ambiguity on unwritten bytes)."""
    import random
    rng = random.Random(20261221)
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    bfm = BFM(dut)
    for _ in range(200):
        addr = rng.randrange(1024)
        if addr not in bfm.g.mem or rng.random() < 0.7:
            await bfm.write(addr, rng.getrandbits(32),
                            wbe=0xF if addr not in bfm.g.mem else rng.randrange(16))
        else:
            await bfm.read(addr)
