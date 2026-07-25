"""Try to rumble the pad THROUGH the macOS HID stack, with the dext loaded.

This tests the one open question behind docs/SESSION_2026-07-24.md §6.3 option 1:

    Our report descriptor is a byte-exact clone of Apple's Series X one, which
    declares output reports 0x01 and 0x05 only. The dext now ACCEPTS GIP 0x09
    (RazerWolverineDriver.cpp setReport) — but will IOHIDFamily actually DELIVER a
    setReport for a report ID the descriptor never declared, or will it validate
    against the descriptor and reject upstream of us?

If this rumbles the pad: rumble works over the HID path with no descriptor change,
so byte-exactness and GameController adoption are preserved. That is the cheap win.

If it does not: IOHIDFamily filters undeclared report IDs, and the fallback is a
dext user client (§6.3 option 2).

Either way, confirm the outcome in the dext log rather than by feel alone:

    /usr/bin/log show --last 2m --info --debug --style compact \\
      --predicate 'eventMessage BEGINSWITH "openwolverine:"' | grep setReport

  * a `setReport ... id=0x09` line  -> IOHIDFamily delivered it; our code ran
  * no such line                    -> it was filtered before reaching the dext

Unlike rumble_test.py, this needs the dext LOADED (it is the thing under test) and
does not touch libusb at all.

Usage:
    cd debug
    uv run rumble_hid.py                 # one gentle pulse
    uv run rumble_hid.py --strong        # 0xff on all four motors
    uv run rumble_hid.py --stop          # cut a running rumble
    uv run rumble_hid.py --raw 09:00:01:09:00,0f,40,40,40,40,20,00,04
"""

import argparse
import sys

import hid

VID, PID = 0x045E, 0x0B12          # what our dext publishes (the Series X clone)
CMD_RUMBLE = 0x09

# Payload layout confirmed by hand — see driver/WolverineDriver/GIP.h and
# `rumble_test.py --fields`. p4 = LEFT grip, p5 = RIGHT grip, p2 = LT, p3 = RT.
def payload(mask=0x0F, lt=0, rt=0, left=0, right=0,
            duration=0x20, delay=0x00, repeat=0x04):
    return [0x00, mask, lt, rt, left, right, duration, delay, repeat]


def gip_frame(payload_bytes, flags=0x00, seq=0x01):
    """Full GIP packet: [cmd, flags, seq, len, ...payload].

    The dext's setReport forwards this VERBATIM to the OUT pipe — it does not add
    framing. gamecontrollerd's own power-on arrives the same way
    (`05 20 01 01 00`), so supplying the whole frame is the established convention.
    """
    return bytes([CMD_RUMBLE, flags, seq, len(payload_bytes)]) + bytes(payload_bytes)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--strong", action="store_true",
                    help="0xff on all four motors (verified safe on a clean machine)")
    ap.add_argument("--stop", action="store_true",
                    help="zero-amplitude packet — cuts a running rumble")
    ap.add_argument("--raw", metavar="CMD:FLAGS:SEQ:LEN:P,P,...",
                    help="send an arbitrary frame")
    args = ap.parse_args()

    if args.raw:
        head, payload_s = args.raw.rsplit(":", 1)
        cmd, flags, seq, ln = (int(x, 16) for x in head.split(":"))
        pl = [int(x, 16) for x in payload_s.replace(" ", "").split(",") if x]
        frame = bytes([cmd, flags, seq, ln]) + bytes(pl)
    elif args.stop:
        frame = gip_frame(payload(mask=0x0F, duration=0x00, repeat=0x00))
    elif args.strong:
        frame = gip_frame(payload(mask=0x0F, lt=0xFF, rt=0xFF, left=0xFF, right=0xFF))
    else:
        frame = gip_frame(payload(mask=0x03, left=0x50, right=0x50))

    print(f"opening {VID:#06x}:{PID:#06x} (the dext's HID node) ...")
    d = hid.device()
    try:
        d.open(VID, PID)
    except Exception as exc:
        print(f"\ncould not open the HID device: {exc}", file=sys.stderr)
        print("Is the dext loaded? Check:  hidutil list | grep 0xb12", file=sys.stderr)
        return 1

    print(f"  {d.get_manufacturer_string()!r} / {d.get_product_string()!r}")
    print(f"\nsending {len(frame)} bytes: {' '.join(f'{b:02x}' for b in frame)}")
    print("         cmd fl sq ln | payload")

    try:
        n = d.write(frame)
    except Exception as exc:
        print(f"\n❌ write RAISED: {exc}")
        print("\nThis is the informative failure: IOHIDFamily most likely rejected a")
        print("report ID the descriptor does not declare. Fall back to a dext user")
        print("client — docs/SESSION_2026-07-24.md §6.3 option 2.")
        d.close()
        return 1

    d.close()
    print(f"\n✅ write returned {n} (no error).")
    print("\nDid the pad rumble?")
    print("  YES -> §6.3 option 1 works. Rumble over the HID path, descriptor")
    print("         untouched, GameController adoption intact.")
    print("  NO  -> the write was accepted somewhere but the packet did not reach the")
    print("         wire. Check the dext log for a `setReport ... id=0x09` line:")
    print("           /usr/bin/log show --last 2m --info --debug --style compact \\")
    print("             --predicate 'eventMessage BEGINSWITH \"openwolverine:\"' \\")
    print("             | grep setReport")
    print("         present -> our code ran; suspect the payload.")
    print("         absent  -> IOHIDFamily swallowed it; use a user client instead.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
