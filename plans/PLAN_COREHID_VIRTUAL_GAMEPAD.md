# Plan: CoreHID Virtual-Gamepad Daemon (native-Steam path)

*Created 2026-07-04. Companion to `HANDOFF.md` §7 follow-up #2.*

## Goal

Make **native Mac/Steam games see the Wolverine as a real gamepad**, with the
Mac kept in **Full Security**, via the most encapsulated architecture
available: a single userspace Swift daemon that

1. reads GIP from the controller over USB (port of the proven Python code), and
2. publishes a **virtual HID gamepad** using macOS 15+'s CoreHID
   [`HIDVirtualDevice`](https://developer.apple.com/documentation/corehid/hidvirtualdevice),
   which Apple documents explicitly for emulating game controllers.

No kext, no system extension, no system config. If it breaks: read its logs,
restart the process, or delete the app — the Mac is stock again.

Steam and SDL-based games enumerate HID gamepads directly via `IOHIDManager`,
so a virtual HID device with a proper gamepad report descriptor is visible to
them without any driver.

## Prerequisites

- macOS 15+ (host runs 26.x — fine).
- **Paid Apple Developer account ($99/yr)** — entitlements below can't be
  provisioned on a free account.
- Full Xcode (CLT-only setup can't sign/provision apps with restricted
  entitlements comfortably).
- Entitlement **`com.apple.developer.hid.virtual.device`**. ⚠️ *This is the
  project's main risk*: Apple's docs list it, a
  [forum thread](https://developer.apple.com/forums/thread/737230) shows it
  functioning on macOS 13+, but at least one project
  ([Lumen](https://github.com/trollzem/Lumen)) claims it's effectively
  unavailable to normal developers. **Phase 0 exists to answer this before
  investing anything else.** Also note: when present, macOS shows an
  Accessibility permission prompt — expected, accept it.

## Phase 0 — Entitlement feasibility spike (½–1 day) — GO/NO-GO

Smallest possible experiment:

1. Enroll in the Developer Program; check whether
   `com.apple.developer.hid.virtual.device` appears as a capability /
   provisionable entitlement for a macOS app ID (or whether it requires a
   request form like DriverKit's).
2. Write a ~50-line Swift CLI: create a `HIDVirtualDevice` with a canned
   gamepad descriptor, dispatch a constant "button 1 pressed" report in a loop.
3. Sign with Developer ID/development certificate + the entitlement. Run.
   - **If the device appears** in `hidutil list` and a gamepad tester
     (e.g. Steam's controller settings, or a browser Gamepad-API tester
     page) → **GO.** Continue to Phase 1.
   - **If AMFI kills the process or provisioning refuses the entitlement**
     → **NO-GO.** Stop here; pivot to the DriverKit dext (HANDOFF §7 #3 —
     note DriverKit has its *own* virtual-HID entitlement,
     `com.apple.developer.driverkit.family.hid.virtual.device`, requested
     through Apple's system-extension form, which is the documented route).

Record the outcome in `HANDOFF.md` either way.

## Architecture (single process, three parts)

```
┌─────────────────────────── wolverined (Swift, launchd agent) ──┐
│  GIPReader                Translator            VirtualPad     │
│  IOUSBHost: claim iface 0 PadState struct       HIDVirtualDevice│
│  read 0x81, write 0x01 →  GIP → HID report  →   dispatch input  │
│  init, ACKs, hot-plug     (same layout as       reports         │
│                           python parse)                        │
└─────────────────────────────────────────────────────────────────┘
```

- **GIPReader**: port of `python/wolverine.py`'s `UsbBackend` +
  `parse_gip_input()` (`wolverine.py:90`) to Swift using `IOUSBHost`
  (`IOUSBHostDevice`/`IOUSBHostInterface` — userspace, no kernel code).
  Everything needed is already reverse-engineered and verified:
  match VID `0x1532` PID `0x0A43`, claim interface 0, send power-on
  `05 20 <seq> 01 00` on EP `0x01`, read 64-byte packets on EP `0x81`,
  decode `0x20` input reports (layout in HANDOFF §5), ACK `0x07` guide
  packets. Hot-plug via `IOServiceAddMatchingNotification`.
- **VirtualPad**: a `HIDVirtualDevice` with a standard gamepad report
  descriptor — Generic Desktop / Gamepad usage: 15 buttons, hat switch
  (D-pad), X/Y + Rx/Ry (sticks, 16-bit), Z/Rz (triggers). Set vendor/product
  strings to something honest ("OpenWolverine Virtual Gamepad"). Descriptor
  correctness is what makes Steam/SDL auto-recognize the layout — test early,
  iterate.
- **Translator**: trivial once both ends exist; one function from decoded
  GIP state to the HID report bytes.

## Milestones

1. **Phase 0 spike** (above) — GO/NO-GO. ½–1 day.
2. **Descriptor bring-up** (1 day): virtual pad with hardcoded test inputs;
   verify in `hidutil`, a Gamepad-API browser tester, and **Steam's
   controller settings** (the real acceptance test — Steam should show it
   as a generic gamepad and allow binding).
3. **GIP reader port** (2–3 days): Swift `IOUSBHost` port of the Python
   backend, validated by printing the same live state the Python TUI shows.
   (This also directly serves the eventual DriverKit port if we ever go there.)
4. **Wire together** (1 day): translator + end-to-end play test in a real
   Steam game. Measure added latency (should be negligible; log if >2 ms).
5. **Daemonize & polish** (1–2 days): launchd agent plist, hot-plug attach/
   detach, `os_log` logging, simple `wolverinectl` status command or menu-bar
   toggle. Rumble passthrough later if Steam sends FF to HID devices
   (optional; GIP rumble command `0x09` is already documented in HANDOFF §5).

Total: ~1–1.5 weeks if Phase 0 is a GO.

## Risks

- **Entitlement availability** — the whole plan gates on Phase 0 by design.
- **Descriptor recognition**: Steam/SDL may show it as "Generic" with odd
  default bindings; mitigate by mimicking a well-known descriptor layout and
  testing in Phase 2 before the USB work.
- **Exclusive access**: nothing else claims the Wolverine today (verified),
  but if a future macOS grabs it, the reader must detect claim failure and
  log a clear error instead of spinning.
- **Two gamepads visible** if the Python TUI runs simultaneously — fine;
  only one process can claim USB interface 0 at a time anyway.

## Relationship to other work

- `python/` remains the reference implementation and debugging tool.
- The Swift GIP reader (Milestone 3) is reusable as-is for the DriverKit
  fallback, so even a Phase-0 NO-GO only loses the spike effort.
- The kb/m mapper (`PLAN_KBM_MAPPER.md`) stays useful for games with poor
  controller support even after this ships.
