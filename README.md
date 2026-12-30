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

## Status

Implementation complete and hardened: **CI all green** (`test`, `regression`,
`docs`, `gl_test`, `precheck`, `gds`, `fpga` on tangnano9k + tangnano20k).
Remaining: on-board demo validation once the Tang Nano board arrives, and the
final competition/TT submission paperwork.

Hardened result (`7d076b6` + `1d1a3a9`, DRV-clean):

| Metric | Value |
|---|---|
| Tiles | 8x4 (die 1724 × 711 µm) |
| Standard cells | 10,596 + 2 SRAM macros (2× 1024×32) |
| Timing @ 50 MHz | setup slack **+8.8 ns** (slow), hold **+0.107 ns** (fast) |
| DRV (slew/cap/fanout) | 0 / 0 / 0 |
| DRC / LVS / PDN | 0 / 0 / 0 (max IR drop 1.08 mV) |
| Gate-level sim (netlist + SDF) | pass |

## Architecture

```mermaid
graph TD
    subgraph SOC["ASIC core — IHP CMOS5L, 8x4 tiles"]
        CPU["SERV RV32E CPU (W=4)"] --> MEM1[("SRAM m1: program + data")]
        CPU --> SEQ["Pin sequencer"]
        CPU --> REGS["MMIO: SEQ_CTRL / SEQ_START"]
        SEQ --> MEM2[("SRAM m2: schedule table")]
    end
    UART["UART loader @115200"] -.->|boot frames| MEM1
    UART -.->|boot frames| MEM2
    SEQ --- PINS["uo[8] / uio_out[8] / uio_oe[8]"]
```

A tiny **SERV RV32E** CPU computes protocol state machines and writes timing
schedule tables into SRAM; the **sequencer** hardware replays them at absolute
cycle timestamps, driving `uo_out[7:0]` plus `uio_out[7:0]`/`uio_oe[7:0]`.
The only input is `ui[0]` (UART RX at 115200 8N1). Clock comes from the board
(50 MHz Tiny Tapeout default).

### Features

- **Hardware-timed pin sequencer.** Schedule entries are two 32-bit words
  `{T[31:0]}` and `{flags[8], oe[7:0], out[15:0]}` (`out = {uio_out, uo_out}`)
  and update pins atomically at absolute cycle timestamps. A prefetch pipeline
  overlaps the SRAM read of entry N+1 with driving entry N — back-to-back
  entries run bubble-free — and the `cycle >= T` comparator tolerates load
  jitter. Legal tables: `T₀ ≥ 4`, `T_{i+1} ≥ T_i + 4`, ≤ 512 entries.
  Pin transitions are clock-accurate, not bound by instruction fetch/decode.
- **Reprogrammable after fabrication.** A UART bootloader (115200) loads
  program + schedule table into SRAM with frames
  `[0xC0DE][addr32][len16][data…]` terminated by `[0xD0F0]` (address bit 12
  selects m1/m2). The start magic resynchronises on garbage; reset restarts
  the loader. Switching emulated protocols means switching firmware, not
  respinning metal.
- **Zero-arbitration memory plan.** Macro 1 = program + data (SERV's
  ibus/dbus are time-multiplexed, single master); macro 2 = schedule table
  (CPU writes only while the sequencer is stopped — MMIO reports `running`).
  Sequencer timing is never disturbed by CPU traffic.
- **Flagship timing theorem (formally proven).** For every legal schedule
  table and entry count, the driven pins equal entry *i* during every cycle in
  `[T_i, T_{i+1})` (last entry held). Proved in `tb/formal/sequencer.sby`
  (`smtbmc` + z3, symbolic table) against an independent spec model.
- **Measured fit in 32 tiles.** Two 1024x32 SRAM macros (~9 tiles) + SERV
  (~3.7) + UART (~0.25) + sequencer (~1) ≈ **14/32 tiles** — 56% margin, from
  real CMOS5L synthesis.
- **Full 24-pin control.** The sequencer drives every `uo`/`uio` output and
  the tri-state OE.

## Build chain (`tools/`)

| file | what |
|---|---|
| `o4asm.py` | RV32I-subset assembler (every immediate is range-checked; each emitted word is decoded and re-assembled bit-identically as a self-check) |
| `o4sched.py` | Schedule compiler: absolute cycle times (`T₀≥4`, `Δ≥4`, ≤512), helpers `uart_tx`, `spi_xfer` |
| `o4build.py` | Builds the loader byte stream (program frame + schedule frame + end magic); generates the standard control program if none is given |
| `o4send.py` | Sends the image over a serial port (pyserial) |
| `demo/` | `uart_hello.py` (115200 "Hello, TT!\r\n" on `uo_out[0]`, 121 entries / 1.06 ms), `spi_led.py` (SPI byte on `uo[2:0]`) |

```sh
python3 tools/o4build.py tools/demo/uart_hello.py -o build/uart_hello
python3 tools/o4send.py build/uart_hello.frames.bin --port /dev/ttyACM0
```

## Verification

| Layer | What | Where |
|---|---|---|
| Formal | sequencer timing theorem, symbolic schedule, z3 | `tb/formal/sequencer.sby` (+ cover props) |
| cocotb unit | uart_rx (baud 8–434), sram_sp_wrapper (vs real IHP model), loader, sequencer, serv_bus, SERV smoke, e2e | `tb/test_*.py`, `tb/Makefile.*` |
| e2e / system | UART load → SERV → MMIO → sequencer playback at production baud | `tb/test_e2e.py`, `test/test.py` (CI `test`) |
| Gate level | netlist + stdcell + SRAM models + SDF | CI `gl_test` |
| Hardening | LibreLane/OpenROAD on IHP CMOS5L: DRC, LVS, precheck, DRV 0 | CI `gds` / `precheck` |
| FPGA demo | Same RTL on Tang Nano 9K / 20K (inferred BSRAM stand-in, `-DFPGA`) | `fpga/`, CI `fpga` |

24 cocotb tests across 7 suites, plus toolchain unit tests (`tools/tests/`).

## Milestones

| Milestone | Deliverable | Status |
|---|---|---|
| **M0** walking skeleton | Repo + UART passthrough, 8x4, CMOS5L GDS green | ✅ 2026-12-20 |
| **M0b** flow proof | SRAM macro enumeration; SERV/UART synthesis area | ✅ 2026-12-20 |
| **M1** loader + sequencer | Bus interconnect, SRAM wrapper, UART loader, sequencer, formal proof, e2e | ✅ 2026-12-22 |
| **M2** SoC integration | protocol_emulator top, build chain, UART/SPI demos, 24/24 cocotb, regression CI | ✅ 2026-12-23 |
| **M3** signoff | SRAM macro hardening (PDN, DRC, LVS, DRV 0), gate-level sim, docs | ✅ hardening + GL sim; submission docs in progress |
| **Board demo** | Tang Nano 9K / 20K bitstream + on-board UART demo | bitstreams built ✅; on-board run pending board delivery |

## Repository layout

- `src/` — Verilog sources: `tt_um_dz3ai_protocol_emulator.v` (TT top),
  `protocol_emulator.v` (core), `uart_rx.v`, `loader.v`, `serv_bus.v`,
  `seq_mmio.v`, `sequencer.v`, `sram_sp_wrapper.v` (IHP macro adapter),
  `sram_sp_fpga.v` (FPGA stand-in), `serv/` (SERV core), `pdn_cfg.tcl`
- `test/` — Tiny Tapeout cocotb test (loads a built image over `ui_in[0]` at
  115200 and checks every pin against the schedule)
- `tb/` — unit/e2e cocotb tests and the formal proof
- `tools/` — build chain and demos
- `fpga/` — Tang Nano 9K/20K board top + constraints + `build.sh`
- `docs/info.md` — Tiny Tapeout datasheet page
- `info.yaml` — TT project metadata (8x4 tiles, top `tt_um_dz3ai_protocol_emulator`)
- `macros/` — vendored IHP SRAM/stdcell simulation models
- `runs/`, `tt_submission/` — LibreLane artifacts (gitignored / submission output)

## Board demo (Tang Nano 9K / 20K)

The same RTL runs on a Tang Nano FPGA with `src/sram_sp_fpga.v` (inferred
block RAM, identical cycle contract) selected by `-DFPGA`:

```sh
export PATH=$HOME/opt/oss-cad-suite/bin:$PATH   # yosys + nextpnr-himbaechel + gowin_pack
BOARD=tangnano9k fpga/build.sh                  # or BOARD=tangnano20k
openFPGALoader -b tangnano9k build/fpga-tangnano9k/tangnano9k.fs
python3 tools/o4build.py tools/demo/uart_hello.py -o build/uart_hello
python3 tools/o4send.py build/uart_hello.frames.bin --port /dev/ttyUSB0
```

Pins: 9K clk 52 / button 4 / UART RX 18, TX 17 / LED0 10; 20K clk 4 /
button 88 (active high) / UART RX 70, TX 69 / LED0 15. Both run at 27 MHz
with `BAUD_DIV = 234` (115384 baud, +0.16%). Fit: 9K 1128/8640 LUT4, 8/26
BSRAM, 54 MHz post-route; 20K 1112/20736 LUT4, 8/46 BSRAM, 112 MHz post-route.
Note: use oss-cad-suite 2026-12-11 (the 2026-12-26 `nextpnr-himbaechel`
crashes on any Gowin design).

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
