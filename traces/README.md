# GIP trace corpus

Real GIP bytes captured from the Razer Wolverine V3 TE, committed so the dext's
packet logic can be exercised **off-device in under a second** instead of
through build → sign → deploy → replug → press buttons by hand.

Captured with [`debug/capture_trace.py`](../debug/capture_trace.py), which taps
both interrupt endpoints of `debug/wolverine.py`'s `UsbBackend`. Capture needs
no code signing and no SIP change, so the corpus is buildable regardless of
dext deployment state.

## Format

Plain text, one transfer per line. Comments (`#`) and blank lines are ignored,
so a parser is ~10 lines in any language.

```
# openwolverine-trace v1
# name: face-buttons
# captured: 2026-07-24T14:03:11-0700
# device: 0x1532:0x0a43 bcdDevice=0x0036
# interface: 0 ep_in=0x81 ep_out=0x01
# host: macOS 25.5.0
# script: Press and fully release, one at a time, ...
# why: Byte 4 bit assignments ...
#
# rx = device->host (what the dext's ReadComplete receives)
# tx = host->device (what the dext's gipQueueWrite emits)
# format: <dir> <t_seconds> <hex bytes>
#
tx    0.000 05 20 01 01 00
rx    0.031 03 20 00 00
rx    1.204 20 00 0b 20 10 00 00 00 ...
```

`t_seconds` is relative to the first transfer, from `time.monotonic()`. It is
recorded for heartbeat-cadence and hot-plug-race questions; a replay harness
that only checks reframing can ignore it.

The `bcdDevice` in the header matters: `0x0036` is the post-2026-07-12 firmware.
If a future trace disagrees with an old golden, check this line first.

## What the goldens may and may not assert

**Assert mechanical reframing only — bytes out for bytes in.** Example: an `rx`
line with command `0x20` and ≥19 bytes must produce a **19**-byte HID report whose
header is `20 <flags> <seq> 0f` followed by the first **15** payload bytes verbatim
(`driver/WolverineDriver/RazerWolverineDriver.cpp:505-510`). That is auditable
by reading five lines of code.

> **Corrected 2026-07-24 (v0.2.3).** This read 18 bytes / `0x0e` / 14 payload
> bytes, matching the driver at the time. That framing was a **bug**: it was the
> Xbox One S report shape published under a Series X PID, so gamecontrollerd
> discarded every `0x20` report and no input reached macOS. See
> [`../docs/SESSION_2026-07-24.md`](../docs/SESSION_2026-07-24.md) §7. Any golden
> generated against the old shape is invalid — regenerate it.

**Never golden semantics** — "bit 4 means A", "LY is inverted", "this is a
diagonal". Those come from a human watching a screen while pressing a button,
and if that human was wrong, a golden freezes the bug in place and makes it look
verified. Semantic correctness stays a human check, per-milestone, against Steam
and the browser gamepad tester.

## Corpus

`uv run capture_trace.py --list` shows live capture status. Each trace is one
session with a scripted human action; see the `# why:` header in each file.

| Trace | Covers |
|---|---|
| `init` | power-on burst (tx), announce `0x02`, `0x03` heartbeat cadence |
| `face-buttons` | byte 4 bits 4-7 (A/B/X/Y), isolated presses |
| `dpad` | byte 5 bits 0-3 incl. diagonals (two bits at once) |
| `triggers` | full uint16 0..1023 analog ramp for LT and RT |
| `shoulders` | byte 5 bits 4-5 (LB `0x10`, RB `0x20`) as isolated presses |
| `sticks` | int16 LE axis extremes + rest values; byte 5 bits 6-7 (L3/R3) |
| `menu-view-guide` | byte 4 bits 2-3; the separate `0x07` guide packet **and our ack on tx** |
| `paddles` | open question — payload bytes 14-31, unmapped since 2026-07-04 |
| `idle` | proves GIP emits only on state *change*; pins heartbeat interval |

Deliberately **not** captured: unplug. The interesting unplug behavior is the
dext's `ReadComplete` receiving a non-success status and declining to re-arm
(`RazerWolverineDriver.cpp:483-487`); pyusb just raises on the host side, so a
trace would record nothing useful. That stays an on-device check.

## Findings from the corpus so far

### Verified bit coverage

Every entry below was confirmed against the real device with isolated presses.
Cells marked ⬜ are not yet covered by any captured trace.

| Byte | Bit | Value | Control | Verified by |
|---|---|---|---|---|
| 4 | 2 | `0x04` | Menu | ✓ `menu-view-guide` |
| 4 | 3 | `0x08` | View | ✓ `menu-view-guide` |
| 4 | 4 | `0x10` | A | ✓ `face-buttons` |
| 4 | 5 | `0x20` | B | ✓ `face-buttons` |
| 4 | 6 | `0x40` | X | ✓ `face-buttons` |
| 4 | 7 | `0x80` | Y | ✓ `face-buttons` |
| 5 | 0-3 | `0x01`/`02`/`04`/`08` | D-pad U/D/L/R + all 4 diagonals | ✓ `dpad` |
| 5 | 4 | `0x10` | LB | ✓ `shoulders` |
| 5 | 5 | `0x20` | RB | ✓ `shoulders` |
| 5 | 6 | `0x40` | L3 | ✓ `sticks` |
| 5 | 7 | `0x80` | R3 | ✓ `sticks` |
| 6-9 | — | uint16 LE | LT, RT (0..1023) | ✓ `triggers` |
| 10-17 | — | int16 LE | LX, LY, RX, RY (±32768) | ✓ `sticks` |
| 18 | 0 | `0x01` | Share / screenshot | ✓ `system-buttons` |
| 19-35 | — | — | **always zero — paddles are NOT here** | ✓ `paddles` |
| — | — | — | Profile button — **sends no GIP traffic at all** | ✓ `system-buttons` |
| — | — | — | Paddles — **mirror standard buttons, or are silent** | ✓ `paddles` |

> **Two byte numberings are in play — do not mix them.** This table uses *packet*
> byte offsets, matching HANDOFF §5: `data[0..3]` is the GIP header
> (cmd, flags, seq, len) and `data[4]` is the first payload byte. So packet byte
> 18 is *payload* byte 14, the first byte of the Wolverine's extended tail. An
> off-by-four here is an easy and consequential mistake.

All HANDOFF §5 assignments checked so far have held. No corrections needed yet.

**The `0x03` status heartbeat is not a periodic keepalive.** Across three
captures (3 s, 8 s, 15 s) the controller sent exactly **two** status packets —
one ~15 ms after our power-on burst, one at ~2.5-3.0 s — then went completely
silent for the rest of the window. Silence is the normal idle state, not a hang
or a dropped pipe.

> **Amended 2026-07-24: the cadence depends on who is driving the pad, so this is
> not a hardware constant.** The captures above ran with **no host consumer** —
> only `capture_trace.py`. With `gamecontrollerd` having adopted the pad and powered
> it on, `0x03` arrives **every 20.1 s, metronomically** (251 packets over a
> 90-minute dext log; every interval 20.1 s bar one 382.6 s gap spanning a replug
> and two sleep cycles). So: silence is normal when nothing has powered the device
> on, and a 20.1 s beat is normal when something has. **A watchdog keyed to either
> figure would misfire in the other state** — which is why `ReadComplete` must stay
> armed through arbitrary silence regardless.

That matters for the dext: `ReadComplete` must stay armed through arbitrarily
long silence and must never gain a watchdog that reads a quiet pipe as failure.
The current code is correct here — it re-arms `AsyncIO` unconditionally on
success and only stops on a non-success status
(`RazerWolverineDriver.cpp:483-487`, `:529-532`).

**The init burst is byte-identical between the Python reference and the dext.**
Captured `tx` lines in `init.gip`:

```
05 20 01 01 00           power-on,  seq 1
0a 20 02 03 00 01 14     LED quirk, seq 2
05 20 03 01 00           power-on,  seq 3
```

These match what `RazerWolverineDriver.cpp` emits exactly — `gipSend` with
`kPowerOnPayload` / `kLedPayload` and its seq starting at 1
(`:274-280`, `:543-553`). Previously that equivalence could only be checked by
reading two implementations side by side; it is now a committed golden.

**Byte 4 face-button bits confirmed against the real device.** `face-buttons.gip`
captured four isolated presses (press order A, B, **Y, X** — confirmed with the
human who pressed them, which is the only way to settle bit-to-label questions):

| Bit | Value | Button | HANDOFF §5 |
|---|---|---|---|
| 4 | `0x10` | A | ✓ correct |
| 5 | `0x20` | B | ✓ correct |
| 6 | `0x40` | X | ✓ correct |
| 7 | `0x80` | Y | ✓ correct |

Byte 5 stayed `0x00` throughout and all six analog fields stayed 0, so the
capture is uncontaminated by stick drift. Exactly 8 input reports for 4 presses
and 4 releases — no bounce, and further confirmation that GIP emits on state
change only.

Note the trap this nearly walked into: the bits arrived in the order
`0x10, 0x20, 0x80, 0x40`, which *looks* like X and Y are swapped if you assume
the presses followed the order written in the capture script. They did not. This
is why `analyze_trace.py` reports which bits moved and never asserts which
button they mean.

**Byte 5 D-pad bits confirmed, including all four diagonals.** `dpad.gip` has 9
distinct byte-5 states — four cardinals, four diagonals, and rest:

| Bit | Value | Direction | Diagonal | Value |
|---|---|---|---|---|
| 0 | `0x01` | Up | Up+Right | `0x09` |
| 1 | `0x02` | Down | Down+Right | `0x0a` |
| 2 | `0x04` | Left | Up+Left | `0x05` |
| 3 | `0x08` | Right | Down+Left | `0x06` |

All match HANDOFF §5. Unlike the face buttons, these needed no human
confirmation of press order: the cardinals were established by isolated presses,
so each diagonal decomposes unambiguously (`0x05` = `0x04|0x01` = Left|Up no
matter when it was pressed).

**Diagonals really do set two bits in one report**, which is the case a hat-switch
translation would have to collapse and get wrong. The dext passes byte 5 through
verbatim (`RazerWolverineDriver.cpp:509`), so it is correct here by construction
— worth keeping in mind if a generic-gamepad fallback descriptor is ever revived,
since that path *would* need hat translation.

**Capture technique note:** a *rolled* Up→Right press never produces `0x09` — the
contacts close sequentially and you get Up, then Right. Both edges must be held
together deliberately. The first `dpad` capture missed `0x09` entirely for this
reason.

**This pad does not have stick drift.** The first `dpad` capture showed `LX`
resting near `-2392` and `LY` near `-160`, which looked like meaningful drift. The
clean re-capture showed all six analog fields at exactly `0`, so the offset was a
thumb resting against the adjacent left stick, not hardware. Recorded because
"does this controller drift?" would otherwise stay an open worry — and because it
shows why a rest-value claim must come from `sticks.gip`, never from a trace whose
purpose was something else.

**Trigger range confirmed: uint16 LE, 0..1023.** `triggers.gip` has 533 input
reports covering **173 distinct LT values and 291 distinct RT values**, both
reaching exactly `0` and `1023`. So HANDOFF §5's "uint16 LE, 0..1023" at payload
bytes 6-9 is confirmed with dense intermediate coverage, not just endpoints — the
analog ramp is what makes this trace expensive to re-capture and worth keeping.

**A corpus design lesson, learned the hard way.** This started as one
`shoulders-triggers` trace covering LB/RB *and* the analog ramps. The capture came
back with perfect trigger data and **no LB/RB presses at all** — and nothing in
the packet-count summary could reveal it, because a button that was never pressed
and a button that sends no packets look identical. Byte 5 bits 4-5 sat unverified
while the trace was marked captured.

Fixed by splitting into `triggers` and `shoulders`: **one control group per
trace**, so the corpus status list itself tracks coverage instead of hiding a
half-done capture behind a filename. Worth remembering before adding any future
multi-control trace.

**Stick axes: int16 LE, full ±32768 range, and resting at exactly zero.**
`sticks.gip` has 1917 input reports. All four axes reach both rails
(`-32768` and `32767`), confirming HANDOFF §5's int16 LE layout at payload bytes
10-17 with genuine full-scale travel.

The rest value is **exactly `0` on all four axes** — not merely close to it:

| Axis | Most common value | Samples at exactly 0 | Last sample |
|---|---|---|---|
| LX | `0` | 946 / 1917 | `0` |
| LY | `0` | 946 / 1917 | `0` |
| RX | `0` | 981 / 1917 | `0` |
| RY | `0` | 980 / 1917 | `0` |

Roughly half of all samples sit at exact zero and there is no secondary cluster
near it, so **this controller has no stick drift and needs no deadzone
compensation in the dext.** Passing raw axis values through is correct.

Two things this retroactively settles: the `LX ≈ -2392` seen in the first `dpad`
capture was definitely thumb contact, since the hardware rests at exact zero; and
`analyze_trace.py`'s `first=` column is *not* a rest value — it is just the first
sample, which is mid-motion whenever a capture starts with a hand already on the
stick. Rest values must come from the mode across the trace.

**Menu and View confirmed; byte 4 is now fully mapped.** `menu-view-guide.gip`
shows Menu = `0x04` (bit 2) and View = `0x08` (bit 3), matching HANDOFF §5.

**The guide `0x07` packet does NOT request an ACK — HANDOFF §5 is wrong on this.**
Both captured guide packets are 6 bytes with flags `0x20`:

```
rx 6.189  07 20 02 02 01 5b     guide down
rx 6.341  07 20 03 02 00 5b     guide up
              ^^ flags = kGIPFlagInternal only; kGIPFlagNeedsAck (0x10) is CLEAR
```

HANDOFF §5 states the guide button "needs ACK; ACK logic implemented". On this
firmware (`bcdDevice=0x0036`) it does not. **No packet anywhere in this corpus —
across all seven traces — has the `0x10` needs-ack bit set.**

Consequences, and they cut against an assumption this corpus was built on:

- The dext's ack path (`gipSendAck`, and the `data[1] & kGIPFlagNeedsAck` branch
  at `RazerWolverineDriver.cpp:495-497`) **never fires on this hardware.** It is
  not wrong, but it is unreachable and therefore unverifiable by any real
  traffic we can capture. It cannot be goldened; it can only be unit-tested
  against synthetic input.
- The plan to verify the write path end-to-end via the guide trace **does not
  work.** Real device traffic never exercises it. The only write path this corpus
  can verify is the init burst, which it does.

The `0x07` forwarding itself *is* now verified: the packet is exactly 6 bytes, the
dext forwards 6 bytes verbatim (`:511-515`), and the descriptor declares report ID
`0x07` with report count 5 — 1 ID byte + 5 = 6. Consistent end to end.

**The extended payload tail carries a live control.** One input report in this
trace has payload byte 14 set:

```
rx 3.041  20 00 02 20 | 00 00 00 00 00 00 00 00 00 00 00 00 00 00 | 01 00 00 ...
                        ^--------- payload bytes 0-13 ---------^   ^^ payload byte 14
```

This is the first non-zero extended tail in the corpus, and at capture time it
looked architecturally significant: the dext then dropped everything from payload
byte 14 onward, so this control could not reach the host.

> **✅ Resolved 2026-07-24 (v0.2.3) — this is the Share button, and it now works.**
> The premise above was wrong. Apple's Series X descriptor declares report `0x20`
> with count **`0x12`** (19 bytes = 4-byte header + **15** payload), not `0x11`/18/14
> — the project had extracted the wrong variant and was publishing One S's shape.
> Payload byte 14 is *inside* a real Series X report, and once the dext was fixed to
> forward 15 payload bytes, **a Share press reached Steam and triggered its
> screenshot path within 0.4 s** ([`../docs/SESSION_2026-07-24.md`](../docs/SESSION_2026-07-24.md)
> §8.3). SDL exposes it as `misc1`. There is no functional gap here.

**At least one physical button sends nothing at all over GIP.** The person who
made this capture pressed five controls in order — profile, screenshot, Menu,
View, Xbox — but the trace holds only four events: one `pb14=01`, then Menu, View,
and the guide `0x07`. So **either the profile or the screenshot button produces no
USB traffic whatsoever**, handled entirely onboard by the controller.

**`system-buttons.gip` settled it.** Three profile presses, a 5 s gap, three
screenshot presses. The trace holds **three** `pb14=01` events, all clustered in
the second half, and **nothing whatsoever** in the first 11 seconds:

```
rx  0.017  pb14=00     rest
                       <- 3 profile presses happened in here: NO PACKETS AT ALL
rx 11.457  pb14=01     screenshot 1
rx 11.781  pb14=00
rx 12.885  pb14=01     screenshot 2
rx 13.201  pb14=00
rx 14.637  pb14=01     screenshot 3
rx 14.921  pb14=00
```

Three presses, three events, exact match. So:

- **Profile button: emits no GIP traffic whatsoever.** It is handled entirely
  onboard. No driver — ours, Apple's, or Steam's — can observe a profile switch.
  Any future feature that needs to know the active onboard profile is impossible
  over this transport.
- **Share / screenshot button: packet byte 18 bit 0 (payload byte 14 bit 0).**

> **⚠️ RETRACTED 2026-07-24.** This paragraph used to conclude: *"a real Xbox
> Series X pad also reports Share in the extended payload, and Apple's descriptor
> has no room for it (report `0x20`, count 17 → 14 payload bytes) … the dext
> discarding packet byte 18 is faithful to the standard identity, not a defect."*
> **Every part of that is wrong.** Apple's Series X descriptor declares count
> **`0x12`** — 19 bytes, **15** payload bytes — so packet byte 18 fits, and a real
> Series X pad does deliver Share. The dext was discarding it because the project
> had extracted the **Xbox One S** descriptor and mislabelled it Series X. Fixed in
> v0.2.3; **Share now works end-to-end into Steam**
> ([`../docs/SESSION_2026-07-24.md`](../docs/SESSION_2026-07-24.md) §7, §8.3).
>
> **The lesson is worth more than the fact.** A dropped byte was rationalized as
> *fidelity to the clone* on the strength of a descriptor byte nobody had verified
> against the symbol table. That reasoning was self-sealing: it explained the
> missing control so satisfyingly that it removed the motive to check. When a
> "faithful by design" argument happens to excuse a missing feature, verify the
> premise — here, one `nm | grep DeviceDescriptor` would have settled it.

Share is a normal, working control under the byte-exact Series X clone. No
supplementary vendor report is needed, and nothing about the clone has to be given
up to expose it.

**The paddle question, open since 2026-07-04, is closed: paddles are not in the
extended payload, and they need no driver work.** `paddles.gip` captured six
deliberate presses (M1 through M6, in order). Only **two** produced any traffic,
and both reported as **`b4=0x40` — the X button**:

```
6.837  b4=40  tail all zero     paddle -> X
7.025  b4=00
8.905  b4=40  tail all zero     paddle -> X
9.069  b4=00
```

The extended tail stayed `00` for every byte of every report, and all six analog
fields stayed `0`, so no paddle maps to a trigger or an axis either.

This confirms HANDOFF §8's hypothesis exactly: **paddles are onboard remaps of
standard buttons**, configured via Synapse on Windows. In the currently loaded
profile two paddles are bound to X and the other four are unassigned, which is
why they emit nothing.

The consequences are unusually good for the project:

- **No protocol or driver work is required for paddles.** The bound ones already
  arrive as ordinary face-button bits and pass through the dext untouched.
- The standard-identity design handles them *perfectly*, precisely because they
  are indistinguishable from face buttons on the wire. A real Series X pad has no
  paddles, and none are needed — the remap happens before the packet exists.
- Unassigned paddles are a **Synapse configuration** task, not an openwolverine
  task. HANDOFF §7's "map the M1/M2 paddles" follow-up can be struck.

Still unknown, and of documentation-only value: *which* two of M1-M6 are bound to
X. The two events are 2.07 s apart, consistent with two consecutively-pressed
paddles, but the trace cannot name them. Worth knowing only because two paddles
bound to the same button are redundant in play and one could be freed up in
Synapse.

**Device sequence numbers have gaps.** Within one capture, rx seqs jumped
`0x11 -> 0x13`, and they keep advancing while the interface is unclaimed. So the
controller's seq counter is not a per-endpoint packet count and must not be used
to detect dropped packets on `0x81`.

## Capturing

```bash
cd debug
uv run capture_trace.py --list              # see the corpus and what's captured
uv run capture_trace.py init                # one session, prompts before starting
uv run capture_trace.py dpad --seconds 45   # more time if the script feels rushed
uv run capture_trace.py --stat ../traces/*.gip
```

Preflight runs first and refuses to start on the two failure modes that produce
a silently useless corpus:

- **Steam running** — `steam_osx` claims the raw device and aborts endpoint
  reads every ~2.5 s (HANDOFF, 2026-07-12). Quit Steam fully.

> **Also expect to have to unload the dext, as of 2026-07-24.** Capture claims
> interface 0 via libusb, and a loaded, matched dext holds that interface with an
> exclusive `Open`. That exclusivity is what stopped Steam's raw driver from
> claiming the device (`../docs/SESSION_2026-07-24.md` §8.1), and it applies to our
> own capture tool for the same reason. The whole corpus was captured before the
> dext was loading, so this had not come up. If capture fails to claim the
> interface, `systemextensionsctl uninstall` the dext first — don't debug pyusb.
- **Controller in XInput/PC mode** (PID `0x0a45`) — gamepad data moves to an
  `ff/5d/01` interface that neither macOS nor our dext reads. Use the firmware
  button combo to return to default GIP mode (PID `0x0a43`).
