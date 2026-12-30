# Protocol Emulator — SERV + pin sequencer

A reprogrammable **protocol-simulator ASIC** (Jane Street O4 competition
entry, IHP CMOS5L, 8x4 tiles). There are no hardcoded UART/SPI/I2C blocks: a
64-bit-per-entry **pin schedule table** in SRAM is replayed cycle-accurately
onto the 24 Tiny Tapeout pins by a hardware sequencer, while a SERV RISC-V
CPU (loaded over UART together with the table) decides what to send next.
Load a new program and table over the single UART pin and the same silicon
becomes UART, SPI, I2C, or anything describable with cycle timestamps.

## How it works

```text
ui[0] (UART RX, 115200 8N1) -> uart_rx -> loader
                                             |  program  -> SRAM m1 (1024x32, @0x0000)
                                             |  schedule -> SRAM m2 (1024x32, @0x1000)
                                         end magic (0xD0F0) -> SERV reset released
SERV RV32E (W=4) --ibus/dbus--> serv_bus --> m1 (program/data) + MMIO @0x8000_0000
                                                   SEQ_CTRL  (0x8000_0000): entry count
                                                   SEQ_START (0x8000_0004): write 1 to start
                                            sequencer reads m2 -> out[15:0], oe[7:0] -> pins
```

- **Boot loader.** Frames `[0xC0DE][addr32][len16][data...]`, terminated by
  `[0xD0F0]`. Address bit 12 selects the macro (0 = program SRAM m1,
  1 = schedule SRAM m2). The start magic resynchronises on garbage, so a
  reset mid-transfer is harmless. The loader owns both SRAMs until the end
  magic; only then is SERV released.
- **CPU.** SERV RV32E (`serv_rf_top`, W=4, no compressed ISA, no CSR), running
  from m1 through `serv_bus`. The standard control program writes the entry
  count to `SEQ_CTRL`, then 1 to `SEQ_START`, and spins.
- **Pin sequencer.** Each schedule entry is two 32-bit words:
  `{T[31:0]}` and `{flags[8], oe[7:0], out[15:0]}` where
  `out = {uio_out, uo_out}`. Pins take entry *i*'s value at absolute clock
  cycle `T_i` and hold it until `T_{i+1}` (last entry held). Legal tables:
  `T_0 >= 4`, `T_{i+1} >= T_i + 4`, at most 512 entries. A prefetch
  pipeline overlaps the SRAM read of entry *i+1* with driving entry *i*
  (bubble-free back-to-back entries), and the `cycle >= T` comparator
  tolerates load jitter. The CPU may only write m2 while the sequencer is
  stopped.
- **Memory.** Two IHP `RM_IHPSG13_1P_1024x32_c2_bm_bist` single-port SRAM
  macros behind `sram_sp_wrapper` (byte-masked writes, 1-cycle read latency,
  write-through, macro-boundary buffers for slew/cap).
- **Clock.** 50 MHz from the board; `BAUD_DIV = 434` for 115200 8N1.

## Pinout

| Pin | Direction | Function |
|---|---|---|
| `ui[0]` | in | UART RX, 115200 8N1 (program + schedule load) |
| `ui[7:1]` | in | unused |
| `uo[7:0]` | out | sequencer `out[7:0]` |
| `uio_out[7:0]` | out | sequencer `out[15:8]` (direction from `uio_oe`) |
| `uio_oe[7:0]` | out | sequencer output enables for `uio[7:0]` |
| `uio_in[7:0]` | in | unused (v1; `ui` is input-only) |
| `ena`, `clk`, `rst_n` | in | Tiny Tapeout standard (`rst_n` restarts the loader) |

## How to test

1. **Build an image** (program + schedule + end magic) with the host
   toolchain in `tools/`:

   ```sh
   python3 tools/o4build.py tools/demo/uart_hello.py -o build/uart_hello
   ```

   Outputs `build/uart_hello.frames.bin` (also `.prog.lst`, `.sched.lst`).
2. **Send it** after reset to `ui[0]` at 115200 8N1 — e.g. the Tiny Tapeout
   testbench (`test/test.py`), or on a board with pyserial:

   ```sh
   python3 tools/o4send.py build/uart_hello.frames.bin --port /dev/ttyACM0
   ```

3. **Observe the pins.** The demo `uart_hello` bit-bangs `"Hello, TT!\r\n"`
   at 115200 8N1 on `uo[0]` (121 schedule entries / 1.06 ms). `spi_led`
   shifts a byte on `uo[2]=cs (active low), uo[1]=mosi, uo[0]=sclk`.
   Any program/table pair can be generated: schedules are Python
   (`o4sched.Schedule`, helpers `uart_tx`, `spi_xfer`) and programs are RV32I
   assembly (`o4asm.py`), with a default control program when none is given.

The repository's `test` CI workflow runs the same load-and-check flow
end-to-end in cocotb at the production baud rate; `gl_test` repeats it on
the gate-level netlist, and the sequencer's cycle-accuracy theorem is
formally proven in `tb/formal/`.

## Repository layout (host side, not part of the ASIC)

- `tools/` — `o4asm.py` (RV32I assembler), `o4sched.py` (schedule compiler),
  `o4build.py` (image builder), `o4send.py` (serial sender), `demo/`.
- `tb/` — cocotb unit/e2e tests (24 tests in 7 suites) + formal proof.
- `fpga/` — Tang Nano 9K / 20K board demo (`BOARD=tangnano9k|tangnano20k
  fpga/build.sh`), same RTL with an inferred-BRAM SRAM stand-in
  (`src/sram_sp_fpga.v`, selected by `-DFPGA`).
