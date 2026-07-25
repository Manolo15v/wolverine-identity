#!/usr/bin/env python3
"""Capture a golden GIP trace from the real controller, for off-device replay.

Why this exists: the dext's reframing logic (GIP packet -> HID report) can only
be exercised today by building, signing, deploying and replugging — minutes per
question. A committed corpus of real GIP bytes turns those into one-second
host-side assertions. Capturing needs no signing and no SIP change, so it is
unblocked regardless of dext deployment state.

This taps *both* interrupt endpoints of wolverine.py's UsbBackend, so a trace
records the host->device writes (power-on burst, acks) as well as the
device->host packets. It reuses that backend verbatim — there is exactly one
GIP implementation in the Python tree, and the trace is what it really sent.

Usage:
  uv run capture_trace.py --list                 # show the planned corpus
  uv run capture_trace.py init                   # capture one named trace
  uv run capture_trace.py dpad --seconds 25      # override the duration
  uv run capture_trace.py --stat ../traces/*.gip # re-summarize saved traces

Traces land in ../traces/<name>.gip — see ../traces/README.md for the format.
"""

import argparse
import glob
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

TRACE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "traces")

RAZER_VID = 0x1532
PID_GIP = 0x0A43    # default mode — what the dext matches
PID_XINPUT = 0x0A45  # "PC mode" after the firmware button combo — wrong for us

# The corpus. Each entry is one capture session: what the human does, and why
# the resulting bytes are worth committing.
CORPUS = {
    "init": dict(
        seconds=8,
        script="Nothing — leave the controller alone.",
        why="Boot handshake: power-on burst (tx), announce 0x02, status 0x03 "
            "heartbeat cadence, and any needs-ack packet at startup.",
    ),
    "face-buttons": dict(
        seconds=25,
        script="Press and fully release, one at a time, pausing ~1s between: "
               "A, B, X, Y.",
        why="Byte 4 bit assignments (bit4 A, bit5 B, bit6 X, bit7 Y). Isolated "
            "presses make each bit unambiguous in the golden.",
    ),
    "dpad": dict(
        seconds=35,
        script="One at a time, release between: Up, Down, Left, Right. "
               "Then the four diagonals: Up+Right, Down+Right, Down+Left, Up+Left.",
        why="Byte 5 bits 0-3 including diagonals (two bits set at once) — the "
            "case a hat-switch translation would get wrong.",
    ),
    # Split from a single "shoulders-triggers" entry: bundling two unrelated
    # control groups let the LB/RB half be skipped silently, because a packet-count
    # summary cannot tell a missing button from a button that sends no packets.
    # One control group per trace means the corpus list itself tracks coverage.
    "triggers": dict(
        seconds=25,
        script="Squeeze LT slowly all the way in, release slowly. Same for RT. "
               "Do not press LB/RB — those are the 'shoulders' trace.",
        why="Full uint16 0..1023 analog ramp for both triggers — real "
            "intermediate values, not just the extremes.",
    ),
    "shoulders": dict(
        seconds=15,
        script="LB, release. RB, release. Twice each. Triggers stay untouched.",
        why="Byte 5 bits 4-5 (LB 0x10, RB 0x20) as isolated presses, so each bit "
            "is unambiguous — the same reason face buttons are captured alone.",
    ),
    "sticks": dict(
        seconds=40,
        script="Left stick: slow full circle, return to center, then click L3. "
               "Right stick: slow full circle, return to center, then click R3.",
        why="int16 LE axis extremes, center/rest values (deadzone truth), and "
            "byte 5 bits 6-7 for the stick clicks.",
    ),
    "menu-view-guide": dict(
        seconds=20,
        script="Menu, release. View, release. Then the Guide (Xbox) button, release.",
        why="Byte 4 bits 2-3, plus the separate 0x07 guide packet — the only "
            "needs-ack path in normal operation, so this trace also captures "
            "our ack bytes on the tx side.",
    ),
    "system-buttons": dict(
        seconds=25,
        script="Press the PROFILE button 3 times slowly. Then WAIT ~5 seconds "
               "doing nothing. Then press the SCREENSHOT button 3 times slowly.",
        why="Disambiguates payload byte 14. The menu-view-guide capture had five "
            "presses but only four packets, so one of profile/screenshot sends "
            "nothing over GIP — the 5s gap splits the trace so whichever cluster "
            "of events appears identifies itself by position. Repeating 3x each "
            "guards against a single missed press being read as silence.",
    ),
    "paddles": dict(
        seconds=40,
        script="Press each rear paddle / M-button one at a time, release between. "
               "Say out loud (or note after) which order you used.",
        why="OPEN QUESTION: payload bytes 14-31 were all zero in the 2026-07-04 "
            "capture and paddles are still unmapped. Post-firmware-update this "
            "trace is how that gets answered. May show nothing if paddles mirror "
            "standard buttons in the current onboard profile — that is a result too.",
    ),
    "idle": dict(
        seconds=15,
        script="Nothing at all. Do not touch the controller.",
        why="Proves GIP only emits input reports on state *change*, and pins the "
            "0x03 heartbeat interval. A replay harness needs to know silence is "
            "expected, not a hang.",
    ),
}

GIP_CMD_NAMES = {
    0x01: "ack", 0x02: "announce", 0x03: "status", 0x04: "identify",
    0x05: "power", 0x07: "guide", 0x0A: "led", 0x20: "input",
}


# ---------------------------------------------------------------- preflight


def steam_running():
    """Steam's built-in GIP driver claims this device and fights us for it."""
    try:
        pids = subprocess.run(["pgrep", "-f", "steam"], capture_output=True, text=True)
    except OSError:
        return []
    procs = []
    for pid in pids.stdout.split():
        # `ps -o comm=` is the executable path with no argv — Steam's full argv is
        # enormous, and its path contains spaces, so don't try to split argv.
        comm = subprocess.run(["ps", "-p", pid, "-o", "comm="],
                              capture_output=True, text=True).stdout.strip()
        if comm:
            procs.append(f"pid {pid}  {os.path.basename(comm)}")
    return procs


def scan_razer():
    """Raw scan for Razer devices, to explain failures precisely."""
    import usb.core
    import usb.backend.libusb1

    backend = usb.backend.libusb1.get_backend() or usb.backend.libusb1.get_backend(
        find_library=lambda x: "/opt/homebrew/lib/libusb-1.0.0.dylib"
    )
    found = []
    for dev in usb.core.find(find_all=True, backend=backend) or []:
        if dev.idVendor == RAZER_VID:
            found.append((dev.idProduct, dev.bcdDevice))
    return found


def preflight():
    """Assert the capture environment before burning a human-in-loop session."""
    problems = []

    procs = steam_running()
    if procs:
        problems.append(
            "Steam is running — steam_osx claims the raw USB device and aborts "
            "endpoint reads every ~2.5s (HANDOFF 2026-07-12). Quit Steam fully, "
            "then retry.\n    " + "\n    ".join(procs[:3])
        )

    try:
        razer = scan_razer()
    except Exception as exc:  # libusb missing, etc.
        problems.append(f"USB scan failed: {exc}")
        razer = []

    if not razer:
        problems.append(
            "No Razer device on the bus. Plug the controller in over USB-C."
        )
    else:
        pids = [pid for pid, _ in razer]
        if PID_GIP not in pids:
            if PID_XINPUT in pids:
                problems.append(
                    f"Controller is in XInput/PC mode (PID {PID_XINPUT:#06x}), not GIP "
                    f"mode (PID {PID_GIP:#06x}). The gamepad data is on an ff/5d/01 "
                    "XInput interface that macOS cannot read and our dext does not "
                    "match. Use the firmware button combo to switch back to default "
                    "mode (LED blink), then retry."
                )
            else:
                problems.append(
                    "Razer device present but not the expected GIP PID: "
                    + ", ".join(f"{p:#06x}" for p in pids)
                )

    if problems:
        print("preflight FAILED:\n", file=sys.stderr)
        for p in problems:
            print(f"  - {p}\n", file=sys.stderr)
        return False

    pid, bcd = razer[0]
    print(f"preflight ok — {RAZER_VID:#06x}:{pid:#06x} bcdDevice={bcd:#06x}, Steam not running")
    return True


# ---------------------------------------------------------------- endpoint tap


class TapEndpoint:
    """Wraps a pyusb endpoint, recording every transfer into a sink.

    Everything not overridden (wMaxPacketSize, bEndpointAddress, ...) falls
    through to the real endpoint, so UsbBackend cannot tell the difference.
    """

    def __init__(self, ep, sink):
        self._ep = ep
        self._sink = sink

    def __getattr__(self, name):
        return getattr(self._ep, name)

    def read(self, size, timeout=None):
        data = self._ep.read(size, timeout=timeout)
        if data:
            self._sink("rx", bytes(data))
        return data

    def write(self, data, timeout=None):
        self._sink("tx", bytes(data))
        return self._ep.write(data, timeout=timeout)


def make_tapped_backend(sink):
    """UsbBackend with both interrupt endpoints tapped.

    Overriding _find_endpoints is what lets us catch the power-on burst:
    __init__ assigns the endpoints and *then* calls _power_on(), so the tap is
    already in place for the very first write.
    """
    from wolverine import UsbBackend

    class TappedUsbBackend(UsbBackend):
        def _find_endpoints(self):
            ep_in, ep_out = super()._find_endpoints()
            return TapEndpoint(ep_in, sink), TapEndpoint(ep_out, sink)

    return TappedUsbBackend()


# ---------------------------------------------------------------- trace I/O


def write_header(fh, name, meta, dev):
    fh.write("# openwolverine-trace v1\n")
    fh.write(f"# name: {name}\n")
    fh.write(f"# captured: {time.strftime('%Y-%m-%dT%H:%M:%S%z')}\n")
    fh.write(f"# device: {dev['vid']:#06x}:{dev['pid']:#06x} bcdDevice={dev['bcd']:#06x}\n")
    fh.write(f"# interface: {dev['intf']} ep_in={dev['ep_in']:#04x} ep_out={dev['ep_out']:#04x}\n")
    fh.write(f"# host: macOS {dev['os']}\n")
    fh.write(f"# script: {meta['script']}\n")
    fh.write(f"# why: {meta['why']}\n")
    fh.write("#\n")
    fh.write("# rx = device->host (what the dext's ReadComplete receives)\n")
    fh.write("# tx = host->device (what the dext's gipQueueWrite emits)\n")
    fh.write("# format: <dir> <t_seconds> <hex bytes>\n")
    fh.write("#\n")


def summarize(entries):
    """Per-direction, per-command packet counts + distinct payload count."""
    stats = {}
    for direction, _t, data in entries:
        cmd = data[0]
        key = (direction, cmd)
        s = stats.setdefault(key, {"n": 0, "distinct": set()})
        s["n"] += 1
        s["distinct"].add(bytes(data))
    lines = []
    for (direction, cmd), s in sorted(stats.items()):
        name = GIP_CMD_NAMES.get(cmd, "unknown")
        lines.append(f"    {direction}  0x{cmd:02x} {name:<9} {s['n']:5d} packets, "
                     f"{len(s['distinct']):4d} distinct")
    return lines


def parse_trace(path):
    entries = []
    with open(path) as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            direction, t, hexbytes = parts[0], float(parts[1]), parts[2:]
            entries.append((direction, t, bytes(int(b, 16) for b in hexbytes)))
    return entries


# ---------------------------------------------------------------- capture


def capture(name, seconds, assume_yes=False):
    meta = CORPUS[name]
    duration = seconds if seconds is not None else meta["seconds"]

    if not preflight():
        return 1

    print()
    print(f"trace:  {name}   ({duration}s)")
    print(f"do:     {meta['script']}")
    print()
    if assume_yes:
        print("(--yes: starting immediately)")
    else:
        input("press Return when you're ready to start capturing... ")

    entries = []
    t0 = None

    def sink(direction, data):
        nonlocal t0
        now = time.monotonic()
        if t0 is None:
            t0 = now
        entries.append((direction, now - t0, data))

    from wolverine import PadState

    # Construction claims the interface and fires the power-on burst. Report
    # exactly which stage failed — a bare traceback here cost a round trip once.
    try:
        backend = make_tapped_backend(sink)
    except Exception as exc:
        print(f"\nbackend construction FAILED: {type(exc).__name__}: {exc}",
              file=sys.stderr)
        print(f"  transfers recorded before the failure: {len(entries)}", file=sys.stderr)
        if not entries:
            print("  -> failed before the power-on burst, i.e. during device lookup "
                  "or interface claim.", file=sys.stderr)
            print("  -> is wolverine.py still running? It holds the interface. "
                  "Check: pgrep -fl wolverine.py", file=sys.stderr)
        import traceback
        traceback.print_exc()
        return 1

    state = PadState()

    dev = {
        "vid": backend.dev.idVendor,
        "pid": backend.dev.idProduct,
        "bcd": backend.dev.bcdDevice,
        "intf": backend.intf.bInterfaceNumber,
        "ep_in": backend.ep_in.bEndpointAddress,
        "ep_out": backend.ep_out.bEndpointAddress,
        "os": os.uname().release,
    }

    print(f"\ncapturing for {duration}s — GO (Ctrl-C to stop early)\n")
    end = time.monotonic() + duration
    interrupted = False
    try:
        while time.monotonic() < end:
            backend.poll(state)
            remaining = end - time.monotonic()
            sys.stdout.write(f"\r  {remaining:5.1f}s left   {len(entries):5d} packets")
            sys.stdout.flush()
    except KeyboardInterrupt:
        interrupted = True
        print("\n  stopped early — writing what we captured")
    finally:
        try:
            backend.close(state)
        except Exception:
            pass

    print()
    if not entries:
        print("\nNO PACKETS CAPTURED — not writing a trace file.", file=sys.stderr)
        print("GIP only emits on state change; if this was an input trace, the "
              "controller may not have completed power-on. Retry.", file=sys.stderr)
        return 1

    os.makedirs(TRACE_DIR, exist_ok=True)
    path = os.path.join(TRACE_DIR, f"{name}.gip")
    with open(path, "w") as fh:
        write_header(fh, name, meta, dev)
        if interrupted:
            fh.write("# NOTE: capture stopped early via Ctrl-C\n#\n")
        for direction, t, data in entries:
            fh.write(f"{direction} {t:8.3f} {data.hex(' ')}\n")

    print(f"wrote {path}  ({len(entries)} packets, {entries[-1][1]:.1f}s)")
    for line in summarize(entries):
        print(line)

    unknown = sorted({d[0] for _dir, _t, d in entries} - set(GIP_CMD_NAMES))
    if unknown:
        print("  NEW GIP COMMANDS SEEN: " + ", ".join(f"0x{c:02x}" for c in unknown))
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("name", nargs="?", help="corpus trace to capture")
    ap.add_argument("--seconds", type=float, help="override capture duration")
    ap.add_argument("--list", action="store_true", help="show the planned corpus")
    ap.add_argument("--yes", "-y", action="store_true", help="skip the ready prompt")
    ap.add_argument("--stat", nargs="+", metavar="FILE", help="summarize saved traces")
    args = ap.parse_args()

    if args.list:
        print("trace corpus (uv run capture_trace.py <name>):\n")
        for name, meta in CORPUS.items():
            saved = os.path.join(TRACE_DIR, f"{name}.gip")
            mark = "captured" if os.path.exists(saved) else "  --    "
            print(f"  [{mark}] {name:<20} {meta['seconds']:>3}s   {meta['script']}")
        return 0

    if args.stat:
        paths = [p for pat in args.stat for p in sorted(glob.glob(pat))] or args.stat
        for path in paths:
            entries = parse_trace(path)
            span = entries[-1][1] if entries else 0.0
            print(f"{path}  ({len(entries)} packets, {span:.1f}s)")
            for line in summarize(entries):
                print(line)
        return 0

    if not args.name:
        ap.error("give a trace name, or --list / --stat")
    if args.name not in CORPUS:
        ap.error(f"unknown trace {args.name!r}. Known: {', '.join(CORPUS)}")

    return capture(args.name, args.seconds, args.yes)


if __name__ == "__main__":
    sys.exit(main())
