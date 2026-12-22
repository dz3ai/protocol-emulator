# SPDX-License-Identifier: Apache-2.0
# cocotb tests for the loader FSM: serial frames over rxd at baud_div=8.
# Frame: [start 0xC0DE][addr32][len16][data][end 0xC0DE], bytes LSB-first.

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

BAUD_DIV = 8
BIT_NS = BAUD_DIV * 10          # clock period 10ns


class Writer:
    """Collects memory-write transactions from the loader port."""

    def __init__(self, dut):
        self.dut = dut
        self.m1 = []            # (addr, wbe, wdata) per write cycle
        self.m2 = []
        cocotb.start_soon(self._run())

    async def _run(self):
        while True:
            await FallingEdge(self.dut.clk)
            if self.dut.m1_cs.value and self.dut.we.value:
                self.m1.append((self.dut.addr.value.to_unsigned(),
                                self.dut.wbe.value.to_unsigned(),
                                self.dut.wdata.value.to_unsigned()))
            if self.dut.m2_cs.value and self.dut.we.value:
                self.m2.append((self.dut.addr.value.to_unsigned(),
                                self.dut.wbe.value.to_unsigned(),
                                self.dut.wdata.value.to_unsigned()))


class SerialTX:
    """Drives the rxd line at baud_div clocks per bit."""

    def __init__(self, dut):
        self.dut = dut
        self.dut.rxd.value = 1
        self.dut.baud_div.value = BAUD_DIV

    async def byte(self, b, stop=1):
        d = self.dut
        d.rxd.value = 0                                    # start
        await Timer(BIT_NS, unit="ns")
        for i in range(8):
            d.rxd.value = (b >> i) & 1
            await Timer(BIT_NS, unit="ns")
        d.rxd.value = stop                                 # stop
        await Timer(BIT_NS, unit="ns")

    async def frame(self, addr, data, end_magic=True):
        """[start][addr32 LSB-first][len16 LSB-first][data][end]."""
        await self.byte(0xC0)
        await self.byte(0xDE)
        for i in range(4):
            await self.byte((addr >> (8 * i)) & 0xFF)
        n = len(data)
        for i in range(2):
            await self.byte((n >> (8 * i)) & 0xFF)
        for b in data:
            await self.byte(b)
        if end_magic:
            await self.byte(0xD0)                  # end of load
            await self.byte(0xF0)


async def reset(dut):
    dut.rst_n.value = 0
    dut.rxd.value = 1
    await Timer(BIT_NS * 2, unit="ns")
    dut.rst_n.value = 1
    await Timer(BIT_NS, unit="ns")


async def wait_done(dut, timeout_ns=400_000):
    for _ in range(timeout_ns // 10):
        await RisingEdge(dut.clk)
        if dut.done.value:
            return True
    return False


@cocotb.test()
async def program_frame(dut):
    """[start][addr=0x0000][len=8][8 bytes][end] -> 8 m1 writes, done=1."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset(dut)
    w = Writer(dut)
    tx = SerialTX(dut)

    data = [0x93, 0x00, 0x10, 0x11, 0x13, 0x01, 0x22, 0x11]
    await tx.frame(0x0000, data)
    await Timer(2000, unit="ns")
    dut._log.info(f"DBG done after frame = {int(dut.done.value)} active={int(dut.active.value)}")
    assert await wait_done(dut), "done never asserted"

    assert len(w.m1) == 8, f"expected 8 m1 writes, saw {len(w.m1)}"
    assert len(w.m2) == 0, "no m2 writes expected"
    for k, b in enumerate(data):
        waddr, wbe, wdata = w.m1[k]
        assert waddr == k >> 2, f"write {k}: addr {waddr} != {k >> 2}"
        assert wbe == 1 << (k & 3), f"write {k}: wbe {wbe:#x}"
        assert (wdata >> (8 * (k & 3))) & 0xFF == b, (
            f"write {k}: byte lane {k & 3} mismatch")


@cocotb.test()
async def schedule_frame_routes_m2(dut):
    """addr[12]=1 (0x1000) routes writes to m2 (schedule SRAM)."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset(dut)
    w = Writer(dut)
    tx = SerialTX(dut)

    await tx.frame(0x1000, [0x11, 0x22])
    assert await wait_done(dut), "done never asserted"
    assert len(w.m2) == 2, f"expected 2 m2 writes, saw {len(w.m2)}"
    assert len(w.m1) == 0, "no m1 writes expected"
    # byte 0x1000 = schedule SRAM byte 0 = word 0 lane 0
    assert w.m2[0] == (0, 0b0001, 0x11111111), w.m2[0]
    assert w.m2[1] == (0, 0b0010, 0x22222222), w.m2[1]


@cocotb.test()
async def unaligned_start_addr(dut):
    """addr=0x0002 (lane 2): bytes spill across the word boundary."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset(dut)
    w = Writer(dut)
    tx = SerialTX(dut)

    await tx.frame(0x0002, [0xAA, 0xBB, 0xCC])
    assert await wait_done(dut), "done never asserted"
    assert len(w.m1) == 3
    assert w.m1[0] == (0, 0b0100, 0xAAAAAAAA), w.m1[0]   # lane 2 = 0xAA
    assert w.m1[1] == (0, 0b1000, 0xBBBBBBBB), w.m1[1]   # lane 3 = 0xBB
    assert w.m1[2] == (1, 0b0001, 0xCCCCCCCC), w.m1[2]   # word 1 lane 0 = 0xCC


@cocotb.test()
async def bad_end_magic_resync(dut):
    """Wrong end magic: done stays low; the resent frame is picked up via
    the start-magic resync."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset(dut)
    Writer(dut)
    tx = SerialTX(dut)

    await tx.frame(0x0000, [0x55, 0x66], end_magic=False)
    await tx.byte(0xEE)                                  # neither end (D0) nor
    await tx.byte(0xFF)                                  # start (C0): skipped
    for _ in range(50):
        await FallingEdge(dut.clk)
        assert not dut.done.value, "done must not assert on bad magic"

    await tx.frame(0x0000, [0x77])
    assert await wait_done(dut), "resent frame not accepted"


@cocotb.test()
async def two_blocks_then_end(dut):
    """v1.2: two blocks (m1 program, m2 schedule) then one end magic ->
    done only after the end; both blocks written."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset(dut)
    w = Writer(dut)
    tx = SerialTX(dut)

    await tx.frame(0x0000, [0x11, 0x22], end_magic=False)   # program block
    for _ in range(40):
        await FallingEdge(dut.clk)
    assert not dut.done.value, "done must wait for the end magic"
    await tx.frame(0x1000, [0xAA, 0xBB], end_magic=False)   # schedule block
    await tx.byte(0xD0)
    await tx.byte(0xF0)
    assert await wait_done(dut), "done never asserted"
    assert len(w.m1) == 2 and len(w.m2) == 2, (len(w.m1), len(w.m2))
    assert w.m2[0][0] == 0 and w.m2[1][0] == 0             # m2 byte 0/1


@cocotb.test()
async def garbage_bytes_resync(dut):
    """Garbage bytes (clean framing, no start magic) before the frame are
    skipped by the start-magic resync; the loader never falsely triggers."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset(dut)
    w = Writer(dut)
    tx = SerialTX(dut)

    for b in (0x00, 0xFF, 0xC0, 0x55, 0xC0):     # noise incl. half a magic
        await tx.byte(b)
    assert not dut.done.value, "garbage must not trigger done"
    assert len(w.m1) == 0 and len(w.m2) == 0, "garbage must not write"

    await tx.frame(0x0000, [0x99])
    assert await wait_done(dut), "frame after garbage not accepted"
    assert len(w.m1) == 1, f"one write expected, saw {len(w.m1)}"
