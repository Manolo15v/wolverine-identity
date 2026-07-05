#!/usr/bin/env python3
"""Byte-level HID verification for the published gamepad (no GUI needed).

Opens the HID device the dext publishes and prints each decoded input report.
This proved the whole GIP -> HID pipeline end-to-end (see
docs/DEXT_SESSION_2026-07-05.md, "Byte-level HID verification").

Report layout (15 bytes packed, matches GIP.h):
    <hhhh  x, y, rx, ry        int16 sticks (Y axes negated in the report)
    HH     z, rz               uint16 triggers 0..1023
    B      hat                  4-bit dpad + pad (8 = null)
    H      buttons              15 button bits + pad

Run:  uv run hid_verify.py [seconds]
"""
import struct
import sys
import time

import hid

VID, PID = 0x1532, 0x0A43


def main() -> None:
    duration = float(sys.argv[1]) if len(sys.argv) > 1 else 12.0
    d = hid.device()
    d.open(VID, PID)
    d.set_nonblocking(True)
    print(f"reading {VID:#06x}:{PID:#06x} for {duration:g}s "
          f"(x, y, rx, ry, z, rz, hat, buttons)")
    end = time.time() + duration
    try:
        while time.time() < end:
            data = bytes(d.read(64))
            if len(data) >= 15:
                print(struct.unpack("<hhhhHHBH", data[:15]))
            else:
                time.sleep(0.004)
    finally:
        d.close()


if __name__ == "__main__":
    main()
