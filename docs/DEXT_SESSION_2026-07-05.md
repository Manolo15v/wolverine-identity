# DriverKit dext MVP — Session handoff (2026-07-05)

*Full-detail record of the first dext implementation session. Companion to
`PLAN_DRIVERKIT_DEXT.md` (the original plan) and `HANDOFF.md` (project-wide
state). Written for the next session to resume without re-deriving anything.*

## TL;DR — where things stand

The MVP works: **the dext matches the Wolverine on the USB bus, speaks GIP,
and publishes a standard HID gamepad** that streams correct input (verified
byte-level via hidapi and interactively at hardwaretester.com/gamepad — all
buttons, sticks, triggers correct). Steam detects it after manual controller
config. Version **0.1.5/6** is the last build, activated and approved.

Not done: Steam button mapping is wrong out of the box, sleep/wake needs a
replug, Steam's own Xbox driver fights ours on replug, GameController
framework doesn't adopt the pad, no rumble, no paddles.

## What was built

```
driver/
  project.yml                      # XcodeGen spec — regenerate with `xcodegen generate`
  sign-dev.sh                      # ad-hoc signs dext + app with entitlements (Phase A)
  OpenWolverine.xcodeproj          # generated — do not edit by hand
  WolverineApp/                    # SwiftUI container app
    WolverineApp.swift             # @main
    ContentView.swift              # status UI; auto-activates on launch (.onAppear)
    ExtensionManager.swift         # OSSystemExtensionRequest + delegate (.replace on upgrade)
    WolverineApp.entitlements      # system-extension.install
    Info.plist
  WolverineDriver/                 # the dext (DriverKit C++)
    RazerWolverineDriver.iig/.cpp  # IOUserHIDDevice subclass — GIP→HID driver
    RazerWolverineUSBDevice.iig/.cpp # device-level configurator (see below)
    GIP.h                          # protocol constants, report struct, translation
    HIDReportDescriptor.h          # gamepad descriptor bytes
    WolverineDriver.entitlements   # driverkit + transport.usb (VID/PID) + family.hid.device
    Info.plist                     # TWO IOKit personalities (see below)
```

Current version: **CFBundleShortVersionString 0.1.5 / CFBundleVersion 6.**
Bump BOTH on every dext change or sysextd won't replace the staged copy.

### Architecture (two personalities, mirroring Apple's XboxGamepad.dext)

Verified locally by dumping `/System/Library/DriverExtensions/XboxGamepad.dext/Info.plist`:
Apple's GIP driver uses this exact two-layer structure, which we copied.

1. **`RazerWolverineV3TEDevice`** — matches `IOUSBHostDevice` (VID 0x1532 /
   PID 0x0A43), `IOClass IOUserService`, `IOUserClass RazerWolverineUSBDevice`.
   The Wolverine is a vendor-class (0xFF) device, so macOS's composite driver
   normally does NOT configure it → no interface nubs exist → nothing for an
   interface driver to match. This service Opens the device and calls
   `SetConfiguration(1, /*matchInterfaces*/ true)`, creating and registering
   the `IOUSBHostInterface` nubs. Without it the HID personality never matches
   (this was the first "driver activates but nothing happens" mystery).

2. **`RazerWolverineV3TE`** — matches `IOUSBHostInterface` (VID/PID + class
   triple FF/47/D0), `IOClass AppleUserHIDDevice`, `IOUserClass
   RazerWolverineDriver` (subclass of `IOUserHIDDevice`). Flow:
   - `handleStart()`: reject interface ≠ 0 (see gotcha below) → `Open` →
     `CopyPipe(0x81)` / `CopyPipe(0x01)` → `CreateIOBuffer(kIOMemoryDirectionInOut, 64)`
     ×2 + report buffer → `CreateActionReadComplete/WriteComplete` → arm first
     `AsyncIO` read → send GIP init burst.
   - `Start()`: `Start(SUPERDISPATCH)` then **`RegisterService()`** — without
     this the AppleUserHIDDevice node stays `!registered` and no HID stack
     builds on it (hidutil shows nothing).
   - `ReadComplete`: hex-log packet → ACK if `data[1] & 0x10` → dispatch:
     `0x20` input → translate → `handleReport()`; `0x07` guide → latch bit,
     repost report; `0x02` announce → **re-run init burst** (hot-plug race);
     `0x03` heartbeat → ignore; else log. Re-arm read only on success status.
   - `WriteComplete`: drives the 3-packet init burst one write at a time
     (strict serialization on the single OUT pipe), then drains a 1-deep
     pending write slot (used by ACKs).
   - `Stop()`: abort pipes, release everything, `Close`, super.

### GIP protocol facts used (all byte-exact ports of `python/wolverine.py`)

- Packet: `[cmd, flags, seq, payload_len, ...payload]`; seq increments 1..255
  skipping 0.
- Init burst: power-on `05 20 <seq> 01 00` → LED quirk `0A 20 <seq> 03 00 01 14`
  → power-on again. (python `_power_on`, wolverine.py:195)
- ACK (`_ack`, wolverine.py:201): `01 20 <incoming seq> 09 00 <cmd> 20 <len> 00 00 00 00 00`
  — echoes the incoming sequence, does not bump ours.
- Input `0x20`: byte 4 = Menu/View/A/B/X/Y bits, byte 5 = dpad+LB/RB/L3/R3,
  bytes 6–9 LT/RT uint16 LE 0..1023, bytes 10–17 LX/LY/RX/RY int16 LE.
- HID report (15 bytes packed, `GIP.h`): x,y,rx,ry (int16) · z,rz (uint16
  0..1023) · hat (4 bit + pad, 8=null) · 15 button bits + pad. **Y axes are
  negated** (GIP up-positive → HID down-positive) with INT16_MIN clamp.
  Button order: 1..11 = A,B,X,Y,LB,RB,L3,R3,Menu,View,Guide; 12–15 reserved
  for paddles.
- Heartbeat `03 20 xx 04 80 00 00 00` arrives every ~20 s when idle.

## Phase A dev environment (current machine state)

- Full Xcode 26.6 + DriverKit 25.5 SDK installed. `xcode-select` points at Xcode.
- **SIP disabled** (`csrutil disable` from recoveryOS) — remember Phase B exit!
- `systemextensionsctl developer on`.
- Signing: Xcode **refuses** ad-hoc signing against the DriverKit SDK
  ("Ad Hoc code signing is not allowed with SDK DriverKit") and also refuses
  mixed app/dext certs. Workaround that works: build both targets with
  `CODE_SIGNING_ALLOWED=false` (set in project.yml), then run
  **`swift/sign-dev.sh`** which `codesign --force --sign -` the dext (with the
  DriverKit entitlements) and then the app (with system-extension.install).
  Ad-hoc + restricted entitlements passes because SIP/AMFI is relaxed.
- The dext product is named by its bundle id
  (`com.openwolverine.WolverineApp.WolverineDriver.dext`) via PRODUCT_NAME.

### Build & deploy loop

```bash
cd swift
# after editing sources:
plutil -replace CFBundleVersion -string <N+1> WolverineDriver/Info.plist
plutil -replace CFBundleShortVersionString -string 0.1.<x> WolverineDriver/Info.plist
xcodegen generate           # only needed if project.yml changed
xcodebuild -project OpenWolverine.xcodeproj -scheme WolverineApp -configuration Debug build
./sign-dev.sh
# deploy: uninstall-then-activate is MORE RELIABLE than replace (see learnings)
systemextensionsctl uninstall - com.openwolverine.WolverineApp.WolverineDriver
open ~/Library/Developer/Xcode/DerivedData/OpenWolverine-*/Build/Products/Debug/WolverineApp.app
# app auto-activates on launch; fresh installs need one System Settings approval
```

### Observability

```bash
systemextensionsctl list                       # dext state
/usr/bin/log show --last 5m --info --predicate 'composedMessage CONTAINS "openwolverine:"'
/usr/bin/log stream --info --predicate 'composedMessage CONTAINS "openwolverine:"'
ioreg -l -w0 -r -n "Razer Wolverine V3 Tournament Edition"   # registry tree
hidutil list | grep -i 1532                    # HID publication
ls -t /Library/Logs/DiagnosticReports/ | grep -i wolverine   # dext crashes (.ips)
```

**⚠️ The user's zsh profile shadows `log` with an alias/function — always use
`/usr/bin/log`.** This cost an hour of "the driver produces no logs".

Byte-level HID verification without a GUI (proved the whole pipeline):

```bash
cd python && uv run python - <<'EOF'
import hid, struct, time
d = hid.device(); d.open(0x1532, 0x0A43); d.set_nonblocking(True)
end = time.time() + 12
while time.time() < end:
    data = bytes(d.read(64))
    if len(data) >= 15:
        print(struct.unpack('<hhhhHHBH', data[:15]))
    else: time.sleep(0.004)
EOF
```

## Bugs found & fixed this session (the hard-won knowledge)

1. **No interface nubs on a vendor-class device.** First activation matched
   nothing: `ioreg` showed the IOUSBHostDevice with zero child interfaces.
   Fix: the `RazerWolverineUSBDevice` configurator personality (above).

2. **SIGBUS in the dext (crash report analysis).**
   `CreateIOBuffer(kIOMemoryDirectionOut, …)` returns a buffer mapped
   **read-only** into the dext; the `memcpy` staging outgoing packets crashed
   with `EXC_BAD_ACCESS / KERN_PROTECTION_FAILURE` in `_platform_memmove`.
   Fix: allocate USB buffers `kIOMemoryDirectionInOut`. Crash reports land in
   `/Library/Logs/DiagnosticReports/com.openwolverine.*.ips` (JSON after line 1).

3. **HID device published but invisible to hidutil.** The AppleUserHIDDevice
   node sat `!registered`. `IOUserHIDDevice` does NOT register the service for
   you. Fix: override `Start`, call `RegisterService()` after
   `Start(SUPERDISPATCH)` (same as Karabiner's virtual HID devices).

4. **Leaked exclusive Open wedged all USB matching until reboot.** Both of the
   Wolverine's interfaces carry the same FF/47/D0 triple (HANDOFF §3's claim
   that the audio interface has a different signature is WRONG — verified in
   ioreg). So the personality matches interface 1 (GIP audio) too; that
   instance failed at `CopyPipe(0x81)` and returned false from `handleStart`
   **without Close()** — DriverKit does not call `Stop` when `handleStart`
   fails. The leaked open left zombie device nodes `inactive, busy` forever;
   after two replugs, matching collapsed entirely (composite driver +
   usbaudiod grabbed the device instead). Fixes: (a) `teardownUSB()` cleanup on
   every failure path in `handleStart`; (b) reject interface ≠ 0 *before*
   `Open` by reading the provider's `bInterfaceNumber` property via
   `SearchProperty`.

5. **`bInterfaceNumber` in the personality kills matching.** Adding it to the
   Info.plist personality made the driver match NOTHING (USB interface
   matching honors that key only in specific key-set combinations). Reverted;
   the in-code check (fix 4b) does the job. Apple's own personalities use only
   VID/PID + class triple.

6. **Hot-plug init race → controller stays dark/silent.** When the controller
   boots after our init burst (or its announce `02 20` fires before our read
   loop is armed), it never enters input-streaming mode: only 20-second
   heartbeats arrive, zero `0x20` packets, LED off, invisible to browsers
   (the Gamepad API only lists a pad after its first input). Fix: on receiving
   announce `0x02`, reset `initStage` and re-run the power-on burst. Residual
   gap: if the announce itself is missed there is no retry — see Known Bugs.

7. **sysextd upgrade fragility.** Rapid replace-activations wedged sysextd
   (it literally crashed: `Fatal error: … Probably rollback?` in
   `extension_manager.swift:1388`), leaving stacked `[terminating …]` entries
   that only a reboot clears. Reliable loop: **uninstall → activate fresh**
   instead of replace; keep the controller unplugged during dext swaps.
   Re-approval in System Settings is only needed after uninstall (fresh
   install), not for replace.

## Verified working (as of v0.1.5)

- Dext activation via container app, auto-activate on launch.
- Device configuration + interface matching + clean attach on plug.
- GIP init, read loop, heartbeats, input decode, guide-packet path.
- Clean unplug teardown (`read stopped → usbdevice Stop → Stop → free`).
- HID publication: `hidutil` row (VID 0x1532, usage page 1, usage 5) with
  `AppleUserHIDEventDriver` consuming our descriptor.
- Full input correctness at HID level (hidapi capture: per-button bits, RT
  0→1023 sweep, stick values) and in the browser gamepad tester (user: "perfect").
- Steam detects the controller (after user ran Steam's controller config).
- Replug recovery works when Steam is closed (user must press a button once
  to wake the controller — that's the announce→re-init path doing its job).

## Known bugs / open issues (next session's worklist)

1. **Sleep/wake: controller not re-detected after laptop sleep; needs replug.**
   Hypothesis: USB suspend/resume — our dext has no power management. The read
   loop probably dies with an abort status on suspend (we deliberately don't
   re-arm on error) and nothing re-inits on resume. Options: adopt
   `SetPowerState` / power-management registration; or detect resume via read
   failure status + re-arm with retry; check what status code arrives on wake
   (log will show `read completed with status 0x…`).

2. **Steam mapping wrong.** Steam (SDL) sees a generic HID gamepad and guesses
   a layout that doesn't match ours (physical A/B/X/Y vs what Steam reads is
   scrambled). Options, in rough order of preference:
   (a) ship an SDL gamecontroller mapping string / let the user map once in
   Steam's UI (their manual config already "worked" — persistence unclear);
   (b) reorder our descriptor/buttons to SDL's expected generic-gamepad shape;
   (c) investigate what layout SDL's HIDAPI heuristics expect for
   usage-page-1/usage-5 devices with 15 buttons + hat.

3. **Steam fights the driver on replug.** With Steam open, replug → Steam
   shows "Xbox 360/XInput controller" with a connect/disconnect loop, and the
   pad disappears from the browser too. Explanation: Steam's built-in
   controller support includes a raw libusb GIP driver; on hot-plug it races
   us for interface 0 (it knows the Razer VID/PID as an Xbox-style pad). Our
   dext should win kernel matching, but Steam claiming the *device* via
   IOUSBHost user client can still disrupt. Mitigations to try: disable
   "Xbox controller support"/third-party support toggles in Steam →
   Settings → Controller; or investigate whether our exclusive Open of
   interface 0 is enough and the loop is purely Steam-side UI. Not a browser
   config issue — the loop starves the HID device of input.

4. **GameController framework doesn't adopt the pad** (`GCController.controllers()`
   empty while hidutil sees it). Generic HID gamepads are supposed to be
   supported; may require specific elements (e.g., specific usages, battery,
   or a `Console`-style collection) or may key off known VID/PIDs. Low
   priority: browsers/Steam don't need it, but `wolverine.py --backend gc`
   full-circle test and Apple-native games do.

5. **Missed-announce residual race** (see fix 6): if the controller's announce
   arrives before our read loop is armed AND the controller ignores our early
   init burst, it stays silent with no recovery. Consider: retry power-on if
   no input/announce within ~1 s of start (timer or piggyback on first
   heartbeat: if heartbeat received but no input report ever, re-init once).

6. **Cosmetic/robustness backlog:** rumble (`setReport` → GIP `0x09`) — also
   worth checking whether Steam sending output reports to us errors today
   (IOUserHIDDevice default setReport behavior unverified);
   paddles M1–M4 (payload bytes 14–31); battery from `0x03`; the LED quirk
   packet may be unnecessary for this controller.

## Next steps (proposed order)

**Superseded for bugs 2, 4, 6 (2026-07-05):** the active plan is
[`plans/PLAN_STANDARD_IDENTITY.md`](../plans/PLAN_STANDARD_IDENTITY.md) —
clone the Xbox Series X HID identity (Apple's own passthrough descriptor +
Microsoft VID/PID) so gamecontrollerd adopts the pad and Steam/browsers get
it via GCController. Implemented on `experimental/standard_identity` (v0.2.0);
the decisive test is `wolverine.py --backend gc` (plan §5 step 4).

1. ~~Steam mapping (bug 2)~~ → standard-identity plan.
2. Sleep/wake re-init (bug 1) — check wake status code in logs, then either
   power management or read-loop restart. Unaffected by the identity change.
3. Steam replug fight (bug 3) — try Steam controller-support toggles first
   (USB-layer fight; also unaffected by the identity change).
4. Announce-miss retry (bug 5) — small, removes the "press a button after
   replug" quirk (that button press generates the input that flushes state;
   a proactive re-init should remove it).
5. ~~Rumble + setReport handling (bug 6)~~ → `setReport` is now implemented
   (forwards output reports 0x01/0x05 as GIP packets, logs everything); rumble
   channel is open question §7.1 of the plan.
6. ~~GameController adoption (bug 4)~~ → standard-identity plan (its whole point).
7. Eventually Phase B: enroll ($99), real signing, `systemextensionsctl
   developer off`, `csrutil enable`, re-verify under Full Security
   (checklist in PLAN_DRIVERKIT_DEXT.md).

## Machine-state reminders

- SIP is OFF and developer mode is ON (Phase A posture) — do not forget
  Phase B exit steps when the driver is done.
- The kext folder (`c++/`) is obsolete; dext lives in `swift/`.
- Spotify holds a user client on the USB device (harmless, ignore it in ioreg).
- XcodeGen is installed via Homebrew; regenerate the project after any
  project.yml change.
