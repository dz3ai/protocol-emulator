# tools/ — build chain for the protocol emulator

The design has one input, the UART. Its loader writes two SRAMs from that
stream: the SERV program (m1) and the pin schedule for the sequencer (m2).
These tools produce both and the byte stream that carries them.

| file | what |
|---|---|
| `o4asm.py` | RV32I assembler for the SERV program. Immediates go through named, range-checked field encoders, and every emitted word is decoded and re-assembled (bit-identical) before it is accepted. |
| `o4sched.py` | Schedule compiler for `src/sequencer.v`: absolute cycle times, `T0 >= 4`, `T[i+1] >= T[i] + 4`, at most 512 entries; helpers `uart_tx` / `spi_xfer` for common pin protocols. |
| `o4build.py` | Assembles the program, compiles the schedule and writes `OUT.frames.bin` (loader protocol v1.2: two frames + end magic). |
| `o4send.py` | Sends a built image over a serial port (needs pyserial). |
| `tests/` | `python3 tools/tests/test_o4tools.py` |

```sh
python3 tools/o4build.py tools/demo/uart_hello.py -o build/uart_hello
python3 tools/o4send.py build/uart_hello.frames.bin --port /dev/ttyACM0
```

A schedule file is Python with a `build(s)` function (or a `STEPS` list of
`(out, oe, cycles)`); see `demo/`. Without `-p`, `o4build.py` generates the
standard control program (write COUNT to `0x8000_0000`, 1 to `0x8000_0004`,
spin). With `-p prog.S` the file may use the predefined `SCHEDULE_COUNT`.

`out[15:0]` maps to `{uio_out, uo_out}`, `oe[7:0]` to `uio_oe`.
