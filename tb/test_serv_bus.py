# SPDX-License-Identifier: Apache-2.0
# cocotb unit tests for serv_bus: SERV-like request BFMs vs a golden memory,
# with the real PDK behavioral SRAM model behind the wrapper.
#
# BFM structure: ONE falling edge per clock cycle - at each fall we first
# check the cycle that just ended (golden update, ack pulses, rdt, routing)
# and then drive the next cycle's inputs. No "gap" cycles (a naive
# drive-then-check-then-drive pattern leaves the inputs held across an extra
# unmodeled cycle, which the bus legitimately answers with another ack).
#
# Focus properties:
#   * one ack pulse per granted request cycle (dbus_cyc is combinational and
#     held one extra cycle in real SERV - the self-suppress handles it)
#   * ack + rdt valid together, one cycle after the request
#   * ibus static priority under overlap; dbus write gated off meanwhile
#   * byte-lane store semantics (caller lane-aligns dat, sel marks lanes)

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge

from test_sram_sp_wrapper import Golden, bm_from_wbe

MASK = 0xFFFFFFFF


class BusBFM:
    """Tick-based race-free driver/checker: one falling edge per cycle."""

    def __init__(self, dut):
        self.dut = dut
        self.g = Golden()
        self.i_ack_pulses = 0
        self.d_ack_pulses = 0
        self.last_rdt = None          # rdata observed at the latest check
        self.last_i_ack = False
        self.last_d_ack = False
        self._last = None             # inputs of the cycle that just ended
        self._drive(0, 0, 0, 0, 0, 0, 0)

    def _drive(self, iadr, icyc, dadr, ddat, dsel, dwe, dcyc):
        d = self.dut
        d.ibus_adr.value = iadr
        d.ibus_cyc.value = icyc
        d.dbus_adr.value = dadr
        d.dbus_dat.value = ddat
        d.dbus_sel.value = dsel
        d.dbus_we.value = dwe
        d.dbus_cyc.value = dcyc
        self._last = (iadr, icyc, dadr, ddat, dsel, dwe, dcyc)

    def _check(self):
        """Evaluate the cycle that just ended (inputs in self._last)."""
        d = self.dut
        (iadr, icyc, dadr, ddat, dsel, dwe, dcyc) = self._last
        grant_ibus = icyc
        grant_dbus = bool(dcyc) and not icyc
        cs = 1 if (grant_ibus or grant_dbus) else 0
        we = 1 if (grant_dbus and dwe) else 0
        re = 1 if (cs and not we) else 0
        addr = (iadr >> 2) if grant_ibus else ((dadr >> 2) & 0x3FF)
        wdata = ddat if grant_dbus else 0
        wbe = dsel if grant_dbus else 0
        exp_dout = self.g.on_posedge(cs, we, re, addr, wdata, wbe)

        if d.ibus_ack.value:
            self.i_ack_pulses += 1
        if d.dbus_ack.value:
            self.d_ack_pulses += 1
        self.last_i_ack = bool(d.ibus_ack.value)
        self.last_d_ack = bool(d.dbus_ack.value)

        rdt = d.ibus_rdt.value
        self.last_rdt = rdt.to_unsigned() if rdt.is_resolvable else None
        if exp_dout is not None:
            assert self.last_rdt == exp_dout, (
                f"rdt {self.last_rdt:#x} != golden {exp_dout:#x} "
                f"(iadr={iadr:#x} dadr={dadr:#x} cs={cs} we={we} re={re})")

        # routing: comb outputs still reflect the just-ended cycle's inputs
        assert d.cs.value == cs, f"cs {d.cs.value} != {cs}"
        assert d.we.value == we, f"we {d.we.value} != {we}"
        assert d.re.value == re, f"re {d.re.value} != {re}"
        if cs:
            assert d.addr.value == addr, f"addr {d.addr.value} != {addr}"
            assert d.wbe.value == wbe, f"wbe {d.wbe.value} != {wbe}"

    async def tick(self, iadr=0, icyc=0, dadr=0, ddat=0, dsel=0, dwe=0, dcyc=0):
        """One cycle boundary: check the ended cycle, drive the next."""
        d = self.dut
        await FallingEdge(d.clk)
        if self._last is not None:
            self._check()
        self._drive(iadr, icyc, dadr, ddat, dsel, dwe, dcyc)

    async def idle(self, n=1):
        for _ in range(n):
            await self.tick()

    async def fetch(self, adr):
        """SERV ibus fetch: cyc raised for exactly one cycle (SERV drops it
        when the ack is consumed). Returns rdt."""
        await self.tick(adr, 1)               # request cycle
        await self.tick(adr, 1)               # check sees the ack
        assert self.last_i_ack, f"no ibus ack for adr={adr:#x}"
        await self.tick()                     # drop cyc
        return self.last_rdt

    async def mem_op(self, adr, dat, sel, we):
        """SERV dbus op: cyc raised for exactly one cycle. Returns rdt."""
        await self.tick(0, 0, adr, dat, sel, we, 1)
        await self.tick(0, 0, adr, dat, sel, we, 1)   # held one extra cycle (real dbus_cyc shape)
        assert self.last_d_ack, f"no dbus ack for adr={adr:#x}"
        await self.tick()                     # drop cyc (state machine consumed ack)
        return self.last_rdt


@cocotb.test()
async def fetch_and_data_ops(dut):
    """Preload via dbus writes, fetch back via ibus, dbus word read."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    bfm = BusBFM(dut)
    await bfm.idle(2)
    words = {0: 0x01100093, 1: 0x02200113, 64: 0xA5A5A5A5}
    for w, v in words.items():
        await bfm.mem_op(w << 2, v, 0xF, 1)
    assert await bfm.fetch(0) == 0x01100093
    assert await bfm.fetch(4) == 0x02200113
    assert await bfm.fetch(256) == 0xA5A5A5A5
    assert await bfm.mem_op(256, 0, 0xF, 0) == 0xA5A5A5A5


@cocotb.test()
async def dbus_byte_lanes(dut):
    """Lane-aligned byte/half stores: only selected lanes change."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    bfm = BusBFM(dut)
    await bfm.idle(2)
    await bfm.mem_op(0x200, 0xAABBCCDD, 0xF, 1)   # word 128
    await bfm.mem_op(0x200, 0x00000044, 0b0001, 1)
    assert await bfm.mem_op(0x200, 0, 0xF, 0) == 0xAABBCC44
    await bfm.mem_op(0x201, 0x00003300, 0b0010, 1)  # byte 1 lane
    assert await bfm.mem_op(0x200, 0, 0xF, 0) == 0xAABB3344


@cocotb.test()
async def ack_single_pulse_held_cyc(dut):
    """Real dbus shape: cyc high for the request cycle plus the ack cycle
    (combinational dbus_cyc drops only after consumption). Even then the ack
    must pulse EXACTLY once (self-suppress)."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    bfm = BusBFM(dut)
    await bfm.idle(2)
    base_i, base_d = bfm.i_ack_pulses, bfm.d_ack_pulses
    await bfm.tick(0, 0, 0x80, 0x12345678, 0xF, 1, 1)   # request cycle
    await bfm.tick(0, 0, 0x80, 0x12345678, 0xF, 1, 1)   # held cycle (ack seen here)
    await bfm.tick()                                    # drop (SERV consumed ack)
    await bfm.tick()
    await bfm.idle(1)
    assert bfm.d_ack_pulses - base_d == 1, (
        f"expected exactly 1 dbus ack pulse, saw {bfm.d_ack_pulses - base_d}")
    assert await bfm.mem_op(0x80, 0, 0xF, 0) == 0x12345678


@cocotb.test()
async def ibus_back_to_back_no_bubble(dut):
    """SERV-style consecutive fetches with adr advanced right after each ack:
    one ack per fetch, correct rdt, zero bubbles through the bus."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    bfm = BusBFM(dut)
    await bfm.idle(2)
    prog = {0: 0x11111111, 1: 0x22222222, 2: 0x33333333}
    for w, v in prog.items():
        await bfm.mem_op(w << 2, v, 0xF, 1)
    seen = []
    base = bfm.i_ack_pulses
    adr = 0
    await bfm.tick(adr, 1)                # first fetch request
    for _ in range(8):
        await bfm.tick(adr, 1)            # keep requesting current adr
        if bfm.last_i_ack:
            seen.append((adr, bfm.last_rdt))
            nxt = (adr >> 2) + 1
            if nxt < 3:
                adr = nxt << 2
            else:
                break
    assert seen == [(0, 0x11111111), (4, 0x22222222), (8, 0x33333333)], seen
    assert bfm.i_ack_pulses - base == 3, "exactly one ack per fetch"
    await bfm.tick()                      # drop cyc


@cocotb.test()
async def overlap_ibus_priority(dut):
    """Both buses request simultaneously: ibus wins (ack + read), dbus write
    gated off and dbus stalls; after ibus drops, the dbus op completes."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    bfm = BusBFM(dut)
    await bfm.idle(2)
    await bfm.mem_op(0x300, 0x0BAD0BAD, 0xF, 1)   # word 0xC0 has known data
    # overlap request: cycle k driven at this tick's fall
    await bfm.tick(0x40, 1, 0x300, 0xDEADBEEF, 0xF, 1, 1)
    # cycle k checked now: ibus wins, dbus gated (routing asserts in _check)
    await bfm.tick(0x40, 1, 0x300, 0xDEADBEEF, 0xF, 1, 1)
    assert bfm.last_i_ack, "ibus must win immediately"
    assert not bfm.last_d_ack, "dbus must stall under overlap"
    # cycle k+1 checked now: ibus ack self-suppressed, dbus still gated
    await bfm.tick(0, 0, 0x300, 0xDEADBEEF, 0xF, 1, 1)   # drop ibus; dbus held
    assert not bfm.last_d_ack, "dbus must stay gated while ibus held"
    # cycle k+2 checked now: dbus grant goes through (write lands)
    await bfm.tick(0, 0, 0, 0, 0, 0, 0)                   # drop dbus
    assert bfm.last_d_ack, "dbus must complete after ibus drops"
    await bfm.tick()
    await bfm.idle(1)
    assert await bfm.mem_op(0x300, 0, 0xF, 0) == 0xDEADBEEF
    assert await bfm.fetch(0x300) == 0xDEADBEEF


@cocotb.test()
async def random_interleave(dut):
    """Random SERV-like traffic (fetches + word/byte loads/stores, lane
    aligned, non-overlapping per the SERV invariant) vs golden memory."""
    import random
    rng = random.Random(20261221)
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    bfm = BusBFM(dut)
    await bfm.idle(2)
    for _ in range(150):
        op = rng.random()
        adr = rng.randrange(0x400) & ~3       # word-aligned byte addr
        w = adr >> 2
        if w not in bfm.g.mem:
            dat = rng.getrandbits(32)         # first touch: full-word store
            await bfm.mem_op(adr, dat, 0xF, 1)
        elif op < 0.35:
            expected = bfm.g.mem[w]
            got = await bfm.fetch(adr)
            assert got == expected, f"fetch {adr:#x}: {got:#x} != {expected:#x}"
        elif op < 0.5:
            expected = bfm.g.mem[w]
            got = await bfm.mem_op(adr, 0, 0xF, 0)
            assert got == expected, f"load {adr:#x}: {got:#x} != {expected:#x}"
        else:
            sel = rng.randrange(1, 16)
            dat = rng.getrandbits(32)
            await bfm.mem_op(adr, dat, sel, 1)
