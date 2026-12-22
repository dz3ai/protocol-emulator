# SPDX-License-Identifier: Apache-2.0
# uart_rx isolation: stream the exact e2e frame bytes at several baud_div
# values and compare every received byte.
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, Timer

BYTES = ([0xC0, 0xDE, 0x00, 0x00, 0x00, 0x00, 56, 0x00]
         + [b for w in ([0x13] * 8 + [0x00300313, 0x800002B7, 0x0062A023,
                                      0x00100313, 0x0062A223, 0x0000006F])
             for b in ((w >> (8 * i)) & 0xFF for i in range(4))]
         + [0xC0, 0xDE, 0x00, 0x10, 0x00, 0x00, 24, 0x00, 0x05, 0, 0, 0, 0xA5, 0, 0x0F, 0,
            9, 0, 0, 0, 0x34, 0x12, 0xF0, 0, 15, 0, 0, 0, 0xEF, 0xBE, 0x3C, 0,
            0xD0, 0xF0])


@cocotb.test()
async def stream_at_bauds(dut):
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    for bd in (8, 16, 32, 64, 434):
        dut.rst_n.value = 0
        dut.rxd.value = 1
        dut.baud_div.value = bd
        for _ in range(3):
            await RisingEdge(dut.clk)
        dut.rst_n.value = 1
        bit = bd * 10
        await Timer(bit, unit="ns")

        async def sender():
            for b in BYTES:
                dut.rxd.value = 0
                await Timer(bit, unit="ns")
                for i in range(8):
                    dut.rxd.value = (b >> i) & 1
                    await Timer(bit, unit="ns")
                dut.rxd.value = 1
                await Timer(bit, unit="ns")
        got = []
        errs = [0]

        async def collector():
            while len(got) < len(BYTES):
                await RisingEdge(dut.clk)
                if dut.rx_done.value:
                    got.append(dut.rx_data.value.to_unsigned())
                if dut.rx_err.value:
                    errs[0] += 1
        c = cocotb.start_soon(collector())
        await sender()
        for _ in range(2000):
            await RisingEdge(dut.clk)
            if len(got) >= len(BYTES):
                break
        bad = [(i, BYTES[i], g) for i, g in enumerate(got) if i < len(BYTES) and g != BYTES[i]]
        dut._log.info(f"baud_div={bd:3d}: got {len(got)}/{len(BYTES)} bytes, "
                      f"{len(bad)} wrong, {errs[0]} framing errors"
                      + (f" first bad: idx {bad[0][0]} want {bad[0][1]:#04x} got {bad[0][2]:#04x}" if bad else ""))
        assert not bad and len(got) == len(BYTES) and errs[0] == 0, f"baud {bd}: {bad[:4]}"
