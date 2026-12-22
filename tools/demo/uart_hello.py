# Schedule: bit-bang "Hello, TT!\r\n" on uo_out[0] as 115200 8N1 from the
# 50 MHz clock. Build:  python3 tools/o4build.py tools/demo/uart_hello.py
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from o4sched import uart_tx  # noqa: E402


def build(s):
    uart_tx(s, b"Hello, TT!\r\n", baud_div=434, pin=0)
