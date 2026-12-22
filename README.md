![](../../workflows/gds/badge.svg) ![](../../workflows/docs/badge.svg) ![](../../workflows/test/badge.svg) ![](../../workflows/fpga/badge.svg)

# Protocol Emulator

A reprogrammable **protocol-simulator ASIC** — Jane Street O4 competition entry,
targeting **IHP CMOS5L** (130 nm) on the Tiny Tapeout **IHP27a** shuttle.

> **Protocol lives in program.** There are no hardcoded UART/SPI/I2C blocks.
> A generic, hardware-timed **pin sequencer** plays CPU-generated *schedule
> tables*, so the same silicon emulates a different protocol after
> manufacturing: load a new program and table over UART, and it becomes SPI,
> I2C, or anything else you can describe with timestamps.

Competition submission deadline: **2027-01-18** (~4 designs selected; fab paid
by Jane Street). TT IHP27a shuttle deadline: **2027-01-31**.

## Status: M0 walking skeleton ✅

What is in `src/` today is the **walking skeleton** — a pure-combinational
UART passthrough on an 8x4 tile area whose only job is to prove the CMOS5L GDS
flow end-to-end (lint → synth → harden → GDS → gate-level sim, all green on
2026-12-20) before any SoC complexity lands. The full design below is built
here milestone by milestone — see [Roadmap & milestones](#roadmap--milestones).

## Target design

```mermaid
graph TD
    subgraph SOC["ASIC core — IHP CMOS5L, 8x4 tiles"]
        CPU["SERV RV32E CPU"] --> MEM1[("SRAM 1: program + data")]
        CPU --> SEQ["Pin sequencer"]
        SEQ --> MEM2[("SRAM 2: schedule table")]
        CPU --> REGS["MMIO: SEQ_CTRL / GPIO"]
        SEQ --> MUX["24-pin I/O mux"]
        REGS --> MUX
    end
    UART["UART loader @115200"] -.->|boot frames| MEM1
    MUX --- PINS["ui[8] / uo[8] / uio[8] tri-state"]
```

A tiny **SERV RV32E** CPU computes protocol state machines and writes timing
schedule tables into SRAM; the **sequencer** hardware replays them at absolute
cycle timestamps, driving all 24 TT pins (8 in / 8 out / 8 tri-state bidir).
Clock comes from the board's RP2350 (~60 MHz).

### Features

- **Hardware-timed pin sequencer.** Schedule entries are 64-bit
  `{T[31:0], out[15:0], oe[7:0], flags[7:0]}` (two SRAM words) and update pins
  atomically at absolute cycle timestamps. A prefetch pipeline overlaps the
  SRAM read of entry N+1 with driving entry N — back-to-back entries run
  bubble-free — and the `cycle >= T` comparator tolerates load jitter. Pin
  transitions are clock-accurate, not bound by instruction fetch/decode.
- **Reprogrammable after fabrication.** A UART bootloader (115200,
  `[addr32][len16][data…]` frames) loads program + schedule table into SRAM;
  switching emulated protocols means switching firmware, not respinning metal.
- **Speed headroom.** Hardware timing targets USB low-speed (1.5 Mbps) and
  SPI (10 MHz+) classes — CPU bit-banging tops out around UART 115.2 kbps.
- **Zero-arbitration memory plan.** Macro 1 = program + data (SERV's ibus/dbus
  are time-multiplexed, single master); macro 2 = schedule table (CPU writes
  only while the sequencer is stopped — MMIO returns `busy` during RUNNING).
  Sequencer timing is never disturbed by CPU traffic, which keeps the formal
  properties clean.
- **Flagship timing theorem.** Formal property, k-induction friendly (FSM +
  counter, no multipliers/dividers): for any legal schedule table, the driven
  pins equal the entry value on `[T_entry, T_next)`.
- **AI-assisted verification.** UCAgent generates protocol scenarios →
  schedule-table write sequences (plus error injection), layered with formal
  proofs, cocotb tests, and gate-level simulation with SDF.
- **Measured fit in 32 tiles.** Two 1024x32 SRAM macros (~9 tiles) + SERV
  (~3.7) + UART (~0.25) + sequencer (~1) ≈ **14/32 tiles — 56% margin**, from
  real CMOS5L synthesis on 2026-12-20.
- **Full 24-pin control.** The sequencer drives every `uo`/`uio` output and the
  tri-state OE; `ui[8]` is input-only (CPU GPIO read).

## Roadmap & milestones

| Milestone | Window | Deliverable | Acceptance | Status |
|---|---|---|---|---|
| **M0** walking skeleton | W1 · 12-20 → 12-27 | This repo + UART passthrough, 8x4 | CMOS5L GDS green (CI + local harden) | ✅ 2026-12-20 |
| **M0b** flow proof | W1 | SRAM macro enumeration; SERV/UART synthesis on CMOS5L | Area conclusion within budget, written down | ✅ 2026-12-20 |
| **M1** loader + sequencer | W2 · 12-28 → 01-04 | Bus interconnect, SRAM wrapper, UART loader, sequencer RTL | cocotb loader end-to-end green; timing theorem formally proven | ⏳ planned |
| **M2** SoC integration | W3 · 01-05 → 01-12 | SoC top + UART/SPI/I2C demo programs + assembler + UCAgent scenarios | All 3 protocols replay on RTL | ⏳ planned |
| **M3** signoff & submission | W4 · 01-13 → 01-18 | Gate-level sim, final harden, write-up (AI-verification focus) | Submitted by 2027-01-18 | ⏳ planned |

## Repository layout

- `src/` — Verilog sources (today: `project.v`, the passthrough skeleton; the
  SoC tree — `emulator_soc.v`, `serv/`, `seq/`, `uart/`, `mem/`, `regs/` —
  lands from M1 on)
- `docs/info.md` — Tiny Tapeout datasheet page (pinout, how it works/tests)
- `info.yaml` — TT project metadata (8x4 tiles, top `tt_um_dz3ai_protocol_emulator`)
- `test/` — cocotb testbench (runs in the `test` workflow)
- `runs/` — LibreLane artifacts (gitignored)

## How it works (current skeleton)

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

Externally: drive any byte on the input pins and observe it on the output pins
within one clock cycle.

## What is Tiny Tapeout?

Tiny Tapeout is an educational project that aims to make it easier and cheaper
than ever to get your digital and analog designs manufactured on a real chip.
To learn more and get started, visit https://tinytapeout.com.

## Resources

- [FAQ](https://tinytapeout.com/faq/)
- [Digital design lessons](https://tinytapeout.com/digital_design/)
- [Learn how semiconductors work](https://tinytapeout.com/siliwiz/)
- [Join the community](https://tinytapeout.com/discord)
- [Build your design locally](https://www.tinytapeout.com/guides/local-hardening/)