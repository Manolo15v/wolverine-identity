# openwolverine — Handoff Document

*Last updated: 2026-07-24*

> **2026-07-24 — ✅ MILESTONE: the controller works natively on macOS.** Safari's
> gamepad tester shows **all controls correct** with no manual configuration, via
> `GCXboxGamepad` adoption. Only rumble is missing, and that is structural (see
> below). Full detail: [`docs/SESSION_2026-07-24.md`](docs/SESSION_2026-07-24.md).
> Current version **0.2.3/10**.
>
> **The bug that had blocked input was a documentation error, not a coding one.**
> `PLAN_STANDARD_IDENTITY.md` found Apple's four report descriptors by byte-pattern
> search and *guessed* which model each belonged to. The symbol table
> (`nm | grep DeviceDescriptor`) says **Series X uses `95 12` (19-byte report)**,
> not the `95 11` the plan assumed. Publishing One S's report shape under Series
> X's PID made gamecontrollerd's decoder discard every `0x20` input report, while
> `0x07` — identical in all three variants — kept working. That is why the guide
> button and Game Overlay worked while nothing else did. Fixed by emitting
> `20 <flags> <seq> 0f <15 payload>` (19 B) and restoring Apple's repeated `75 08`
> items so the descriptor is genuinely 55 bytes rather than a
> functionally-equivalent 49.
>
> **⚠️ Rumble: games can't drive it, but the pad DOES rumble and we can.** Confirmed
> by hand 2026-07-24 with `debug/rumble_test.py` — GIP `0x09` with a 9-byte payload
> vibrates all four motors over wired USB. What's absent is only the macOS path:
> Apple's `XboxHIDDevice::setReport` is a **blind relay** with no rumble logic, and
> `gamecontrollerd` never sends a packet because no wired Xbox descriptor declares an
> output report for `0x09`. Notably **Apple's Xbox *360* path does accept rumble**
> (report ID 0, 8 bytes), which is the one route to game-driven rumble. Smallest win:
> add `0x09` to our `setReport` whitelist (`RazerWolverineDriver.cpp:444`) — no
> descriptor change, clone intact. **Open first: what stops a running rumble.**
> Detail in `docs/SESSION_2026-07-24.md` §6.1-6.3.
>
> The superseded stronger claim, kept because the reasoning error matters: *"Rumble
> is impossible under this identity"* — it leaned on an SDL comment (*"you can't
> write output reports for wired controllers"*) that describes SDL's behaviour, not
> the hardware. That turned a software gap into an apparent physical law. Apple's
> descriptor declares output reports `0x01` and `0x05` only; GIP rumble is `0x09`
> and has no report ID, so gamecontrollerd never sends one — exactly one
> `setReport` occurs per session (the power-on). `GCDeviceHaptics` exists but has
> no channel behind it. Any fix means giving up byte-exactness.
>
> **⚠️ Never verify input with a `GCController` CLI.** A background non-app process
> reads all-zero elements even when the controller is working perfectly in Safari.
> Several rounds of testing were wasted on this. Use Safari, System Settings →
> Game Controllers, or Steam.
>
> **⚠️ Two distinct deployment failures share one symptom** ("controller present,
> zero `IOUSBHostInterface` nubs"): (a) sysextd ↔ kernelmanagerd `DextRecordTable`
> desync — fix by `systemextensionsctl uninstall` + relaunch the app; (b) a stale
> `IOUserServer` from the previous version still holding the same
> `IOUserServerName` — fix by `sudo kill` of the old `_driverkit` process. Tell
> them apart by checking `ioreg -c IOUserServer | grep -i wolverine`.
>
> Also: **this pad does not enumerate until woken** — press a button after
> plugging in, or you will misdiagnose it as a cable fault.
>
> **✅ Testing complete — the plan's §5 checklist fully passes** (`docs/SESSION_2026-07-24.md` §8):
> **Steam** adopts it as an `Xbox Series X Controller` using SDL's built-in mapping;
> **Hollow Knight plays** with no configuration; the **Share button** drives Steam's
> screenshot path (confirmed 0.4 s after the press); **replug** tears down and
> recovers cleanly twice (~40 ms of driver time); and **two sleep/wake cycles
> recovered with no replug at all.**
>
> **Three previously-open bugs closed as a side effect, none by dedicated work** —
> Jul 5 #1 (sleep/wake needed a replug), #2 (Steam mapping wrong), #3 (Steam fought
> us for the USB device). All were downstream of the pad not being natively adopted.
> Each had a plausible local fix queued (power management, an SDL mapping string, a
> Steam settings toggle) and **all three would have been wasted work.**
>
> Known cosmetic issue: **Steam shows 0% battery.** Expected, not a defect — this pad
> is wired-only and has no battery, and GIP's `0x03` status packet has no report ID in
> Apple's descriptor, so battery state cannot cross the HID boundary. Same structural
> gap as rumble. Accept it; see §8.6.

> **2026-07-24 (superseded within the same session) — dext deployed, one gap left.**
>
> - **The Jul 12 blocker is gone** (SIP off + developer mode); the ad-hoc
>   signature is accepted. A *different* deployment bug was found and fixed: a
>   **sysextd ↔ kernelmanagerd `DextRecordTable` desync** — `systemextensionsctl
>   list` said `[activated enabled]` while kernelmanagerd logged `Will not
>   activate this system extension`. Fingerprint: controller attaches with
>   **zero `IOUSBHostInterface` nubs** (our device personality never runs, so
>   `SetConfiguration` never happens). Fix: `systemextensionsctl uninstall` then
>   relaunch the app; the wedged `terminating for uninstall` state is superseded
>   by the fresh activation request.
> - **Plan §5 steps 2–4 pass, including the gate.** HID node publishes as
>   `0x045E`/`0x0B12`; reports arrive as `20 <flags> <seq> 0e <14 payload>`;
>   `gamecontrollerd` adopts us as **`GCXboxGamepad`** (`productCategory =
>   "Xbox One"`, 35 elements, haptics engine) and writes GIP output reports back.
>   A long-press of the Xbox button **opens the macOS Game Overlay**.
> - Stick-up gives `LY = +32767` — correct Xbox sign convention, obtained for
>   free from the byte-exact clone. Right stick rests at exactly `(0,0)`.
> - **Open questions answered:** §7.2 the report ID *is* included in the
>   `setReport` buffer; §7.3 gamecontrollerd *does* host-ACK guide packets, with
>   bytes identical to our own `gipSendAck`.
> - **⛔ Remaining defect: `gamecontrollerd` decodes report `0x07` but produces no
>   element values from report `0x20`.** So no consumer sees sticks/buttons and
>   Safari's gamepad tester stays empty. Proven by wall-clock correlation (691
>   input reports vs. 0 GC events over 240 s) with the frontmost-app explanation
>   ruled out — Safari held `setActiveApplicationPID` across the presses.
>   Report-size, report-delivery, and focus hypotheses are all eliminated; see the
>   session doc for the live ones (missing `LocationID`/`CountryCode`/
>   `SerialNumber`, GIP announce state, Elite V2 identity).
> - **Next step:** `sudo log config --subsystem com.apple.gamecontroller --mode
>   "level:debug"` (needs root) to get Apple's own reason instead of guessing.

> **2026-07-12 — SIP re-enabled: dext no longer loads (diagnosed, conclusive).**
> Symptom: controller powers on, Steam shows a connect/disconnect cycle.
> Root cause: with SIP back on, kernelmanagerd rejects the ad-hoc-signed dext at
> load — `Authenticating extension failed: Bad code signature` (EAUTH, errno 80)
> at every boot since Jul 10 22:11. The dext never enters IOKit matching and
> never ran a single line of code; `systemextensionsctl list` still says
> `[activated enabled]` but that is sysextd metadata only, decoupled from the
> kernel load. The Steam cycling is Steam's own built-in GIP/libusb driver
> grabbing the unclaimed vendor-class device (open bug #3), not our dext dying.
> Zero crash reports; the recent firmware update is a red herring for this bug.
> Fix is deployment posture, not code: either return to Phase A (SIP off +
> `systemextensionsctl developer on`) or do Phase B properly (Apple Developer
> account, DriverKit provisioning profile, notarization).
>
> **Firmware update note (same day):** controller firmware updated via Synapse
> on Windows (now bcdDevice `0x0036`); new firmware adds a mode toggled by a
> button combo (LED blinks green). **Live-tested on the Mac with a log stream
> (2026-07-12 12:21–12:24) — the combo works and switches the USB identity:**
>
> - **Default/GIP mode:** VID `0x1532` PID `0x0A43`, interfaces `ff/47/d0`
>   (unchanged from before the firmware update — our dext's match is intact).
> - **"Xbox"/PC mode:** re-enumerates as VID `0x1532` **PID `0x0A45`**, a
>   composite device: one HID interface (class 3) + one **`ff/5d/01`
>   interface — Microsoft XUSB/XInput**, i.e. Xbox-360-style PC mode, NOT a
>   Microsoft-VID GIP identity. Apple's `XboxGamepad.dext` still ignores it
>   (wrong VID and wrong protocol), and macOS has no XInput driver at all.
> - The HID interface in PC mode is **keyboard + mouse + consumer + vendor**
>   (report descriptor decoded from IOHIDFamily logs) — Razer's remap/Synapse
>   surface, not a gamepad. That's why macOS popped the Keyboard Setup
>   Assistant and GameController framework registered it as a `GCMouse`.
>   The actual gamepad data lives on the XInput interface, invisible to macOS.
> - **Steam behavior in both modes:** `steam_osx` claims the raw USB device
>   itself (`setConfigurationGated: steam_osx selected configuration 1`) and
>   then aborts endpoint `0x81` reads every ~2.5 s forever, adding/removing a
>   virtual `Mouse-1` in the same rhythm — that loop IS the visible
>   connect/disconnect cycle. Steam's built-in driver cannot complete the init
>   handshake with this controller in either GIP or XInput mode.
>
> **Conclusion: no free native path exists.** Firmware modes give GIP (what
> our dext speaks) or XInput (no macOS driver); neither gets adopted by Apple's
> stack. The dext remains the right architecture; blocked only on signing
> posture (see 2026-07-12 diagnosis above).
>
> **Decision (2026-07-12): run both tracks.** (A) Return to Phase A dev
> posture now (recoveryOS → `csrutil disable` → boot → `systemextensionsctl
> developer on`) to unblock development; (B) in parallel, enroll in the Apple
> Developer Program and request the DriverKit + `com.apple.developer.driverkit.transport.usb`
> entitlements (multi-day lead time), then replace the ad-hoc signature in
> `driver/sign-dev.sh` with the real Team ID, notarize, and re-enable SIP.

> **2026-07-05 — DriverKit dext MVP built and working.** The dext matches the
> controller, speaks GIP, and publishes a HID gamepad (browser-verified
> perfect; Steam detects it, mapping still wrong). Full session detail, fixed
> bugs, open bugs, and next steps: [`docs/DEXT_SESSION_2026-07-05.md`](docs/DEXT_SESSION_2026-07-05.md).
> Sources in `swift/`.
>
> **⚠️ Machine is in Phase A dev posture: SIP DISABLED +
> `systemextensionsctl developer on`.** Restore per Phase B checklist in
> `docs/PLAN_DRIVERKIT_DEXT.md` when development ends.
>
> Correction to §3 below: the audio interface (interface 1) has the **same**
> FF/47/D0 signature as interface 0 — the dext rejects it by interface number
> in code.

## 1. Project goal

Make the **Razer Wolverine V3 Tournament Edition** controller work on a MacBook.
Razer does not support this controller on macOS (no official driver, firmware
updates require Windows). The first milestone — completed — was a **simple
userspace driver that recognizes the controller and tests its input live**.

## 2. Current status: ✅ Milestone 1 complete

A working Python userspace driver lives in `python/`. It finds the controller
on the USB bus, claims it, speaks Microsoft's GIP protocol (the Xbox One/Series
wire protocol) directly, and shows all input live in a terminal UI.
**Verified end-to-end against the real controller** — button presses, D-pad
(incl. diagonals), and stick movement were captured and decoded correctly.

## 3. Hardware & environment facts (all verified live)

| Fact | Value |
|---|---|
| Controller | Razer Wolverine V3 Tournament Edition, wired USB-C |
| USB IDs | VID `0x1532` (Razer), PID `0x0a43` |
| Protocol | GIP — interface class/subclass/protocol `ff/47/d0` |
| Data interface | Interface **0**, interrupt endpoints `0x81` IN / `0x01` OUT, 64-byte packets |
| Audio interface | Interface 1 (GIP audio, isochronous) — untouched so far |
| Host | macOS 26.5.1, Apple Silicon, Homebrew, uv, Command Line Tools only (no Xcode) |
| Claiming | **Works without sudo** — macOS's native driver did NOT capture the device |
| Cable | USB gen 3 cable works fine (controller is a USB 2.0 device) |

## 4. What we did, step by step

1. **Researched compatibility**: Wolverine V3 has no macOS support from Razer;
   Notebookcheck confirmed it doesn't work out of the box. macOS ≥15 added a
   native wired-GIP driver, so we planned for a claiming conflict (didn't happen).
2. **Chose scope & stack** (user decisions): CLI input tester (not a system-wide
   DriverKit extension), Python + pyusb, uv for project management.
3. **Set up environment**: `brew install libusb`; `uv init` + `uv add pyusb
   hidapi pyobjc-framework-GameController` in `python/`.
4. **Wrote `python/gip_discover.py`**: enumerates the USB bus, flags Razer
   devices and GIP/XInput interface signatures, prints endpoints. Running it
   found the controller and its GIP interface immediately.
5. **Wrote `python/wolverine.py`**: the driver/tester with three backends tried
   in order — `usb` (raw GIP via libusb, the real driver), `hid` (hidapi
   fallback), `gc` (Apple GameController framework fallback, guaranteed path if
   the OS ever grabs the device). Includes `--raw` hex-dump mode.
6. **Go/no-go test**: usb backend claimed interface 0 with no sudo and received
   a GIP status heartbeat (`03 20 ...`) — proving reads work.
7. **Live 30s capture with user pressing buttons**: 560 input reports (`0x20`)
   decoded. Confirmed byte layout (see below). Confirmed GIP only sends input
   packets on state *change*, not continuously.
8. **Documented findings** in `python/README.md`.

## 5. Protocol knowledge captured

GIP packet: `[command, flags, sequence, payload_len, ...payload]`.

- **Init that works**: send power-on `05 20 <seq> 01 00` on the OUT endpoint;
  input reports start flowing. (We also send an xpad-style LED-on quirk packet;
  probably unnecessary but harmless.)
- **Input report `0x20`**: this controller sends a 32-byte payload. A real Xbox
  **Series X** pad carries **15** payload bytes (not 14 — that is the Xbox One S and
  Elite V2 shape; getting this backwards was the 2026-07-24 bug). The first 15 follow
  the standard GIP layout:
  - byte 4: bit2 Menu, bit3 View, bit4 A, bit5 B, bit6 X, bit7 Y *(A/B/X/Y verified)*
  - byte 5: bit0-3 D-pad U/D/L/R *(verified incl. diagonals)*, bit4 LB, bit5 RB, bit6 L3, bit7 R3
  - bytes 6-9: LT, RT — uint16 LE, 0..1023 *(verified, dense coverage)*
  - bytes 10-17: LX, LY, RX, RY — int16 LE *(verified, full scale, rests at exactly 0 — no drift)*
  - byte 18 bit0: **Share / screenshot** *(verified; works end-to-end into Steam since v0.2.3)*
  - bytes 19-35: **always zero** *(verified — paddles are NOT here)*
- **Guide button** arrives as a separate 6-byte `0x07` packet.
  > **⚠️ Corrected: it does NOT request an ACK on this firmware** (`bcdDevice=0x0036`).
  > Both captured guide packets have flags `0x20` — `kGIPFlagNeedsAck` (`0x10`) is
  > clear, and **no packet in the entire trace corpus sets it.** Our `gipSendAck` path
  > is therefore unreachable by real traffic (not wrong — just unverifiable except by
  > synthetic input). `gamecontrollerd` *does* host-ACK guide packets, with bytes
  > identical to ours. See `traces/README.md`.
- **`0x03`** = status/heartbeat. Unknown commands are hex-dumped in the TUI.
  **Cadence is not a hardware constant**: silent after two packets when nothing has
  powered the pad on, but exactly **every 20.1 s** once a host consumer
  (`gamecontrollerd`) has. Never treat either as a watchdog threshold. The payload is a
  constant `80 00 00 00` — it carries no varying battery telemetry, and it cannot reach
  macOS anyway (no report ID for `0x03` in Apple's descriptor), which is why Steam
  shows 0% battery.
- ~~Payload bytes 14-31 were all zero during our capture — the M1/M2 paddles were
  either not pressed or map to standard buttons. **Not yet mapped.**~~
  **RESOLVED:** payload byte 14 (= packet byte 18) is **Share**, and **paddles are
  onboard remaps of standard buttons**, configured in Synapse on Windows — they arrive
  as ordinary face-button bits and need no driver work at all. The **profile button
  emits no GIP traffic whatsoever** and is unobservable by any driver. See
  `traces/README.md` (`paddles.gip`, `system-buttons.gip`).

## 6. How to run

```bash
cd python
uv run gip_discover.py        # find the controller on the bus
uv run wolverine.py           # live TUI input tester
uv run wolverine.py --raw     # raw packet hex dump (for reverse-engineering)
uv run wolverine.py --backend gc   # GameController-framework fallback
```

## 7. Follow-ups (decided 2026-07-04 after next-steps debate)

**Decisions made:**

- North-star goal: **play native Mac/Steam games** with the controller, ASAP.
- Constraint: keep the Mac in **Full Security** — no boot-policy changes, no
  SIP changes. Prefer components that are *encapsulated*: own logic, own logs,
  removable in one step, fixable when they break.

**Key discovery** (verified locally): Apple ships a native GIP driver at
`/System/Library/DriverExtensions/XboxGamepad.dext`. Its IOKit personalities
are hardcoded to Microsoft's VID `0x045E` and four PIDs (Xbox 360 `0x028E`,
One S `0x02EA`, Elite V2 `0x0B00`, Series X `0x0B12`). The `XboxSeriesXGamepad`
personality matches the *same interface signature* as the Wolverine
(class `0xFF`, subclass `0x47`) — macOS ignores the controller purely because
of the VID/PID allowlist, not for protocol reasons.

**Rejected: codeless kext personality injection.** A plist-only kext
(`kext/RazerWolverineGIP.kext`, built and kept for reference — never loaded)
that would point the Wolverine's IDs at Apple's `XboxGamepad` user server.
Rejected because it requires booting into Reduced Security, and it fails the
encapsulation bar: no logic of its own, no logs, silently breaks on OS updates,
and its state is smeared across boot policy, `/Library/Extensions`, and the
kernel matching table. Parked, not deleted — it documents the personality format.

**Update 2026-07-05:** the dext (item 3 below) is built and working — see
[`docs/DEXT_SESSION_2026-07-05.md`](docs/DEXT_SESSION_2026-07-05.md). The
current active plan is [`plans/PLAN_STANDARD_IDENTITY.md`](plans/PLAN_STANDARD_IDENTITY.md):
publish the Wolverine as a byte-for-byte clone of the HID surface Apple's
`XboxGamepad.dext` gives a wired Xbox Series X pad (VID `0x045E`/PID `0x0B12`,
GIP-passthrough descriptor), so gamecontrollerd/Steam/browsers adopt it
natively. Implemented on branch `experimental/standard_identity` (v0.2.0).

**Original follow-ups, in order (pre-dext, kept for context):**

1. **Keyboard/mouse mapper** — see [`PLAN_KBM_MAPPER.md`](PLAN_KBM_MAPPER.md).
   Extend the Python driver to post CGEvents. Playable in days, needs only the
   Accessibility permission. Covers kb/m-friendly games while the real path lands.
2. **CoreHID virtual-gamepad daemon** — see
   [`PLAN_COREHID_VIRTUAL_GAMEPAD.md`](PLAN_COREHID_VIRTUAL_GAMEPAD.md).
   A single Swift daemon that reads GIP and publishes a virtual HID gamepad via
   macOS 15+'s CoreHID `HIDVirtualDevice`. The most encapsulated native-Steam
   path. Requires a paid Apple Developer account and the
   `com.apple.developer.hid.virtual.device` entitlement — whose availability is
   unverified, so the plan starts with a feasibility spike.
3. **DriverKit dext (fallback end-game)** — see
   [`PLAN_DRIVERKIT_DEXT.md`](PLAN_DRIVERKIT_DEXT.md). If the CoreHID
   entitlement turns out to be blocked: write our own GIP→HID driver as a
   DriverKit system extension. Fully compatible with Full Security (dexts are
   userspace, approved in System Settings, removed with `systemextensionsctl
   uninstall`). Needs the $99 account, DriverKit + USB transport entitlement
   requests (development requests are routinely granted), full Xcode, and weeks
   of work. The Python code is the protocol reference.
4. ~~**Still-valid smaller items:** map the M1/M2 paddles (payload bytes 14-31
   suspect), rumble output (GIP `0x09`), hot-plug re-attach, battery/status decoding
   from `0x03`.~~ **ALL FOUR ARE NOW SETTLED — nothing here is actionable:**
   - **Paddles** — no work needed. They are onboard remaps of standard buttons
     (Synapse on Windows) and already pass through as face-button bits. Not in the
     extended payload at all.
   - **Rumble** — **partly actionable after all, and now the live thread.** Not
     driveable *by games* under this identity (GIP `0x09` has no report ID in Apple's
     Series X descriptor), but the pad itself rumbles fine over wired GIP — confirmed
     by hand, `debug/rumble_test.py`. We can drive it from our own code without
     breaking the clone. See the top banner and `docs/SESSION_2026-07-24.md` §6.3.
   - **Hot-plug re-attach** — ✅ works, verified twice, plus two sleep/wake cycles.
   - **Battery/status from `0x03`** — **impossible** for the same reason as rumble: no
     report ID for `0x03`. This is why Steam shows 0% battery. Moot regardless, since
     this pad is wired and has no battery.

   Two of the four turned out to be **structurally impossible** rather than merely
   undone, and both for the identical reason. That is the useful generalization: a GIP
   command absent from Apple's four report IDs (`0x01`, `0x05`, `0x07`, `0x20`) cannot
   cross the HID boundary, so no amount of driver work will deliver it.
5. **Parked:** RGB/Chroma control (needs Wireshark captures from a Windows
   machine running Synapse); Karabiner-VirtualHIDDevice route (investigated —
   their dext only implements keyboards and pointing devices, not gamepads).

## 8. Known risks / open questions

- macOS's native GIP driver left the device alone this time, but an OS update
  could change that — the `gc` backend is the guaranteed fallback, and
  `sudo .venv/bin/python wolverine.py --backend usb` is the escape hatch.
- ~~Wolverine paddle behavior may depend on onboard profiles configured via
  Synapse on Windows (paddles might be mirrors of standard buttons by default).~~
  **CONFIRMED exactly as hypothesized (2026-07-24, `traces/paddles.gip`):** of six
  paddles pressed, only two emitted anything and both reported as `b4=0x40` — the **X
  button**. Paddles are onboard remaps; the extended tail stayed zero throughout.
  Consequence: **assigning the other four is a Synapse task on Windows, not an
  openwolverine task.** Which two of M1-M6 are bound to X is still unknown and is of
  documentation-only value.
- Firmware updates still require a Windows PC (Razer tooling).
- **The dext now holds interface 0 exclusively, which blocks every other userspace
  claimant.** That is what stopped Steam's raw driver from fighting us, but it also
  blocks `debug/capture_trace.py` — unload the dext before capturing new traces.
- **Ad-hoc signing means the dext stops loading the moment SIP is re-enabled.** The
  machine is in Phase A dev posture (SIP disabled + `systemextensionsctl developer
  on`). This is the single largest fragility in the current setup: the driver works
  today only because the machine is deliberately insecure. Phase B (Developer ID +
  DriverKit entitlements + notarization) is unstarted.

## 9. References

- [quantus/xbox-one-controller-protocol](https://github.com/quantus/xbox-one-controller-protocol) — GIP packet structure
- [TheNathannator's GIP notes](https://gist.github.com/TheNathannator/c5d3b41a12db739b7ffc3d8d1a87c60a) — commands, ACK format
- [medusalix/xone](https://github.com/medusalix/xone) — Linux GIP driver (init sequences, rumble)
- [golden-narwhal12/xbox-controller-driver-macos](https://github.com/golden-narwhal12/xbox-controller-driver-macos) — libusb GIP on macOS
- [openrazer issue #2364](https://github.com/openrazer/openrazer/issues/2364) — Wolverine V3 PIDs
- [CoreHID framework](https://developer.apple.com/documentation/corehid) / [HIDVirtualDevice](https://developer.apple.com/documentation/corehid/hidvirtualdevice) — virtual gamepad API (macOS 15+)
- [`com.apple.developer.hid.virtual.device` entitlement](https://developer.apple.com/documentation/bundleresources/entitlements/com.apple.developer.hid.virtual.device) — required for CoreHID path; availability unverified ([forum thread](https://developer.apple.com/forums/thread/737230))
- `/System/Library/DriverExtensions/XboxGamepad.dext/Info.plist` — Apple's native GIP driver personalities (local file, worth re-checking after OS updates)
