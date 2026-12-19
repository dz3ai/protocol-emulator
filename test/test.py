# SPDX-FileCopyrightText: © 2024 Tiny Tapeout
# SPDX-License-Identifier: Apache-2.0

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles


@cocotb.test()
async def test_project(dut):
    dut._log.info("Start")

    # Set the clock period to 10 us (100 KHz)
    clock = Clock(dut.clk, 10, unit="us")
    cocotb.start_soon(clock.start())

    # Reset
    dut._log.info("Reset")
    dut.ena.value = 1
    dut.ui_in.value = 0
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 10)
    dut.rst_n.value = 1

    dut._log.info("Walking skeleton: passthrough check")

    for pattern in (0x00, 0xA5, 0x3C, 0xFF):
        dut.ui_in.value = pattern
        dut.uio_in.value = pattern ^ 0xFF
        await ClockCycles(dut.clk, 1)
        assert dut.uo_out.value == pattern, f"uo_out {dut.uo_out.value} != {pattern}"
        assert dut.uio_out.value == (pattern ^ 0xFF), "uio_out passthrough failed"

    # Keep testing the module by changing the input values, waiting for
    # one or more clock cycles, and asserting the expected output values.
