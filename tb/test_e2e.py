# SPDX-License-Identifier: Apache-2.0
# End-to-end: the only entry is the UART. A frame loads the SERV program
# (m1 @0x0000) and the schedule (m2 @0x1000); loader done releases SERV;
# the program writes COUNT and START through MMIO; the sequencer plays the
# schedule onto the pins. Verified: pins == entry i during [T_i, T_{i+1})
# with cycle 0 = the first cycle seq_running is high, hold after done.
#
# Program (RV32I) and schedule come from the tools/ toolchain (o4asm, o4sched,
# o4build); the field encoders below are kept as an independent anchor and
# _selfcheck requires both to agree bit for bit. (A hand-shifted immediate
# once decoded as `sltu` here - hence the round-trip checks everywhere.)
#   0x00..0x1C  nop x8                  (padding)
#   0x20 addi t1, zero, N               t1 = N (entry count)
#   0x24 lui  t0, 0x80000               t0 = 0x8000_0000 (MMIO base)
#   0x28 sw   t1, 0(t0)                 SEQ_CTRL  = N
#   0x2C addi t1, zero, 1               t1 = 1
#   0x30 sw   t1, 4(t0)                 SEQ_START = 1
#   0x34 jal  zero, 0                   self-loop

import os
import sys

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import o4asm     # noqa: E402
import o4build   # noqa: E402
import o4sched   # noqa: E402

# Simulation baud. Production is 434 (50MHz / 115200). The uart_rx isolation
# test (test_uart_rx.py) passes from baud_div 8 upward; 32 keeps the load short.
# (An earlier note blaming baud 8 for flipped bits was wrong - see plan §10.)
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


# RV32I encoders: immediates only ever touch their documented field.
OP_IMM, OP_STORE, OP_LUI, OP_JAL = 0x13, 0x23, 0x37, 0x6F
T0, T1 = 5, 6


def addi(rd, rs1, imm):
    return ((imm & 0xFFF) << 20) | (rs1 << 15) | (rd << 7) | OP_IMM


def lui(rd, imm20):
    return ((imm20 & 0xFFFFF) << 12) | (rd << 7) | OP_LUI


def sw(rs2, rs1, imm):
    return ((((imm >> 5) & 0x7F) << 25) | (rs2 << 20) | (rs1 << 15)
            | (0b010 << 12) | ((imm & 0x1F) << 7) | OP_STORE)


def jal_self():
    return OP_JAL


def program(n):
    # NOP preamble is padding only (an X-flush theory was disproven, §10).
    return [addi(0, 0, 0)] * 8 + [
        addi(T1, 0, n),        # t1 = count
        lui(T0, 0x80000),      # MMIO base
        sw(T1, T0, 0),         # SEQ_CTRL  = N
        addi(T1, 0, 1),
        sw(T1, T0, 4),         # SEQ_START = 1
        jal_self(),
    ]


def _selfcheck(n):
    """Decode the generated words back - the assembler's own unit test."""
    w = program(n)
    assert w[8] == 0x00300313 if n == 3 else w[8] == (n << 20) | 0x313, hex(w[8])
    assert (w[8] >> 7) & 0x1F == T1 and (w[8] >> 15) & 0x1F == 0
    assert (w[8] >> 20) & 0xFFF == n and (w[8] & 0x7F) == OP_IMM
    assert w[9] == 0x800002B7
    for k, imm in ((10, 0), (12, 4)):
        assert (w[k] >> 20) & 0x1F == T1 and (w[k] >> 15) & 0x1F == T0
        assert ((w[k] >> 25) << 5) | ((w[k] >> 7) & 0x1F) == imm
        assert (w[k] & 0x7F) == OP_STORE
    assert w[13] == 0x0000006F
    # the toolchain must reproduce every hand-encoded word
    assert tool_program(n) == program(n), [f"{a:08x} != {b:08x}" for a, b in zip(tool_program(n), program(n)) if a != b]
    assert tool_schedule().words() == schedule_words()
    prog, sched = bytes(words_to_bytes(program(n))), bytes(words_to_bytes(schedule_words()))
    hand = b"\xC0\xDE\x00\x00\x00\x00" + len(prog).to_bytes(2, "little") + prog
    hand += b"\xC0\xDE\x00\x10\x00\x00" + len(sched).to_bytes(2, "little") + sched
    assert load_stream(n) == hand + b"\xD0\xF0"


def schedule_words():
    ws = []
    for t, o, oe in SCHEDULE:
        ws += [t, (oe << 16) | o]
    return ws


# --- the toolchain's output: what is actually loaded into the design ---------
def tool_program(n):
    src = ("nop\n" * 8 + f"li t1, {n}\nlui t0, 0x80000\nsw t1, 0(t0)\n"
           "li t1, 1\nsw t1, 4(t0)\nloop: j loop\n")
    return o4asm.assemble(src).words


def tool_schedule():
    s = o4sched.Schedule()
    for t, o, oe in SCHEDULE:
        s.at(t, o, oe)
    return s


def load_stream(n):
    """Everything the UART receives: both loader frames and the end magic."""
    frames = o4build.frame(0x0000, b"".join(w.to_bytes(4, "little") for w in tool_program(n)))
    frames += o4build.frame(0x1000, tool_schedule().to_bytes())
    return frames + o4build.END16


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
        for b in o4build.frame(addr, bytes(data)):
            await self.byte(b)


@cocotb.test()
async def uart_to_pins(dut):
    _selfcheck(len(SCHEDULE))
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    dut.rst_n.value = 0
    tx = SerialTX(dut)
    await Timer(BIT_NS * 3, unit="ns")
    dut.rst_n.value = 1
    await Timer(BIT_NS, unit="ns")

    # ---- load: program block, schedule block, end magic
    # one byte stream from the toolchain: program frame, schedule frame, end magic
    for b in load_stream(len(SCHEDULE)):
        await tx.byte(b)

    # ---- loader done -> SERV released
    for _ in range(200_000):
        await RisingEdge(dut.clk)
        if dut.loader_done.value:
            break
    assert dut.loader_done.value, "loader never completed"
    # Debug memcheck pokes the IHP macro model; the FPGA wrapper (-D FPGA)
    # has no such hierarchy - skip it there (loader completion + playback
    # below still exercise the same memory contents).
    try:
        mem1 = dut.dut.u_m1.u_macro.i_SRAM_1P_behavioral_bm_bist.memory
    except AttributeError:
        dut._log.info("memcheck skipped (no IHP macro model)")
    else:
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
