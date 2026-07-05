# Plan: DriverKit Dext (real-driver end-game / CoreHID fallback)

*Created 2026-07-04. Companion to `HANDOFF.md` §7 follow-up #3. Execute if the
CoreHID Phase-0 spike is a NO-GO (`PLAN_COREHID_VIRTUAL_GAMEPAD.md`), or as the
deliberate "real driver" learning project.*

## Goal

A proper macOS driver: a **DriverKit system extension** that matches the
Wolverine on the USB bus, speaks GIP, and presents it to the OS as a standard
HID gamepad — so *every* game and framework (GameController, SDL/Steam,
browsers) sees it natively, with the Mac ending in **Full Security**.

Why this satisfies the encapsulation bar (unlike the rejected kext): a dext is
our own userspace bundle with our own logic and `os_log` output. It cannot
panic the kernel — a crash just restarts it. Install is a System Settings
approval; removal is one command (`systemextensionsctl uninstall`) that
returns the Mac to stock. Encapsulation is a property of the architecture,
not of how the binary is signed — which is what makes the two-phase
structure below possible.

## Two-phase structure

The dext code is **identical** whether it runs unsigned in developer mode or
properly signed with entitlements — signing is packaging, not architecture.
So split the plan by what each phase costs:

**Phase A — build it free (no developer account).** Develop and iterate the
entire dext with the Mac in a temporary dev posture: SIP disabled +
`systemextensionsctl developer on`, which loads unsigned Xcode-built
extensions straight from the build directory. All milestones below run in
this phase. Trade-off accepted knowingly: SIP-off/Permissive Security lowers
protections *machine-wide* (every process, not just our dext) — the driver
stays encapsulated, but the fence around the whole yard is down. This is a
development posture, not an end state.

**Phase B — buy back Full Security ($99, only once Phase A works).** Enroll
in the Developer Program, sign the dext with the development DriverKit
entitlements (auto-granted to paid accounts since Xcode 14 — no request-form
wait for development use), re-enable SIP, return to Full Security. Zero code
changes. Paying only after the driver is proven end-to-end de-risks the $99:
it buys a security posture for a driver we already know works, not a chance
to find out whether we can build one.

### Phase A setup (one-time)

1. Boot into recoveryOS → `csrutil disable` (Apple Silicon: this drops the
   boot policy to Permissive Security).
2. Back in macOS: `systemextensionsctl developer on`.
3. Verify with `systemextensionsctl developer` and `csrutil status`.
4. Record in `HANDOFF.md` that the machine is in dev posture, so the exit
   step (Phase B item 3) isn't forgotten.

If an unsigned dext still fails validation on this macOS version, the
fallback is the `amfi_get_out_of_my_way=1` boot-arg — heavier hammer, try
without it first.

### Phase B checklist

1. Enroll ($99/yr). Add the DriverKit capabilities to the app ID / profile
   (development variants are self-service on paid accounts):
   - `com.apple.developer.driverkit` (base)
   - `com.apple.developer.driverkit.transport.usb` — scoped to
     VID `0x1532` / PID `0x0A43`
   - `com.apple.developer.driverkit.family.hid.device` — required to
     subclass `IOUserHIDDevice`
   - container app: `com.apple.developer.system-extension.install`
2. Sign both targets with the development profile; install via the container
   app from `/Applications` (the real activation flow, not developer mode).
3. Exit dev posture: `systemextensionsctl developer off`, recoveryOS →
   `csrutil enable`, verify Full Security.
4. Re-run milestone 4's acceptance tests under Full Security.

Distribution (Developer ID) approval remains a separate, harder Apple
request we don't need for personal use.

## Prerequisites

- **Full Xcode** (dexts can't be built with Command Line Tools alone).
- Willingness to run the dev machine with SIP disabled for the duration of
  Phase A (see trade-off above). No developer account needed until Phase B.

## Architecture

Two targets in one Xcode project (put it in the existing `swift/` folder;
the dext class itself is C++-flavored DriverKit):

```
WolverineApp.app  (SwiftUI, near-empty container)
 └── activates/deactivates the dext via OSSystemExtensionRequest
     shows status + "uninstall" button

WolverineDriver.dext
 └── RazerWolverineDriver : IOUserHIDDevice
      • personality matches IOUSBHostInterface,
        idVendor 0x1532, idProduct 0x0A43,
        bInterfaceClass 0xFF / bInterfaceSubClass 0x47 / bInterfaceProtocol 0xD0
      • Start(): open provider interface, find interrupt pipes
        (IN 0x81 / OUT 0x01, 64-byte), send GIP power-on `05 20 <seq> 01 00`,
        arm async reads (IOUSBHostPipe::AsyncIO + completion callback)
      • read completion: parse GIP (same layout as python parse_gip_input,
        wolverine.py:90) → build HID input report → handleReport()
      • newReportDescriptor(): standard gamepad descriptor
        (15 buttons, hat, X/Y/Rx/Ry 16-bit, Z/Rz triggers)
      • setReport(): output reports → GIP rumble command 0x09
      • ACK 0x07 guide-button packets per GIP spec (logic already proven
        in Python)
```

All protocol facts needed are verified and documented in `HANDOFF.md` §5;
the Python driver is the executable reference.

## Milestones

All of 0–6 run in **Phase A** (free, dev posture); Phase B is a separate
signing/hardening pass at the end.

0. **Phase A setup** (an hour): recovery boot, `csrutil disable`,
   `systemextensionsctl developer on`, note it in `HANDOFF.md`.
1. **Scaffold** (1 day): Xcode project, app + dext targets, Info.plist
   personality, activation flow. Reference points: Apple's
   *SystemExtensions/DriverKit sample code*, Karabiner-Elements'
   `Karabiner-DriverKit-VirtualHIDDevice` (project layout, activation app),
   and `medusalix/xone` (GIP semantics on Linux).
2. **Attach & lifecycle** (1–2 days): dext loads, matches the plugged-in
   controller, `Start()`/`Stop()` log via `os_log` (view in Console.app).
   This milestone is where load/approval friction gets burned down — budget
   patience, not code.
3. **USB bring-up** (2–3 days): open pipes, send GIP init, hex-log incoming
   packets. Acceptance: the same `03 20` heartbeat and `20`-report flow the
   Python tool sees.
4. **HID surface** (2–3 days): report descriptor + GIP→report translation +
   `handleReport()`. Acceptance: controller appears in `hidutil list`, moves
   in Steam's controller settings, and **GameController framework sees it**
   (`uv run wolverine.py --backend gc` now works *through our own driver* —
   a satisfying full-circle test).
5. **Rumble** (1 day): `setReport()` → GIP `0x09`. Test from Steam.
6. **Polish** (1–2 days): sleep/wake and unplug/replug robustness (DriverKit
   re-matches automatically — verify Stop/Start are clean), paddle bytes if
   mapped by then, README + HANDOFF update.
7. **Phase B** (½ day + enrollment processing): the checklist above —
   enroll, sign, restore Full Security, re-verify.

Total: ~2 weeks of work, all doable before spending anything; the $99
decision comes at the end with a working driver in hand.

## Risks

- **Dev posture window**: the Mac runs with SIP off for the length of
  Phase A. Keep the window short (this plan is ~2 weeks), avoid untrusted
  software during it, and don't skip Phase B item 3 (re-enable). If that's
  unacceptable on this machine, fall back to enrolling first and doing the
  whole plan signed.
- **Unsigned-dext loading regressing across macOS updates**: developer mode
  behavior has shifted between releases; if an OS update breaks it
  mid-project, the `amfi_get_out_of_my_way=1` boot-arg is the fallback, or
  pull Phase B forward.
- **Under-documented API surface**: `IOUserHIDDevice` backed by a USB
  provider is a sparsely documented pattern; expect forum-archaeology.
  Mitigation: the reference projects above, and milestone 3's raw hex
  logging isolates USB problems from HID problems.
- **Iteration friction**: replacing a running dext sometimes wants a reboot
  or `systemextensionsctl reset`; debugging is log-based, not breakpoints.
  Keep the Python tool as the fast protocol playground — change protocol
  logic there first, port second.
- **macOS could someday claim the device itself** (Apple adding the Razer
  VID to `XboxGamepad.dext`): our more-specific personality (VID+PID+class)
  should win matching, but re-check `/System/Library/DriverExtensions/
  XboxGamepad.dext/Info.plist` after OS updates.
- **Interface 0 ownership**: while the dext is active, the Python `usb`
  backend can no longer claim the device — expected; use `--backend gc`.

## Relationship to other work

- If the CoreHID plan already produced a Swift GIP reader, milestones 3–4
  shrink: the parsing/translation code ports across; only the
  DriverKit-specific pipe and lifecycle plumbing is new.
- Rumble (`0x09`) and paddle mapping done in Python first (HANDOFF §7 #4)
  drop straight into milestones 5–6.
- The `c++/` skeleton folder becomes obsolete or absorbs the dext sources
  (DriverKit is C++); decide at scaffold time.
