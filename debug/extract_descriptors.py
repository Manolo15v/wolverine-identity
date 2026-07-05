#!/usr/bin/env python3
"""Locate the HID report descriptors inside Apple's XboxGamepad.dext binary.

All of Apple's gamepad descriptors live in plain sight in the dext binary.
This finds every HID descriptor prologue (Usage Page: Generic Desktop /
Usage: Game Pad / Collection: Application = 05 01 09 05 A1 01) and prints
its file offset, so you can slice the descriptor bytes out for cloning.
See plans/PLAN_STANDARD_IDENTITY.md, "Appendix A -- extraction recipe".

Known offsets on macOS 26.5.1 (two arch slices):
    0x1c000 / 0x48000   Xbox 360 classic (212 B, + 77-byte vendor output 0x31)
    0x480d4 / 0x48142   One S / Series X GIP passthrough (input 0x20 = 17 B)
    0x4810b             Elite V2 variant (input 0x20 = 18 B)

Run:  python3 extract_descriptors.py [path-to-dext-binary]
"""
import re
import sys

DEFAULT_BIN = "/System/Library/DriverExtensions/XboxGamepad.dext/XboxGamepad"
# Usage Page (Generic Desktop), Usage (Game Pad), Collection (Application)
PROLOGUE = bytes.fromhex("05010905a101")


def main() -> None:
    path = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_BIN
    data = open(path, "rb").read()
    hits = [m.start() for m in re.finditer(re.escape(PROLOGUE), data)]
    if not hits:
        print(f"no gamepad descriptor prologue found in {path}")
        return
    for off in hits:
        print(hex(off))


if __name__ == "__main__":
    main()
