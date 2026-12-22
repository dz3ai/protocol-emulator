#!/usr/bin/env python3
"""Schedule compiler for the O4 pin sequencer (SRAM m2).

The hardware plays a table of entries; entry i is two 32-bit words:

    word 2i     T_i          absolute cycle at which the pins take entry i
    word 2i+1   {flags[31:24], oe[23:16], out[15:0]}    out = {uio_out, uo_out}

Constraints of the RTL (src/sequencer.v, proven in tb/formal):

    T_0 >= 4            the prefetch pipeline needs 4 cycles before the first entry
    T_{i+1} >= T_i + 4  one entry needs 4 cycles to fetch
    1 <= COUNT <= 512   COUNT is written to SEQ_CTRL by the program; 512 = 1024 words / 2

``Schedule`` collects entries at absolute or relative times and refuses a
table that violates any of these (``SchedError``). ``words()`` is the payload
for the loader's m2 block. Protocol helpers (``uart_tx``, ``spi_xfer``) build
waveforms one pin at a time on top of ``hold``.

    s = Schedule()
    uart_tx(s, b"hi", baud_div=434, pin=0)
    words = s.words()
"""
from collections import namedtuple

MIN_START = 4          # cycles the prefetch needs before the first entry
MIN_GAP = 4            # cycles to fetch the next entry
MAX_ENTRIES = 512      # 1024 x 32 bit schedule SRAM / 2 words per entry


class SchedError(Exception):
    """A schedule the sequencer cannot play."""


Entry = namedtuple("Entry", "T out oe flags")


def _fit(value, bits, what):
    if not 0 <= value < (1 << bits):
        raise SchedError(f"{what} {value} does not fit in {bits} bits")
    return value


class Schedule:
    def __init__(self, min_start=MIN_START, min_gap=MIN_GAP, max_entries=MAX_ENTRIES):
        self.min_start, self.min_gap, self.max_entries = min_start, min_gap, max_entries
        self._raw = []                 # (T, out, oe, flags) as given
        self._cursor = min_start      # cycle at which the next ``hold`` starts

    # -- building ---------------------------------------------------------
    def at(self, T, out=0, oe=0, flags=0):
        """Pins take (out, oe) at absolute cycle T."""
        self._raw.append((int(T), int(out), int(oe), int(flags)))
        self._cursor = max(self._cursor, int(T) + self.min_gap)
        return self

    def hold(self, out, oe=0, cycles=MIN_GAP, flags=0):
        """At the end of the schedule the pins take (out, oe) and keep them for
        ``cycles`` cycles (the last entry is held forever by the hardware)."""
        if cycles < self.min_gap:
            raise SchedError(f"a step must last at least {self.min_gap} cycles, got {cycles}")
        self._raw.append((self._cursor, int(out), int(oe), int(flags)))
        self._cursor += cycles
        return self

    @property
    def end(self):
        """Cycle at which the next ``hold`` starts."""
        return self._cursor

    # -- checking and output ---------------------------------------------
    def entries(self):
        """Validated entries, sorted by T."""
        if not self._raw:
            raise SchedError("empty schedule")
        if len(self._raw) > self.max_entries:
            raise SchedError(f"{len(self._raw)} entries, the SRAM holds {self.max_entries}")
        out = []
        for i, (T, o, oe, fl) in enumerate(sorted(self._raw)):
            what = f"entry {i}"
            _fit(T, 32, f"{what} T")
            _fit(o, 16, f"{what} out")
            _fit(oe, 8, f"{what} oe")
            _fit(fl, 8, f"{what} flags")
            if T < self.min_start:
                raise SchedError(f"{what} starts at T={T}, the first entry cannot be before {self.min_start}")
            if i and T - out[-1].T < self.min_gap:
                raise SchedError(f"{what} at T={T} is only {T - out[-1].T} cycles after entry {i - 1} "
                                 f"(minimum {self.min_gap})")
            out.append(Entry(T, o, oe, fl))
        return out

    def count(self):
        return len(self.entries())

    def words(self):
        ws = []
        for e in self.entries():
            ws += [e.T, (e.flags << 24) | (e.oe << 16) | e.out]
        return ws

    def to_bytes(self):
        """Little-endian bytes, the loader's frame payload for block m2."""
        return b"".join(w.to_bytes(4, "little") for w in self.words())

    def table(self):
        """Human-readable listing."""
        rows = [" #    T   out   oe fl"]
        for i, e in enumerate(self.entries()):
            rows.append(f"{i:3d} {e.T:5d} {e.out:04x} {e.oe:02x} {e.flags:02x}")
        return "\n".join(rows)


# ---------------------------------------------------------------------------
# Pin helpers
# ---------------------------------------------------------------------------
def set_pin(value, pin, bit):
    """value with bit ``pin`` set to ``bit``."""
    if bit:
        return value | (1 << pin)
    return value & ~(1 << pin)


def uart_tx(s, data, baud_div=434, pin=0, out=0, oe=0xFF, idle_bits=1):
    """Append 8N1 frames for ``data``: bit ``pin`` is driven, ``out``/``oe`` are
    the base levels of the other pins. ``baud_div`` = clk cycles per bit
    (434 = 50 MHz / 115200). The pins reset to 0, i.e. the start-bit level, so
    ``idle_bits`` bit times of idle (high) are sent first: the receiver must see
    the falling edge of a real start bit."""
    if baud_div < s.min_gap:
        raise SchedError(f"baud_div {baud_div} is below the {s.min_gap}-cycle entry spacing")
    if idle_bits:
        uart_idle(s, idle_bits * baud_div, pin, out, oe)
    for b in data:
        bits = [0] + [(b >> i) & 1 for i in range(8)] + [1]      # start, d0..d7 LSB first, stop
        for bit in bits:
            s.hold(set_pin(out, pin, bit), oe, baud_div)
    return s


def uart_idle(s, cycles, pin=0, out=0, oe=0xFF):
    """Drive the idle (high) level for ``cycles`` cycles."""
    s.hold(set_pin(out, pin, 1), oe, cycles)
    return s


def spi_xfer(s, data, bits=8, sclk=0, mosi=1, cs=2, half_period=8, cpol=0, cpha=0, out=0, oe=0xFF):
    """Append SPI transfers (mode (cpol, cpha)) on sclk/mosi with an active-low
    cs pin. MSB first, one entry per half period."""
    if half_period < s.min_gap:
        raise SchedError(f"half_period {half_period} is below the {s.min_gap}-cycle entry spacing")
    def level(clk, data_bit, cs_low):
        v = set_pin(out, sclk, clk ^ cpol)
        v = set_pin(v, mosi, data_bit)
        return set_pin(v, cs, 0 if cs_low else 1)
    clock_high = 1
    s.hold(level(0, 0, True), oe, half_period)                      # cs low, first bit settled
    for byte in data:
        for i in reversed(range(bits)):
            bit = (byte >> i) & 1
            if cpha == 0:
                s.hold(level(0, bit, True), oe, half_period)        # change MOSI while low
                s.hold(level(1, bit, True), oe, half_period)        # sample on the rising edge
            else:
                s.hold(level(1, bit, True), oe, half_period)        # change on the rising edge
                s.hold(level(0, bit, True), oe, half_period)        # sample on the falling edge
    s.hold(level(0, 0, False), oe, half_period)                     # cs high
    return s
