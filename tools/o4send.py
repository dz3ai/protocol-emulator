#!/usr/bin/env python3
"""Send a built image (tools/o4build.py) to the board over the UART.

    o4send.py build/uart_hello.frames.bin --port /dev/ttyACM0

The frames go out as they are; the design's loader resyncs on the start magic,
so a reset before or during the transfer is harmless. Needs pyserial.
"""
import argparse
import sys
import time


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("image")
    ap.add_argument("--port", required=True)
    ap.add_argument("--baud", type=int, default=115200)
    args = ap.parse_args()
    try:
        import serial
    except ImportError:
        sys.exit("pyserial is required: pip install pyserial")
    data = open(args.image, "rb").read()
    with serial.Serial(args.port, args.baud, timeout=5) as ser:
        t0 = time.time()
        ser.write(data)
        ser.flush()
        dt = time.time() - t0
    print(f"sent {len(data)} bytes in {dt:.1f} s "
          f"({len(data) * 10 / args.baud:.1f} s of wire time at {args.baud} baud)")


if __name__ == "__main__":
    main()
