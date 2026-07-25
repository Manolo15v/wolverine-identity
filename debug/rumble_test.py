"""Empirically determine whether the Wolverine rumbles over GIP, and what the
rumble packet's bytes mean.

WHY THIS EXISTS
---------------
Rumble cannot be driven by macOS: Apple's three wired Xbox descriptors (One S,
Series X, Elite V2) declare output reports `0x01` and `0x05` only, and GIP rumble
is command `0x09`, which has no report ID. `gamecontrollerd` therefore never sends
one. See docs/SESSION_2026-07-24.md §6.

But Apple's `XboxHIDDevice::setReport` is a *blind relay* — it forwards whatever
bytes it is handed straight to the USB OUT pipe with no inspection. So the wire
itself is willing; only the macOS-side plumbing is missing. That makes "drive GIP
0x09 ourselves" viable — but only if the hardware actually rumbles, and only if we
know the packet layout.

This script answers both questions before any driver code is written.

⚠️ THE PACKET LAYOUT STARTED AS A HYPOTHESIS, NOT A FACT. It came from xone/xow and
published GIP notes, which disagree with each other on the motor-mask bits. The
point of this script is to replace that guess with something felt. **Run `--fields`
before copying any field name into the dext** — some bytes are now confirmed and
some are still guesses, and shipping a guess as a fact is exactly the mistake that
cost this project a session (a descriptor byte nobody verified).

USAGE
-----
    cd debug
    uv run rumble_test.py              # first sequence: does it rumble, which byte
    uv run rumble_test.py --followup   # stop semantics + which physical side
    uv run rumble_test.py --final      # settle p5, retest 0xff on a CLEAN machine
    uv run rumble_test.py --fields     # what each byte is KNOWN to do vs. guessed
    uv run rumble_test.py --list       # show the probes without running them
    uv run rumble_test.py --raw 09:00:00,0f,00,00,40,40,ff,00,00   # one packet
    uv run rumble_test.py --skip-preflight    # if you know what you're doing

RESULT, 2026-07-24: the first sequence CONFIRMED rumble on this pad (wired, GIP) —
so "you can't write output reports for wired controllers" is false at the USB level.
What is still missing is only the macOS-side path. See `--fields` and
docs/SESSION_2026-07-24.md §6.

The dext MUST be unloaded first — it holds interface 0 exclusively (that
exclusivity is what stopped Steam claiming the device, SESSION_2026-07-24 §8.1):

    systemextensionsctl uninstall - com.openwolverine.WolverineApp.WolverineDriver
"""

import argparse
import subprocess
import sys
import time

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))

from wolverine import UsbBackend  # noqa: E402

CMD_RUMBLE = 0x09
DEXT_BUNDLE = "com.openwolverine.WolverineApp.WolverineDriver"

# 9-byte payload layout. Indices are into the PAYLOAD, i.e. packet byte = 4 + index,
# since the GIP header is [cmd, flags, seq, len]. Run `--fields` for the full
# confirmed/unconfirmed breakdown (FIELD_STATUS below).
#
# Short names for runtime output. Kept as A/B rather than left/right: the side
# mapping was a guess when these were written and is now confirmed for p2/p3/p4 but
# NOT p5 (see FIELD_STATUS). Renaming them "left"/"right" is deliberately deferred
# until p5 is settled, so a guess cannot become a fact by way of a variable name.
FIELDS = [
    "p0 reserved",
    "p1 mask",
    "p2 trigA",
    "p3 trigB",
    "p4 gripA",
    "p5 gripB",
    "p6 duration",
    "p7 delay",
    "p8 repeat",
]

# Printed by --fields. Kept out of FIELDS so it cannot bloat the per-probe output.
FIELD_STATUS = """\
  p0 reserved   UNTESTED    always sent as 0x00
  p1 mask       CONFIRMED   motor enable mask; 0x03 drives both grips, 0x0f all four
  p2 trigA      CONFIRMED   LEFT trigger  (LT)
  p3 trigB      CONFIRMED   RIGHT trigger (RT)
  p4 gripA      CONFIRMED   LEFT grip
  p5 gripB      PARTIAL     the other grip; reported "both?" -- see SIDES note below
  p6 duration   CONFIRMED   scales the pulse
  p7 delay      UNTESTED
  p8 repeat     CONFIRMED   multiplies the pulse

  CONFIRMED 2026-07-24: rumble works over wired GIP; flags 0x00 and 0x20 are both
  accepted, so flags do not gate it.

  ✅ DURATION/REPEAT CONFIRMED (revision 2). duration=0x10 -> ~1s, duration=0xff ->
  ~3s, duration=0x20 + repeat=0x0f -> much longer. p6 scales the pulse, p8 multiplies
  it, both monotonic. (0xff ~= 3s is consistent with ~10ms units, but the 0x10 reading
  is too imprecise to pin the unit -- do not quote a millisecond figure.)

  ✅ STOP CONFIRMED, both ways. A zero-amplitude packet AND a mask=0x00 packet each
  cut a running rumble off abruptly, verified with the stop sent 0.25s into a pulse
  that otherwise runs much longer. A stuck-on motor is NOT a reachable failure mode.

  ✅ SIDES CONFIRMED: p4 = LEFT grip, p2 = LT, p3 = RT. p5 reported as "both?" --
  expected to be the right grip and probably is, but it is the one field still worth a
  direct A/B against p4. Keep calling it gripB until then.

  ⚠️ THE Errno 19 DISCONNECTS WERE NOT RUMBLE -- do not clamp amplitude for them.
  All three runs ended in [Errno 19]. It was blamed first on the pad shaking its cable
  loose, then on amplitude 0xff drawing current; run 3 killed that by dying at 0x20,
  the gentlest packet in the set. The real cause, from the USB log: FOUR wedged dext
  instances (four _driverkit processes, four IOUserServers under one IOUserServerName)
  fighting over the device and driving a continuous enumerate/terminate loop --
  "terminateDevice ... hardware port disabled" every ~1.9s. At 1-3 terminates/min
  during the test windows, one landing on a send is exactly the observed failure rate.
  Check before blaming rumble:
      ps -axo pid,user,comm | grep SystemExtensions.*WolverineDriver     # expect 1
      ioreg -c IOUserServer | grep -c 'IOUserServerName" = "com.openwolverine'
  0xff itself is still UNTESTED on a clean machine -- re-verify before relying on it."""


def _payload(mask=0x0F, lt=0, rt=0, left=0, right=0,
             duration=0xFF, delay=0x00, repeat=0x00):
    return [0x00, mask, lt, rt, left, right, duration, delay, repeat]


# Each probe: (label, question it answers, flags, payload)
#
# Ordered so the cheapest disproof comes first: if PROBE 1 does nothing, the
# hardware may not rumble over this transport at all and probes 2-3 test the two
# most likely reasons (wrong flags, duration semantics) before we conclude that.
PROBES = [
    ("all-motors-mid",
     "Does this pad rumble over GIP at all?",
     0x00, _payload(mask=0x0F, lt=0x40, rt=0x40, left=0x40, right=0x40)),

    ("all-motors-flag-internal",
     "Does the rumble command need FLAG_INTERNAL (0x20) like power/LED do?",
     0x20, _payload(mask=0x0F, lt=0x40, rt=0x40, left=0x40, right=0x40)),

    ("all-motors-duration-repeat",
     "Is duration=0xff wrong (e.g. hold-until-told-otherwise vs. ticks)?",
     0x00, _payload(mask=0x0F, lt=0x40, rt=0x40, left=0x40, right=0x40,
                    duration=0x20, delay=0x00, repeat=0x0f)),

    ("mask-03-only",
     "Do the low two mask bits alone drive the two main motors?",
     0x00, _payload(mask=0x03, left=0x60, right=0x60)),

    ("p4-only-strong",
     "Which motor does payload byte 4 drive? (expect: left/strong grip)",
     0x00, _payload(mask=0x0F, left=0x80)),

    ("p5-only-weak",
     "Which motor does payload byte 5 drive? (expect: right/weak grip)",
     0x00, _payload(mask=0x0F, right=0x80)),

    ("p2-only-lt",
     "Which motor does payload byte 2 drive? (expect: LEFT TRIGGER)",
     0x00, _payload(mask=0x0F, lt=0x80)),

    ("p3-only-rt",
     "Which motor does payload byte 3 drive? (expect: RIGHT TRIGGER)",
     0x00, _payload(mask=0x0F, rt=0x80)),

    ("full-strength",
     "Is the value range 0..255, and does 0xff feel stronger than 0x40?",
     0x00, _payload(mask=0x0F, lt=0xFF, rt=0xFF, left=0xFF, right=0xFF)),

    ("stop",
     "Does an all-zero packet stop a running rumble?",
     0x00, _payload(mask=0x0F, duration=0x00)),
]


# ---------------------------------------------------------------- follow-up probes
#
# ⚠️ REVISION 2 (2026-07-24, after revision 1 produced an INVALID result).
#
# Revision 1 tried to test "does a stop packet stop a running rumble?" by firing a
# long rumble, waiting 2.0s, then sending the stop. The human reported the rumble
# "was less than a second" — so it had ALREADY ENDED ON ITS OWN before the stop
# packet went out. Both "it stopped" answers were therefore consistent with the stop
# packet doing nothing whatsoever. The probe could not fail, which means it measured
# nothing. Classic flaw: the observation window was longer than the effect.
#
# Revision 1 also used amplitude 0xff, and the pad dropped off the bus (Errno 19)
# on 0xff in BOTH runs — run 1 on the send right after all-motors-0xff, run 2 on the
# first single-motor 0xff. Everything at 0x40-0x80 has always worked. So:
#
#   * NOTHING here exceeds 0x80. Do not raise it without a reason.
#   * Stop packets now go out after 0.25s, INSIDE the observed rumble length.
#   * Duration/repeat semantics are measured FIRST, because revision 1 proved we
#     have them wrong: duration=0xff + repeat=0xff should have been the longest
#     possible pulse and it lasted under a second.
#
# Working hypothesis to confirm or kill: rumble is a fire-and-forget PULSE, not a
# latch. If so, a driver wanting sustained rumble must re-send periodically (which
# is what xone does), and a "stuck-on motor" is not actually a reachable failure.
#
# >>> OUTCOME (revision 2 ran): BOTH halves of the above were WRONG, and so was the
# >>> premise for capping at 0x80. duration/repeat DO scale normally (0x10 -> ~1s,
# >>> 0xff -> ~3s, repeat=0x0f -> much longer), so rumble is not a fixed short pulse;
# >>> the "under a second" reading that motivated the pulse theory was the pad being
# >>> TERMINATED mid-rumble by four wedged dext instances. Stop is confirmed to work
# >>> (both zero-amplitude and mask=0x00 cut it off), so a stuck-on motor is
# >>> unreachable for that reason instead. And the Errno 19 disconnects had nothing
# >>> to do with amplitude. Full account: `--fields` and session doc §6.2.
# >>> The 0x80 cap below is now merely harmless, not necessary — keep it for probes
# >>> (it is plenty to feel) but do NOT propagate it into the dext as a safety limit.
#
# Each step is (flags, payload, seconds_to_wait_after). `send_times` repeats step 0.
FOLLOWUP = [
    dict(label="dur-10-norepeat",
         asks="BASELINE: how long is a short-duration pulse? (duration=0x10)",
         steps=[(0x00, _payload(mask=0x03, left=0x60, right=0x60,
                                duration=0x10, repeat=0x00), 2.5)],
         prompt="roughly how long? (blip / ~0.5s / ~1s / longer): "),

    dict(label="dur-ff-norepeat",
         asks="Does duration=0xff last LONGER than duration=0x10? (tests whether "
              "p6 is really a duration at all)",
         steps=[(0x00, _payload(mask=0x03, left=0x60, right=0x60,
                                duration=0xFF, repeat=0x00), 2.5)],
         prompt="longer than the previous probe, about the same, or shorter?: "),

    dict(label="repeat-0f",
         asks="Does repeat=0x0f extend it? (this was the 'yes and for longer' probe "
              "in run 1, so repeat is the likely lengthening knob)",
         steps=[(0x00, _payload(mask=0x03, left=0x60, right=0x60,
                                duration=0x20, repeat=0x0F), 4.0)],
         prompt="longer than both previous probes?: "),

    dict(label="stop-midpulse-zero-amp",
         asks="Does a zero-AMPLITUDE packet cut a rumble short? Stop goes out after "
              "0.25s — inside the pulse this time, unlike revision 1.",
         steps=[(0x00, _payload(mask=0x03, left=0x60, right=0x60,
                                duration=0x20, repeat=0x0F), 0.25),
                (0x00, _payload(mask=0x03, duration=0x00, repeat=0x00), 2.5)],
         prompt="did it CUT OFF abruptly, or run its full length as in repeat-0f?: "),

    dict(label="stop-midpulse-zero-mask",
         asks="Does mask=0x00 cut a rumble short? Same 0.25s timing.",
         steps=[(0x00, _payload(mask=0x03, left=0x60, right=0x60,
                                duration=0x20, repeat=0x0F), 0.25),
                (0x00, _payload(mask=0x00, duration=0x00, repeat=0x00), 2.5)],
         prompt="did it CUT OFF abruptly, or run its full length?: "),

    dict(label="side-id-gripA",
         asks="Is p4 (gripA) the LEFT or the RIGHT grip? (0x80, not 0xff)",
         steps=[(0x00, _payload(mask=0x0F, left=0x80, duration=0x20, repeat=0x0F), 2.5)],
         prompt="which hand — LEFT grip, RIGHT grip, or both?: "),

    dict(label="side-id-gripB",
         asks="Is p5 (gripB) the LEFT or the RIGHT grip?",
         steps=[(0x00, _payload(mask=0x0F, right=0x80, duration=0x20, repeat=0x0F), 2.5)],
         prompt="which hand — LEFT grip, RIGHT grip, or both?: "),

    dict(label="side-id-trigA",
         asks="Is p2 (trigA) the LEFT or the RIGHT trigger?",
         steps=[(0x00, _payload(mask=0x0F, lt=0x80, duration=0x20, repeat=0x0F), 2.5)],
         prompt="which trigger — LEFT (LT) or RIGHT (RT)?: "),

    dict(label="side-id-trigB",
         asks="Is p3 (trigB) the LEFT or the RIGHT trigger?",
         steps=[(0x00, _payload(mask=0x0F, rt=0x80, duration=0x20, repeat=0x0F), 2.5)],
         prompt="which trigger — LEFT (LT) or RIGHT (RT)?: "),

    dict(label="sustain-by-resend",
         asks="Can sustained rumble be built by RE-SENDING a gentle pulse? Sends a "
              "low-amplitude packet 12x at 0.4s intervals (~5s). Also the bus-"
              "stability test: if 0x20 amplitude holds for 5s without a dropout, "
              "the Errno 19 disconnects really were about 0xff, not about duration.",
         steps=[(0x00, _payload(mask=0x03, left=0x20, right=0x20,
                                duration=0x20, repeat=0x02), 0.4)],
         send_times=12,
         prompt="continuous for ~5s, pulsing, or did it drop out?: "),
]


# ---------------------------------------------------------------- final probes
#
# Run on a CLEAN machine (no wedged dext instances — see FIELD_STATUS). The three
# earlier runs were all polluted by an enumerate/terminate loop, so these re-test the
# only two things still open plus the one probe that never completed.
FINAL = [
    dict(label="ab-gripA-then-gripB",
         asks="A/B: p4 then p5, same amplitude, 1.5s apart. Direct contrast is the "
              "only reliable way to settle p5 — 'both?' in isolation may just be the "
              "shell transmitting vibration to the other hand.",
         steps=[(0x00, _payload(mask=0x0F, left=0x60, duration=0x20, repeat=0x04), 2.5),
                (0x00, _payload(mask=0x0F, right=0x60, duration=0x20, repeat=0x04), 2.5)],
         prompt="was the SECOND buzz the other hand, the same hand, or both?: "),

    dict(label="gripB-gentle",
         asks="p5 alone at LOW amplitude — a weaker buzz travels less through the "
              "shell, so it should localise better than 0x80 did.",
         steps=[(0x00, _payload(mask=0x0F, right=0x30, duration=0x30, repeat=0x04), 3.0)],
         prompt="LEFT grip, RIGHT grip, or genuinely both?: "),

    dict(label="sustain-by-resend-clean",
         asks="Never completed — it was the probe that hit Errno 19. Sends a gentle "
              "packet 12x at 0.4s (~5s). Tests whether sustained rumble can be built "
              "from repeated pulses, and confirms the bus is now stable.",
         steps=[(0x00, _payload(mask=0x03, left=0x20, right=0x20,
                                duration=0x20, repeat=0x02), 0.4)],
         send_times=12,
         prompt="continuous for ~5s, pulsing, or any dropout?: "),

    dict(label="full-amplitude-clean",
         asks="0xff on all four motors, on a clean machine. The old '0xff drops the "
              "pad off the bus' theory is dead (the loop did that), but 0xff has "
              "never been tried WITHOUT the loop. If this survives, the dext needs no "
              "amplitude clamp at all.",
         steps=[(0x00, _payload(mask=0x0F, lt=0xFF, rt=0xFF, left=0xFF, right=0xFF,
                                duration=0x20, repeat=0x04), 3.0),
                (0x00, _payload(mask=0x0F, duration=0x00), 1.0)],
         prompt="strong buzz then clean stop, or did anything drop out?: "),
]


def _normalize(probes):
    """Accept both the tuple form (PROBES) and the dict form (FOLLOWUP)."""
    out = []
    for p in probes:
        if isinstance(p, dict):
            out.append(p)
        else:
            label, asks, flags, payload = p
            out.append(dict(label=label, asks=asks,
                            steps=[(flags, payload, 0.6)],
                            prompt="what did you feel? (Enter = nothing)"))
    return out


def dext_active():
    """Return a human description if our dext is loaded, else None.

    Its exclusive Open of interface 0 will block libusb from claiming the pad.
    """
    try:
        out = subprocess.run(["systemextensionsctl", "list"],
                             capture_output=True, text=True, timeout=15).stdout
    except Exception:
        return None
    for line in out.splitlines():
        if DEXT_BUNDLE in line and "activated" in line:
            return line.strip()
    return None


def preflight(skip=False):
    problems = []
    if skip:
        print("preflight SKIPPED (--skip-preflight)\n")
        return

    active = dext_active()
    if active:
        problems.append(
            "Our dext is loaded and holds interface 0 exclusively, so libusb "
            "cannot claim the pad. That exclusivity is what stopped Steam "
            "claiming the device (SESSION_2026-07-24 §8.1) and it applies to us "
            "too. Unload it first:\n"
            f"        systemextensionsctl uninstall - {DEXT_BUNDLE}\n"
            f"    (currently: {active})"
        )

    # Reuse capture_trace's checks so the two scripts cannot drift apart.
    try:
        from capture_trace import steam_running, scan_razer, PID_GIP, PID_XINPUT
    except Exception as exc:
        print(f"note: could not import capture_trace preflight helpers ({exc}); "
              "checking USB only\n", file=sys.stderr)
    else:
        procs = steam_running()
        if procs:
            problems.append(
                "Steam is running — steam_osx races us for the raw device. "
                "Quit Steam fully.\n    " + "\n    ".join(procs[:3])
            )
        try:
            razer = scan_razer()
        except Exception as exc:
            problems.append(f"USB scan failed: {exc}")
        else:
            pids = [pid for pid, _ in razer]
            if not razer:
                problems.append("No Razer device on the bus. Plug the controller "
                                "in over USB-C, then PRESS A BUTTON — this pad "
                                "does not enumerate until woken.")
            elif PID_GIP not in pids:
                if PID_XINPUT in pids:
                    problems.append(
                        f"Controller is in XInput/PC mode ({PID_XINPUT:#06x}). "
                        "Rumble over GIP is untestable there. Use the firmware "
                        "button combo to return to default GIP mode."
                    )
                else:
                    problems.append("Razer device present but not the GIP PID: "
                                    + ", ".join(f"{p:#06x}" for p in pids))

    if problems:
        print("preflight FAILED:\n", file=sys.stderr)
        for p in problems:
            print(f"  - {p}\n", file=sys.stderr)
        sys.exit(1)
    print("preflight ok — dext unloaded, Steam quit, pad in GIP mode\n")


def show(label, flags, payload):
    """Print the packet with the header/payload split made explicit.

    seq is shown as `..` because UsbBackend assigns it at send time.
    """
    header = f"{CMD_RUMBLE:02x} {flags:02x} .. {len(payload):02x}"
    body = " ".join(f"{b:02x}" for b in payload)
    print(f"    packet:  {header} | {body}")
    print(f"             cmd fl sq ln | payload[0..{len(payload) - 1}]")
    nz = [f"{FIELDS[i]}={payload[i]:#04x}" for i in range(len(payload)) if payload[i]]
    print(f"    nonzero: {', '.join(nz) if nz else '(all zero)'}")


def drain(backend, seconds=0.25):
    """Read and discard input reports so the IN endpoint does not stall."""
    usb = backend.usb
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            backend.ep_in.read(backend.ep_in.wMaxPacketSize, timeout=50)
        except usb.core.USBTimeoutError:
            return
        except usb.core.USBError:
            return


def run_probes(backend, probes, only=None):
    probes = _normalize(probes)
    results = []
    print("=" * 74)
    print("Each probe prints the exact bytes, waits for you, fires, then asks what")
    print("you felt. Nothing is timed against your reaction — you control the pace.")
    print("Answer in your own words, or just press Enter for 'nothing at all'.")
    print("=" * 74)

    for i, p in enumerate(probes, 1):
        if only and p["label"] not in only:
            continue
        print(f"\n--- PROBE {i}/{len(probes)}: {p['label']} ---")
        print(f"  asks: {p['asks']}")
        for n, (flags, payload, wait) in enumerate(p["steps"], 1):
            if len(p["steps"]) > 1:
                print(f"  step {n} (then wait {wait}s):")
            show(p["label"], flags, payload)
        if p.get("send_times"):
            print(f"    (that packet sent {p['send_times']}x at "
                  f"{p['steps'][0][2]}s intervals)")
        try:
            answer = input("\n  [Enter] to fire, 's' to skip, 'q' to stop: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print("\n  aborted")
            break
        if answer == "q":
            print("  stopping early — results so far are kept.")
            break
        if answer == "s":
            results.append((p["label"], "SKIPPED"))
            continue

        # send_times repeats step 0 — used to build sustained rumble from pulses
        # without printing the same packet a dozen times.
        steps = p["steps"]
        if p.get("send_times"):
            steps = [p["steps"][0]] * p["send_times"]

        failed = None
        for n, (flags, payload, wait) in enumerate(steps, 1):
            try:
                backend._send(CMD_RUMBLE, flags, payload)
            except Exception as exc:
                failed = f"SEND ERROR on step {n}: {exc}"
                print(f"  !! step {n} send FAILED: {exc}")
                if "No such device" in str(exc):
                    print("     The pad dropped off the bus. Replug it (and press a\n"
                          "     button — it does not enumerate until woken), then\n"
                          "     re-run with --followup to continue.")
                break
            if p.get("send_times"):
                print(f"  send {n}/{len(steps)}", end="\r", flush=True)
            elif len(steps) > 1:
                print(f"  step {n} sent.")
            drain(backend, wait)
        if failed:
            results.append((p["label"], failed))
            break

        try:
            felt = input(f"  {p['prompt']} ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n  aborted")
            break
        results.append((p["label"], felt or "NOTHING"))

    return results


def summary(results, followup=False):
    if not results:
        print("\nno probes run.")
        return
    print("\n" + "=" * 74)
    print("RESULTS")
    print("=" * 74)
    width = max(len(l) for l, _ in results)
    for label, felt in results:
        print(f"  {label:<{width}}  {felt}")

    felt_any = [l for l, f in results
                if f not in ("NOTHING", "SKIPPED") and not f.startswith("SEND ERROR")]
    ran = [l for l, f in results if f != "SKIPPED"]
    print()
    if not ran:
        print("  ==> every probe was skipped — nothing was learned.")
        return
    if followup:
        print("  ==> Follow-up done. The two answers that matter for the driver:")
        print("      1. WHICH packet stops a running rumble (stop-via-*). Without a")
        print("         reliable stop, the dext must not expose rumble at all — a")
        print("         stuck-on motor is worse than no rumble.")
        print("      2. WHICH physical side each byte drives (side-id-*), so left")
        print("         and right are not swapped in every game.")
        print("      Paste these into docs/SESSION_2026-07-24.md §6 alongside the")
        print("      first run's results before writing any dext code.")
        return
    if not felt_any:
        print("  ==> NOTHING was felt on any probe that ran.")
        print("      Before concluding the pad cannot rumble over GIP, note what")
        print("      this does NOT rule out: a wrong payload length, a required")
        print("      preceding capability/announce handshake, or rumble being gated")
        print("      on the pad's onboard profile. Check `xone`'s gip_send_rumble")
        print("      against the bytes above, and confirm the pad rumbles on")
        print("      Windows/Synapse so 'the motors work at all' is not in doubt.")
    else:
        print(f"  ==> Rumble CONFIRMED on: {', '.join(felt_any)}")
        print("      Next: fold the confirmed layout into the dext. The minimal")
        print("      change is adding 0x09 to the setReport whitelist in")
        print("      RazerWolverineDriver.cpp:444 — no descriptor change, so")
        print("      byte-exactness and input adoption stay intact.")
    print("\n  Record the outcome in docs/ — a negative result is worth as much")
    print("  here as a positive one, and this is a hard test to re-run.")


def parse_raw(spec):
    """Parse 'cmd:flags:b,b,b' e.g. '09:00:00,0f,00,00,40,40,ff,00,00'."""
    cmd_s, flags_s, payload_s = spec.split(":", 2)
    payload = [int(x, 16) for x in payload_s.replace(" ", "").split(",") if x]
    return int(cmd_s, 16), int(flags_s, 16), payload


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", action="store_true", help="show probes, send nothing")
    ap.add_argument("--final", action="store_true",
                    help="run the FINAL set: settle p5, retest 0xff and "
                         "sustained re-send on a clean machine")
    ap.add_argument("--followup", action="store_true",
                    help="run the FOLLOWUP set (stop semantics + which physical "
                         "side each motor byte drives) instead of the first sequence")
    ap.add_argument("--only", action="append", metavar="LABEL",
                    help="run only these probe labels (repeatable)")
    ap.add_argument("--raw", metavar="CMD:FLAGS:P,P,...",
                    help="send one arbitrary packet and exit")
    ap.add_argument("--fields", action="store_true",
                    help="print what each payload byte is known to do, and exit")
    ap.add_argument("--skip-preflight", action="store_true")
    args = ap.parse_args()

    if args.fields:
        print("GIP 0x09 rumble payload — status of each byte:\n")
        print(FIELD_STATUS)
        return 0

    probes = FINAL if args.final else (FOLLOWUP if args.followup else PROBES)

    if args.list:
        for i, p in enumerate(_normalize(probes), 1):
            print(f"\n{i}. {p['label']}\n   {p['asks']}")
            for flags, payload, _ in p["steps"]:
                show(p["label"], flags, payload)
        return 0

    preflight(args.skip_preflight)

    print("opening the pad over libusb (this also sends the GIP power-on burst)...")
    try:
        backend = UsbBackend()
    except Exception as exc:
        print(f"\nfailed to open the controller: {exc}", file=sys.stderr)
        print("\nIf this is a claim/permission error, try:\n"
              "    sudo .venv/bin/python rumble_test.py", file=sys.stderr)
        return 1
    print("  ok — interface claimed, powered on\n")
    drain(backend, 0.5)

    if args.raw:
        cmd, flags, payload = parse_raw(args.raw)
        print(f"sending raw packet:")
        show("raw", flags, payload)
        backend._send(cmd, flags, payload)
        drain(backend, 0.6)
        print("\nsent. Did you feel it?")
        return 0

    results = run_probes(backend, probes,
                         only=set(args.only) if args.only else None)
    summary(results, followup=args.followup)
    return 0


if __name__ == "__main__":
    sys.exit(main())
