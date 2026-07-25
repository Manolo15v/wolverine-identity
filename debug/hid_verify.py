#!/usr/bin/env python3
"""Byte-level HID verification for the published gamepad (no GUI needed).

Standard-identity edition (plans/PLAN_STANDARD_IDENTITY.md §5 step 3): the dext
now publishes as a wired Xbox Series X pad (045e:0b12) with Apple's GIP
passthrough descriptor — HID report ID = GIP command byte, body = rest of the
GIP packet. Expected input reports:

    0x20  19 bytes: 20 <flags> <seq> 0f <15-byte GIP payload>
    0x07   6 bytes: 07 <flags> <seq> <len> <guide> <extra>

GIP 0x20 payload layout (raw, no HID translation — Y axes NOT negated):
    b0 buttons (sync/menu/view/A/B/X/Y), b1 (dpad/LB/RB/L3/R3),
    LT u16, RT u16, LX s16, LY s16, RX s16, RY s16, b14 Share

A real Series X carries 15 payload bytes, not 14 — payload byte 14 is Share.
The 18-byte/`0e` framing this tool used to expect was the v0.2.2 bug: it made
gamecontrollerd's Series X decoder discard every 0x20 report. See
docs/SESSION_2026-07-24.md §7.

Run:  uv run hid_verify.py [seconds]
"""
import struct
import sys
import time

import hid

VID, PID = 0x045E, 0x0B12  # spoofed Microsoft / Xbox Series X wired identity


def decode_input(data: bytes) -> str:
    flags, seq, plen = data[1], data[2], data[3]
    b0, b1 = data[4], data[5]
    lt, rt, lx, ly, rx, ry = struct.unpack("<HHhhhh", data[6:18])
    btns = []
    for bit, name in ((0x10, "A"), (0x20, "B"), (0x40, "X"), (0x80, "Y"),
                      (0x04, "Menu"), (0x08, "View")):
        if b0 & bit:
            btns.append(name)
    for bit, name in ((0x01, "Up"), (0x02, "Down"), (0x04, "Left"), (0x08, "Right"),
                      (0x10, "LB"), (0x20, "RB"), (0x40, "L3"), (0x80, "R3")):
        if b1 & bit:
            btns.append(name)
    # Payload byte 14 — the byte the 19-byte framing recovered.
    if data[18] & 0x01:
        btns.append("Share")
    return (f"in  seq={seq:3d} len={plen} lt={lt:4d} rt={rt:4d} "
            f"l=({lx:6d},{ly:6d}) r=({rx:6d},{ry:6d}) [{' '.join(btns)}]")


def main() -> None:
    duration = float(sys.argv[1]) if len(sys.argv) > 1 else 12.0
    d = hid.device()
    d.open(VID, PID)
    d.set_nonblocking(True)
    print(f"reading {VID:#06x}:{PID:#06x} for {duration:g}s (GIP passthrough reports)")
    end = time.time() + duration
    try:
        while time.time() < end:
            data = bytes(d.read(64))
            if len(data) >= 19 and data[0] == 0x20:
                print(decode_input(data))
            elif data and data[0] == 0x20:
                # Loud on purpose: an 0x20 shorter than 19 bytes is the v0.2.2
                # regression, which gamecontrollerd swallows without a word.
                print(f"!! SHORT 0x20 REPORT ({len(data)} bytes, expected 19) "
                      f"— Series X decoder will discard this: {data.hex(' ')}")
            elif len(data) >= 6 and data[0] == 0x07:
                print(f"guide seq={data[2]:3d} down={data[4] & 1} "
                      f"raw={data.hex(' ')}")
            elif data:
                print(f"other report: {data.hex(' ')}")
            else:
                time.sleep(0.004)
    finally:
        d.close()


if __name__ == "__main__":
    main()
