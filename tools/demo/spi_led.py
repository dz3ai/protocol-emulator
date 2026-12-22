# Schedule: shift a byte to an SPI device on uo_out: sclk = bit 0, mosi = bit 1,
# cs = bit 2 (active low), mode 0, 25 MHz half period would be 1 cycle so the
# fastest legal is 4 cycles (6.25 MHz). Build:
#   python3 tools/o4build.py tools/demo/spi_led.py
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from o4sched import spi_xfer  # noqa: E402


def build(s):
    spi_xfer(s, [0x0F], bits=8, sclk=0, mosi=1, cs=2, half_period=4)
