# SPDX-License-Identifier: Apache-2.0
# Real-SERV smoke test: serv_rf_top(W=4, COMPRESSED=0, WITH_CSR=0, MINI reset)
# executes a small program through serv_bus + sram_sp_wrapper against the
# real PDK behavioral SRAM model.
#
# Program (word index: instruction):
#   0: addi x1, x0, 17        -> x1 = 0x11
#   1: addi x2, x0, 34        -> x2 = 0x22
#   2: sw   x1, 256(x0)       -> mem word 64 = 0x11
#   3: lw   x3, 256(x0)
#   4: add  x4, x1, x2        -> x4 = 0x33
#   5: sw   x4, 260(x0)       -> mem word 65 = 0x33
#   6: lw   x5, 260(x0)
#   7: jal  x0, 0             -> self-loop at pc=0x1C (halt marker)
#
# Preload/readback goes through the TB-only preload mux while SERV is held in
# reset; completion is detected as the fetch address sticking at 0x1C.

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge

PROG = {
    0: 0x00000013,  # addi x0, x0, 0  (NOP x8: padding; the X-flush
                    #                  theory was wrong - see plan §10)
    1: 0x00000013,
    2: 0x00000013,
    3: 0x00000013,
    4: 0x00000013,
    5: 0x00000013,
    6: 0x00000013,
    7: 0x00000013,
    8: 0x01100093,  # addi x1, x0, 17
    9: 0x02200113,  # addi x2, x0, 34
    10: 0x10102023,  # sw   x1, 256(x0)
    11: 0x100001A3,  # lw   x3, 256(x0)
    12: 0x00208233,  # add  x4, x1, x2
    13: 0x10402223,  # sw   x4, 260(x0)
    14: 0x10402283,  # lw   x5, 260(x0)
    15: 0x0000006F,  # jal  x0, 0   (self-loop at 0x3C)
}

SELF_LOOP_ADR = 0x3C
HALT_LOOPS = 5
TIMEOUT_CYCLES = 30000


class PreloadBFM:
    """Sequential TB-side driver for the preload SRAM port."""

    def __init__(self, dut):
        self.dut = dut
        self.dut.preload.value = 1
        self.dut.pre_cs.value = 0
        self.dut.pre_we.value = 0
        self.dut.pre_re.value = 0
        self.dut.pre_addr.value = 0
        self.dut.pre_wdata.value = 0
        self.dut.pre_wbe.value = 0

    async def _step(self, cs=0, we=0, re=0, addr=0, wdata=0, wbe=0xF):
        d = self.dut
        await FallingEdge(d.clk)
        d.pre_cs.value = cs
        d.pre_we.value = we
        d.pre_re.value = re
        d.pre_addr.value = addr
        d.pre_wdata.value = wdata
        d.pre_wbe.value = wbe
        await FallingEdge(d.clk)          # posedge in between
        got = d.pre_rdata.value
        return got.to_unsigned() if got.is_resolvable else None

    async def write(self, addr, wdata):
        await self._step(cs=1, we=1, re=0, addr=addr, wdata=wdata)

    async def read(self, addr):
        return await self._step(cs=1, we=0, re=1, addr=addr)

    async def idle(self, n=1):
        for _ in range(n):
            await self._step()


@cocotb.test()
async def serv_executes_program(dut):
    """SERV runs the program; sw results land in memory; self-loop reached."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())

    # hold SERV in reset, preload program + expected readback
    dut.rst.value = 1
    tb = PreloadBFM(dut)
    await tb.idle(2)
    for w, insn in PROG.items():
        await tb.write(w, insn)
    for w, insn in PROG.items():
        got = await tb.read(w)
        assert got == insn, f"preload verify word {w}: {got:#x} != {insn:#x}"

    # release SERV
    dut.preload.value = 0
    for _ in range(10):
        await FallingEdge(dut.clk)
    dut.rst.value = 0

    # wait for the self-loop: count distinct fetch events at 0x1C (jal x0,0
    # takes ~20 serial cycles per execution; cyc is high only ~2 of them)
    run = 0
    prev_fetch = False
    txn_log = []
    for cyc in range(TIMEOUT_CYCLES):
        await FallingEdge(dut.clk)
        if dut.u_wrapper.cs.value:
            txn_log.append((cyc, int(dut.u_wrapper.we.value), int(dut.u_wrapper.re.value),
                            int(dut.u_wrapper.addr.value), dut.u_wrapper.wdata.value,
                            dut.u_wrapper.wbe.value))
        cyc_flag = bool(dut.o_ibus_cyc.value)
        adr = dut.o_ibus_adr.value.to_unsigned()
        fetching = cyc_flag and adr == SELF_LOOP_ADR
        if fetching and not prev_fetch:
            run += 1
            if run >= HALT_LOOPS:
                break
        prev_fetch = fetching
    else:
        assert False, f"self-loop not reached within {TIMEOUT_CYCLES} cycles"

    # read back store results through the preload port
    dut.rst.value = 1                      # freeze SERV (gates its bus)
    await FallingEdge(dut.clk)
    tb2 = PreloadBFM(dut)
    await tb2.idle(1)
    m = dut.u_wrapper.u_macro.i_SRAM_1P_behavioral_bm_bist.memory
    for t in txn_log:
        if t[1]:  # writes only
            dut._log.info(f"TXN cyc={t[0]} we={t[1]} addr={t[3]} dat={t[4]} wbe={t[5]}")
    got64 = await tb2.read(64)
    got65 = await tb2.read(65)
    assert got64 == 0x11, f"mem[0x100] = {got64}, expected 0x11"
    assert got65 == 0x33, f"mem[0x104] = {got65}, expected 0x33"
