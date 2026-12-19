# Protocol Emulator — walking skeleton

UART passthrough design: the CMOS5L GDS flow first-proof for the Jane Street
Protocol Emulator ASIC competition entry (O4). The real protocol-emulator SoC
(SERV CPU + UART bootloader + SRAM + hardware pin sequencer) lands in this
repository after this skeleton proves the flow end-to-end.

## How it works

Pure combinational passthrough, no sequential logic:

- the 8 dedicated inputs (`ui_in`) drive the 8 dedicated outputs (`uo_out`)
- the 8 bidirectional pins mirror their input state (`uio_out = uio_in`,
  `uio_oe = 0` = all inputs)
- `clk` and `rst_n` are unused in this skeleton

Its only purpose is to prove the CMOS5L GDS flow end-to-end (lint → synth →
hardening → GDS) before the real SoC lands.

## How to test

Cocotb test (`test/test.py`, runs in the `test` workflow): after reset, drive
four patterns (0x00, 0xA5, 0x3C, 0xFF) on `ui_in` with the complement on
`uio_in`, wait one clock cycle each, and assert `uo_out == ui_in` and
`uio_out == uio_in` (passthrough, combinational — no latency).

Externally: drive any byte on the input pins and observe it on the output
pins within one clock cycle.
