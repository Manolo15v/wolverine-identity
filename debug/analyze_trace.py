#!/usr/bin/env python3
"""Decode a captured GIP trace and report what it actually contains.

`capture_trace.py --stat` counts packets per command. This answers the question
that decides whether a capture is usable: *did the intended controls appear, and
what bytes did they move?*

It reports, per trace:
  - every distinct button-bit combination seen (so isolated presses are visible
    as single-bit states, and diagonals as two-bit states)
  - observed min/max for each analog axis and trigger
  - whether the Wolverine's extended payload tail (payload bytes 14-31) ever
    went non-zero  <- the open paddle question since 2026-07-04
  - rx needs-ack packets paired with the ack we actually sent, for validating
    the dext's gipSendAck byte-for-byte

Deliberately reports *observations*, not pass/fail. Semantic truth ("bit 4 is
A") comes from a human who was watching their thumb; this tool only says which
bits moved. See ../traces/README.md on why goldens must stay mechanical.

Usage:
  uv run analyze_trace.py ../traces/face-buttons.gip
  uv run analyze_trace.py ../traces/*.gip
"""

import glob
import struct
import sys

from capture_trace import parse_trace, GIP_CMD_NAMES

CMD_INPUT = 0x20
CMD_GUIDE = 0x07
CMD_ACK = 0x01
FLAG_NEEDS_ACK = 0x10

# Bit names per HANDOFF section 5 / wolverine.py parse_gip_input. These are
# LABELS FOR HUMAN READING ONLY — the tool never asserts they are right.
BYTE4_BITS = [(0x04, "Menu"), (0x08, "View"), (0x10, "A"),
              (0x20, "B"), (0x40, "X"), (0x80, "Y")]
BYTE5_BITS = [(0x01, "Up"), (0x02, "Down"), (0x04, "Left"), (0x08, "Right"),
              (0x10, "LB"), (0x20, "RB"), (0x40, "L3"), (0x80, "R3")]


def bit_names(b4, b5):
    names = [n for m, n in BYTE4_BITS if b4 & m] + [n for m, n in BYTE5_BITS if b5 & m]
    return "+".join(names) if names else "(none)"


def analyze(path):
    entries = parse_trace(path)
    inputs = [d for direction, _t, d in entries if direction == "rx" and d[0] == CMD_INPUT]

    print(f"\n=== {path} ===")
    print(f"{len(entries)} transfers, {len(inputs)} input (0x20) reports")

    if not inputs:
        print("  NO INPUT REPORTS — this trace captured no control movement.")
        _report_acks(entries)
        return

    lens = sorted({len(d) for d in inputs})
    plens = sorted({d[3] for d in inputs})
    print(f"  packet lengths: {lens}   declared payload len: {[hex(p) for p in plens]}")

    # --- button states, in first-seen order so the press script is readable
    seen, order = set(), []
    for d in inputs:
        key = (d[4], d[5])
        if key not in seen:
            seen.add(key)
            order.append(key)
    print(f"\n  distinct button states ({len(order)}), in order of appearance:")
    for b4, b5 in order:
        print(f"    b4=0x{b4:02x} b5=0x{b5:02x}  {bit_names(b4, b5)}")

    # --- analog ranges
    print("\n  analog ranges (observed min .. max):")
    fields = ["LT", "RT", "LX", "LY", "RX", "RY"]
    vals = {f: [] for f in fields}
    for d in inputs:
        if len(d) >= 18:
            for name, v in zip(fields, struct.unpack_from("<HHhhhh", d, 6)):
                vals[name].append(v)
    for f in fields:
        if vals[f]:
            lo, hi = min(vals[f]), max(vals[f])
            rest = vals[f][0]
            flag = "" if (lo, hi) != (rest, rest) else "   <- never moved"
            print(f"    {f}: {lo:7d} .. {hi:7d}   (first={rest}){flag}")

    # --- the paddle question: does the extended tail ever carry data?
    # 4-byte header + 14 standard payload bytes = 18; anything past that is the
    # Wolverine's extended tail (payload bytes 14-31), all zero as of 2026-07-04.
    tails = {bytes(d[18:]) for d in inputs if len(d) > 18}
    nonzero = {t for t in tails if any(t)}
    print(f"\n  extended tail (payload bytes 14-31): {len(tails)} distinct, "
          f"{len(nonzero)} non-zero")
    if nonzero:
        print("    *** NON-ZERO TAIL — the paddles/extra controls live here ***")
        for t in sorted(nonzero)[:12]:
            idx = [i + 14 for i, v in enumerate(t) if v]
            print(f"    payload bytes {idx}: {t.hex(' ')}")
    else:
        print("    all zero — no data in the extended payload in this trace")

    _report_acks(entries)


def _report_acks(entries):
    """Pair each needs-ack rx packet with the next tx ack we emitted."""
    pairs = []
    pending = None
    for direction, t, d in entries:
        if direction == "rx" and len(d) >= 4 and (d[1] & FLAG_NEEDS_ACK):
            pending = (t, d)
        elif direction == "tx" and pending and d[0] == CMD_ACK:
            pairs.append((pending, (t, d)))
            pending = None
    if not pairs:
        print("\n  no needs-ack packets in this trace")
        return
    print(f"\n  needs-ack exchanges ({len(pairs)}):")
    for (t_rx, rx), (t_tx, tx) in pairs:
        name = GIP_CMD_NAMES.get(rx[0], "unknown")
        print(f"    rx {t_rx:7.3f} 0x{rx[0]:02x} {name:<8} {rx.hex(' ')}")
        print(f"    tx {t_tx:7.3f} ack          {tx.hex(' ')}")
        # dext gipSendAck (RazerWolverineDriver.cpp:115-122) builds exactly this
        expect = bytes([CMD_ACK, 0x20, rx[2], 0x09,
                        0x00, rx[0], 0x20, rx[3], 0, 0, 0, 0, 0])
        verdict = "MATCHES dext gipSendAck" if bytes(tx) == expect else \
                  f"DIFFERS from dext gipSendAck (expected {expect.hex(' ')})"
        print(f"       -> {verdict}")


def main():
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        return 1
    paths = [p for a in args for p in sorted(glob.glob(a))] or args
    for path in paths:
        analyze(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
