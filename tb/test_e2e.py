# SPDX-License-Identifier: Apache-2.0
# End-to-end: the only entry is the UART. A frame loads the SERV program
# (m1 @0x0000) and the schedule (m2 @0x1000); loader done releases SERV;
# the program writes COUNT and START through MMIO; the sequencer plays the
# schedule onto the pins. Verified: pins == entry i during [T_i, T_{i+1})
# with cycle 0 = the first cycle seq_running is high, hold after done.
#
# Program (RV32I, hand-assembled - every field verified by field):
#   0x00 lui  t0, 0x80000      0x800002B7   t0 = 0x8000_0000 (MMIO base)
#   0x04 addi t1, zero, N      0x00N00313   t1 = N (entry count)
#   0x08 sw   t1, 0(t0)        0x0062A023   SEQ_CTRL  = N
#   0x0C addi t1, zero, 1      0x00100313   t1 = 1
#   0x10 sw   t1, 4(t0)        0x0062A223   SEQ_START = 1
#   0x14 jal  zero, 0          0x0000006F   self-loop

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

# baud_div must be >> the uart_rx 2-FF synchronizer delay (2 clk); at 8 the
# mid-bit sample lands on the bit edge and upper data bits flip (observed:
# 0x30 -> 0x00). Production uses 434 (50MHz / 115200).
BAUD_DIV = 32
BIT_NS = BAUD_DIV * 10

SCHEDULE = [                       # (T, out[15:0], oe[7:0])
    (5,  0x00A5, 0x0F),
    (9,  0x1234, 0xF0),
    (15, 0xBEEF, 0x3C),
]


def words_to_bytes(words):
    out = []
    for w in words:
        out += [(w >> (8 * i)) & 0xFF for i in range(4)]
    return out


def program(n):
    # 8-NOP preamble: flushes SERV's serial datapath X after MINI reset
    # (first addi's result is otherwise not visible to a following store -
    #  same finding as tb/test_serv_smoke.py)
    return [0x00000013] * 8 + [
        (n << 20) | (6 << 7) | 0x13,      # addi t1, zero, N   (t1 = count)
        0x800002B7,                        # lui  t0, 0x80000   (spacing after
                                           #                    t1's first write)
        0x0062A023,                        # sw   t1, 0(t0)     SEQ_CTRL = N
        0x00100313, 0x0062A223,            # addi t1,1 ; sw t1,4(t0)  START
        0x0000006F]


def schedule_words():
    ws = []
    for t, o, oe in SCHEDULE:
        ws += [t, (oe << 16) | o]
    return ws


class SerialTX:
    def __init__(self, dut):
        self.dut = dut
        self.dut.rxd.value = 1

    async def byte(self, b):
        d = self.dut
        d.rxd.value = 0
        await Timer(BIT_NS, unit="ns")
        for i in range(8):
            d.rxd.value = (b >> i) & 1
            await Timer(BIT_NS, unit="ns")
        d.rxd.value = 1
        await Timer(BIT_NS, unit="ns")

    async def block(self, addr, data):
        for b in [0xC0, 0xDE]:
            await self.byte(b)
        for i in range(4):
            await self.byte((addr >> (8 * i)) & 0xFF)
        for i in range(2):
            await self.byte((len(data) >> (8 * i)) & 0xFF)
        for b in data:
            await self.byte(b)


@cocotb.test()
async def uart_to_pins(dut):
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    dut.rst_n.value = 0
    tx = SerialTX(dut)
    await Timer(BIT_NS * 3, unit="ns")
    dut.rst_n.value = 1
    await Timer(BIT_NS, unit="ns")

    # ---- load: program block, schedule block, end magic
    await tx.block(0x0000, words_to_bytes(program(len(SCHEDULE))))
    await tx.block(0x1000, words_to_bytes(schedule_words()))
    await tx.byte(0xD0)
    await tx.byte(0xF0)

    # ---- loader done -> SERV released
    for _ in range(200_000):
        await RisingEdge(dut.clk)
        if dut.loader_done.value:
            break
    assert dut.loader_done.value, "loader never completed"
    mem1 = dut.dut.u_m1.u_macro.i_SRAM_1P_behavioral_bm_bist.memory
    for i, w in enumerate(program(len(SCHEDULE))):
        got = mem1[i].value.to_unsigned()
        if got != w:
            dut._log.info(f"BAD MEM1[{i}] = {got:#010x} want {w:#010x}")
    dut._log.info("memcheck done")
    assert not dut.seq_running.value and not dut.seq_done.value

    # ---- SERV runs the program -> START -> sequencer plays
    expected = [(0, 0, 0)] + SCHEDULE

    started = False
    cyc = -1
    last_cycle = SCHEDULE[-1][0]
    for _ in range(200_000):
        await FallingEdge(dut.clk)          # mid-cycle sample
        if not started:
            if dut.seq_running.value:
                started = True
                cyc = 1          # this sample is cycle 0; next is cycle 1
                assert dut.out.value.to_unsigned() == 0
            await RisingEdge(dut.clk)
            continue
        # started: check this cycle's pins against the schedule
        want = [e for e in expected if e[0] <= cyc][-1]
        out = dut.out.value.to_unsigned()
        oe = dut.oe.value.to_unsigned()
        assert out == want[1] and oe == want[2], (
            f"cycle {cyc}: out={out:#06x} oe={oe:#04x}, expected "
            f"{want[1]:#06x}/{want[2]:#04x}")
        if cyc == last_cycle:
            # the last entry's drive cycle: done asserts, running clears
            assert dut.seq_done.value and not dut.seq_running.value, (
                "done must assert with the last entry's drive")
            break
        await RisingEdge(dut.clk)
        cyc += 1
    assert started, "sequencer never started (SERV MMIO writes failed)"

    # ---- hold
    for _ in range(20):
        await RisingEdge(dut.clk)
    assert dut.seq_done.value and not dut.seq_running.value
    await FallingEdge(dut.clk)
    assert dut.out.value.to_unsigned() == SCHEDULE[-1][1]
    assert dut.oe.value.to_unsigned() == SCHEDULE[-1][2]
