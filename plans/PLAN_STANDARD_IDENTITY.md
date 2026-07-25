# Plan: Standard identity — publish the Wolverine as an Xbox Series X controller

*Written 2026-07-05. Companion to `docs/DEXT_SESSION_2026-07-05.md` (dext MVP state)
and `HANDOFF.md`. Supersedes the per-consumer fix strategy for bugs 2 and 4 of the
session doc (Steam mapping, GameController adoption).*

## 1. Summary & motivation

The dext MVP publishes a **generic HID gamepad of our own design**. Every remaining
input-side bug is a consequence of that originality: SDL/Steam guess the layout
wrong (bug 2), the GameController framework ignores it (bug 4), and each future
consumer would need its own fix.

This plan replaces the invented identity with a **byte-for-byte clone of the HID
surface that Apple's own `XboxGamepad.dext` publishes for a wired Xbox Series X
pad**. Everything downstream of the HID node then treats the Wolverine exactly like
a real Series X controller:

```
before:  GIP ──(our translation)──> invented generic gamepad ──> every consumer guesses
after:   GIP ──(thin reframe)─────> Apple-identical Xbox HID  ──> gamecontrollerd (GC framework)
                                                                    ├─ Steam / SDL (uses GCController on macOS)
                                                                    ├─ browsers (use GCController on macOS)
                                                                    └─ native Mac games
```

The keystone fact (verified in SDL source, `src/joystick/hidapi/SDL_hidapi_gip.c`):
on macOS SDL **does not** drive wired Xbox pads itself — *"On macOS we get a
shortened version of the real report and you can't write output reports for wired
controllers, so we'll just use the GCController support instead."* So Steam,
browsers, and native games all converge on **GameController framework adoption**,
and GC framework adoption is exactly what cloning Apple's identity buys.

Bonus: the clone makes the dext *simpler*. Apple's format is a thin GIP
passthrough, so our entire GIP→HID translation layer (button reorder, hat lookup,
axis negation) is deleted, not rewritten.

## 2. Reverse-engineering findings (all verified locally, 2026-07-05)

Source: byte-scan of `/System/Library/DriverExtensions/XboxGamepad.dext/XboxGamepad`
(macOS 26.5.1). Class names in the binary: `XboxUSBDevice` (device configurator —
same two-personality architecture we copied), `XboxHIDDevice : IOUserHIDDevice`,
with per-model subclasses `Xbox360Gamepad`, `XboxOneSGamepad`,
`XboxSeriesXGamepad`, `XboxEliteV2Gamepad` (all `XboxWirelessGamepad` variants).

### 2.1 The report descriptor is a GIP passthrough

For the GIP models (One S / Series X / Elite V2) Apple does **not** publish a
classic axes-and-buttons gamepad. It publishes a vendor-opaque descriptor where
**the HID report ID is the GIP command byte and the report body is the rest of the
GIP packet verbatim**. Extracted descriptor (55 bytes, offsets `0x480d4`/`0x48142`
in the binary; One S and Series X share it — the Elite V2 variant at `0x4810b` is
identical except input `0x20` is 18 bytes instead of 17):

```
05 01        Usage Page (Generic Desktop)
09 05        Usage (Game Pad)
A1 01        Collection (Application)
06 00 FF       Usage Page (Vendor 0xFF00)
15 00          Logical Min 0
26 FF 00       Logical Max 255
85 01          Report ID 0x01   09 01  75 08  95 0C  91 02   → Output, 12 bytes (GIP ack)
85 05          Report ID 0x05   09 05         95 04  91 02   → Output,  4 bytes (GIP power)
85 07          Report ID 0x07   09 07         95 05  81 02   → Input,   5 bytes (GIP guide)
85 20          Report ID 0x20   09 20         95 11  81 02   → Input,  17 bytes (GIP input)
C0           End Collection
```

Framing proof — every report size is an exact fit for `[GIP packet] minus [command
byte]`, i.e. `flags, seq, len, payload…`:

| Report | Size | GIP packet | Fit |
|---|---|---|---|
| In `0x20` | 17 | input: 4-byte header + 14-byte payload = 18 | 18 − 1 ✓ |
| In `0x07` | 5 | guide: header + 2-byte payload = 6 | 6 − 1 ✓ |
| Out `0x05` | 4 | power-on `05 20 seq 01 00` = 5 | 5 − 1 ✓ |
| Out `0x01` | 12 | ack (our 13-byte packet) = 13 | 13 − 1 ✓ |

Notes:
- **No output report for rumble** (GIP `0x09`) — consistent with SDL's "can't
  write output reports for wired controllers". How GC framework does Xbox haptics
  on wired pads is an open question (§7).
- Announce `0x02` / heartbeat `0x03` have no report IDs — Apple's dext consumes
  them internally, exactly like ours does. No change needed.
- The binary also contains a classic 212-byte axes/buttons descriptor (offset
  `0x48000`) with an 77-byte vendor output report `0x31` — that one is for
  `Xbox360Gamepad` (pre-GIP protocol). Not our target; kept in appendix §A.

### 2.2 Device identity keys

The HID-device property keys the binary sets: `VendorID`, `ProductID`, `Product`
(presumably copied from the USB device). A real wired Series X pad is VID `0x045E`
PID `0x0B12`, manufacturer string `Microsoft`, product string `Controller`.

`gamecontrollerd` resolves controllers against an OTA-updated database
(`/System/Library/AssetsV2/com_apple_MobileAsset_GameController_DB1/…`) **keyed by
decimal VID/PID directory names** (e.g. `GameControllers-SDL.bundle/Personalities/
v5426/p2563/Razer_Wildcat`). Findings:

- Razer VID 5426 (`0x1532`) has entries, but **no `p2627` (`0x0A43`)** — the
  Wolverine V3 TE is unknown to the database. A generic descriptor will never get
  first-class GC treatment under our real IDs.
- A custom personality exists for the **Wolverine V2 Pro** (element-predicate
  based, `GameControllers-Custom.bundle/Personalities/Razer/WolverineV2Pro/`) —
  precedent that Razer pads get bespoke entries, but we can't ship DB entries.
- Xbox GIP pads are handled natively by gamecontrollerd (Xbox haptic capability
  graphs ship in `GameController.framework/Resources/`), keyed — as far as we can
  tell — by VID/PID + the passthrough report format. **Cloning the VID/PID is
  therefore mandatory for this plan**, not optional; the descriptor alone won't
  trigger the Xbox profile.

Spoofing scope: the Microsoft IDs appear only on our *virtual HID node* on this
machine — the USB device underneath keeps its real Razer IDs, and the dext still
matches on `0x1532/0x0A43`. This is the same approach Linux's `xone` driver uses.

## 3. Target specification

### 3.1 Published HID device (the clone)

| Property | Value | Rationale |
|---|---|---|
| Report descriptor | 55-byte passthrough above (`95 11` variant) | Series X / One S format |
| `VendorID` | `0x045E` | Microsoft — required for GC profile match |
| `ProductID` | `0x0B12` | Xbox Series X wired |
| `Product` | `"Controller"` | Real pad's USB product string |
| `Manufacturer` | `"Microsoft"` | Real pad's USB manufacturer string |
| `Transport` | `"USB"` | unchanged |
| `VersionNumber` | `0x0511` | plausible firmware bcd; verify GC doesn't gate on it |
| `PrimaryUsagePage` / `PrimaryUsage` | `0x01` / `0x05` | unchanged (Game Pad) |

Keep one extra marker property (e.g. `OpenWolverine: 1`) so `hidutil`/`ioreg` can
still tell our node from a real pad. Extra keys shouldn't affect matching; drop it
if GC adoption fails and we're bisecting differences.

### 3.2 Report translation (now a reframe, not a translation)

**Input `0x20`** — Wolverine sends 36-byte packets (4-byte header + 32-byte
extended payload). Forward the standard prefix, rewriting the length byte:

```
HID report[18] = { 0x20, gip[1] /*flags*/, gip[2] /*seq*/, 0x0E /*len: 14, not 0x20*/,
                   gip[4..17] /*first 14 payload bytes*/ }
```

Payload bytes 14–31 (suspected paddles) are dropped — same information a real
Series X pad doesn't have. Paddle support later = Elite V2 identity experiment (§8).

**Input `0x07`** (guide) — forward verbatim minus command byte:
`{ 0x07, gip[1], gip[2], gip[3], gip[4], gip[5] }` (6 bytes). The guide-latch into
the input report is deleted — consumers track guide state from `0x07` themselves,
as they do for real pads.

**Output `0x01` / `0x05`** from the host — reconstruct the GIP packet by
prepending the report ID and send it out the OUT pipe through the existing
serialized write queue. Per SDL, userspace can't reach these on real pads, but
gamecontrollerd itself might; handle them, never trust their `len` byte beyond the
report size.

**Unchanged:** GIP init burst, device-side ACK logic, announce-triggered re-init,
heartbeat handling, all USB plumbing, both Info.plist personalities (still match
Razer `0x1532/0x0A43` on the bus).

## 4. Code changes

### 4.1 `driver/WolverineDriver/HIDReportDescriptor.h` — replace descriptor

```c
// Byte-for-byte clone of the descriptor Apple's XboxGamepad.dext publishes for
// XboxSeriesXGamepad / XboxOneSGamepad (extracted from the binary, macOS 26.5.1,
// offset 0x480d4). Report ID = GIP command byte; body = rest of the GIP packet.
static const uint8_t kWolverineReportDescriptor[] = {
    0x05, 0x01,        // Usage Page (Generic Desktop)
    0x09, 0x05,        // Usage (Game Pad)
    0xA1, 0x01,        // Collection (Application)
    0x06, 0x00, 0xFF,  //   Usage Page (Vendor 0xFF00)
    0x15, 0x00,        //   Logical Minimum (0)
    0x26, 0xFF, 0x00,  //   Logical Maximum (255)
    0x85, 0x01,        //   Report ID (0x01 — GIP ack, host→device)
    0x09, 0x01,        //   Usage (0x01)
    0x75, 0x08,        //   Report Size (8)
    0x95, 0x0C,        //   Report Count (12)
    0x91, 0x02,        //   Output (Data,Var,Abs)
    0x85, 0x05,        //   Report ID (0x05 — GIP power, host→device)
    0x09, 0x05,        //   Usage (0x05)
    0x95, 0x04,        //   Report Count (4)
    0x91, 0x02,        //   Output (Data,Var,Abs)
    0x85, 0x07,        //   Report ID (0x07 — GIP guide, device→host)
    0x09, 0x07,        //   Usage (0x07)
    0x95, 0x05,        //   Report Count (5)
    0x81, 0x02,        //   Input (Data,Var,Abs)
    0x85, 0x20,        //   Report ID (0x20 — GIP input, device→host)
    0x09, 0x20,        //   Usage (0x20)
    0x95, 0x11,        //   Report Count (17)
    0x81, 0x02,        //   Input (Data,Var,Abs)
    0xC0               // End Collection
};
```

### 4.2 `driver/WolverineDriver/GIP.h` — delete the translation layer

Remove `WolverineHIDReport`, `kBtn*`, `kGIPHatLookup`, `gip_s16le`, `gip_u16le`,
`gip_negate_axis`, `gip_translate_input`. Keep the command/flag enums and
`kGIPMaxPacket`. (Git history preserves the old translation if the fallback
identity is ever needed.)

### 4.3 `driver/WolverineDriver/RazerWolverineDriver.cpp`

**`newDeviceDescription()`** — new identity per §3.1:

```c
struct { const char *key; uint32_t value; } numbers[] = {
    { "VendorID",         0x045E },
    { "ProductID",        0x0B12 },
    { "VersionNumber",    0x0511 },
    { "PrimaryUsagePage", 0x01 },
    { "PrimaryUsage",     0x05 },
    { "OpenWolverine",    1 },
};
struct { const char *key; const char *value; } strings[] = {
    { "Transport",    "USB" },
    { "Manufacturer", "Microsoft" },
    { "Product",      "Controller" },
};
```

**IVars** — delete `guideDown` and `report`; report buffer stays (size it
`kGIPMaxPacket` for headroom).

**`ReadComplete`** — replace the translate/latch branches with reframing:

```c
if (cmd == kGIPCmdInput && actualByteCount >= 18) {
    ivars->reportData[0] = kGIPCmdInput;
    ivars->reportData[1] = data[1];
    ivars->reportData[2] = data[2];
    ivars->reportData[3] = 0x0E;                 // standard 14-byte payload length
    memcpy(ivars->reportData + 4, data + 4, 14);
    postReport(this, ivars, completionTimestamp, 18);
} else if (cmd == kGIPCmdGuide && actualByteCount >= 6) {
    memcpy(ivars->reportData, data, 6);          // 0x07 packet forwarded verbatim
    postReport(this, ivars, completionTimestamp, 6);
}
```

(`postReport` gains a length parameter; ACK-if-requested stays *before* dispatch,
announce/heartbeat branches unchanged.)

**Host→device output (`SetReport`)** — new override. Declare in
`RazerWolverineDriver.iig` (verify exact signature against the SDK's
`HIDDriverKit/IOHIDDevice.iig`; DriverKit delivers output reports here):

```c
virtual kern_return_t SetReport(IOMemoryDescriptor *report,
                                IOHIDReportType reportType,
                                IOOptionBits options,
                                uint32_t completionTimeout,
                                OSAction *action) override;
```

Implementation: map the descriptor, accept only `kIOHIDReportTypeOutput` with
first byte `0x01` (12+1 bytes) or `0x05` (4+1 bytes) — the buffer *should*
include the report ID byte for numbered reports, but verify empirically and
handle both conventions — then `gipQueueWrite` the bytes as-is (report ID is
already the GIP command byte). Log every call: this is also our probe for how
GC framework attempts rumble/power. ⚠️ Possible double-ACK: we ACK guide packets
in-dext *and* the host may send report `0x01` acks. Keep ours (the controller
needs it even with no HID consumer attached); log if host acks arrive and revisit.

### 4.4 Version bump & housekeeping

- `CFBundleShortVersionString` → `0.2.0`, `CFBundleVersion` → `7` (both, as always).
- Update `HANDOFF.md` §7 and the session doc's next-steps to point here.

## 5. Step-by-step execution

1. **Code changes** (§4). Build via the existing loop (`plutil` version bump →
   `xcodebuild` → `sign-dev.sh` → `systemextensionsctl uninstall` → open app →
   approve). Controller unplugged during the swap.
2. **HID publication check:** `hidutil list | grep -i 045e` → expect a row with
   VID `0x045E` PID `0x0B12`, usage page 1 usage 5. `ioreg` shows our
   `AppleUserHIDDevice` node (same class a real pad gets — both dexts subclass
   `IOUserHIDDevice`).
3. **Byte-level check** (adapt the hidapi snippet from the session doc, open
   `0x045E/0x0B12`): reports must arrive as
   `20 <flags> <seq> 0e <14 payload bytes>` mirrored from the raw GIP log lines.
4. **The gate — GameController adoption:** `cd python && uv run wolverine.py
   --backend gc`. Success = controller appears in `GCController.controllers()`
   with an Xbox extended-gamepad profile and every physical control reads
   correctly (A/B/X/Y naming, dpad, triggers analog 0..1, guide/menu/view).
   *This single test decides the plan* — if it passes, bugs 2 and 4 collapse.
5. **Browser check:** hardwaretester.com/gamepad in Safari and Chrome — expect a
   standard-mapped Xbox pad with no manual configuration.
6. **Steam:** delete the old manual controller config first. Expect "Xbox Series X
   Controller" with correct glyphs out of the box. If the replug fight (bug 3)
   persists, toggle Steam Settings → Controller → Xbox controller support off —
   that fight is at the *USB* layer (Steam's libusb GIP driver knows Razer's real
   VID/PID) and is unaffected by this plan either way.
7. **Rumble probe:** trigger haptics from any GC-framework client (a Steam
   controller test or a 10-line Swift `GCDeviceHaptics` script) and watch our
   `SetReport` logs (`/usr/bin/log stream …` — remember the `log` alias shadow).
   Whatever arrives (or doesn't) resolves open question §7.1.
8. **Regressions:** replug recovery, unplug teardown, sleep/wake (bug 1 —
   expected still broken, unrelated), Spotify's harmless user client still there.

## 6. Risks & fallbacks

| Risk | Signal | Mitigation / fallback |
|---|---|---|
| gamecontrollerd matches on more than VID/PID + descriptor (provider chain, entitlement, metadata query we can't answer) | Step 5.4 fails: HID node correct but `GCController.controllers()` stays empty | Diff our `ioreg -l` node against Apple's expectations key-by-key (Product/Version/link speed etc.); try `gamecontrollerd` log stream (`/usr/bin/log stream --predicate 'process == "gamecontrollerd"'`) to see the rejection reason |
| GC adopts but layout/haptics half-broken because gamecontrollerd sends GIP queries (`0x04` identify) we don't emulate | Wrong names/capabilities in GC profile | Log unknown `SetReport`/GetReport traffic; emulate the specific request-response if small |
| Fake MS VID/PID confuses *other* software (SDL HIDAPI enumeration, controller remappers) | Misbehavior in non-GC apps | SDL's GIP driver explicitly stands down on macOS (verified in source); anything else: the marker property + fallback identity |
| macOS update changes Apple's format | Breakage after OS update | Descriptor extraction is now a documented one-liner (appendix §A); re-diff after updates |
| Everything fails | — | Fallback B: keep Razer IDs + generic descriptor, ship an SDL mapping for Steam (old bug-2 plan) and accept no GC support. Fallback C: investigate a `GameControllers-Custom.bundle`-style personality — matching mechanism unknown and likely not user-extensible (SIP-protected path), so this is last. |

## 7. Open questions (answered by execution)

1. **Wired rumble channel.** No `0x09` output report exists, yet GC ships Xbox
   haptic graphs. Either gamecontrollerd reaches Apple's dext by private user
   client (we can't replicate → no rumble via GC, revisit GIP-native rumble
   later), or it uses reports we'll observe in step 5.7.
2. **SetReport buffer convention** — report ID included in buffer or not (§4.3).
3. **Does gamecontrollerd host-ACK guide packets** via output `0x01`? (Double-ACK
   watch, §4.3.)
4. **`VersionNumber` sensitivity** — whether GC gates features on firmware bcd.

## 8. Future work unlocked by this identity

- **Paddles (M1–M4):** switch identity to Elite V2 (PID `0x0B00`, descriptor
  variant `95 12` — 18-byte input report, one extra payload byte) and map the
  Wolverine's extended payload bytes into it. Would surface paddles in GC/Steam
  as real Elite paddles. Requires first decoding where the Wolverine reports
  paddles (raw-capture diff, still open from HANDOFF §7.4).
- **Rumble:** per §7.1 outcome — either via observed GC traffic or GIP `0x09`
  triggered by our own config app.

## Appendix A — extraction recipe & other artifacts

> **⚠️ CORRECTED 2026-07-24 — the original recipe below mislabelled the
> descriptors, and the project shipped the wrong one for two weeks.** Pattern
> matching finds the descriptors but cannot say which model each belongs to; this
> plan guessed, and guessed wrong. Use the **symbol table** instead — the dext
> names them:
>
> | Symbol | arm64e slice | file offset | report `0x20` |
> |---|---|---|---|
> | `Xbox360HIDGamepadDeviceDescriptor` | `0x18000` | `0x48000` | classic 212 B |
> | `XboxOneSGamepadUSBHIDDeviceDescriptor` | `0x180d4` | `0x480d4` | `95 11` → 18 B |
> | `XboxSeriesXGamepadUSBHIDDeviceDescriptor` | `0x1810b` | `0x4810b` | **`95 12` → 19 B** |
> | `XboxEliteV2GamepadUSBHIDDeviceDescriptor` | `0x18142` | `0x48142` | `95 11` → 18 B |
>
> ```bash
> nm -arch arm64e /System/Library/DriverExtensions/XboxGamepad.dext/XboxGamepad \
>   | grep DeviceDescriptor
> lipo -detailed_info /System/Library/DriverExtensions/XboxGamepad.dext/XboxGamepad
> # arm64e slice offset = 196608 = 0x30000; file offset = slice-relative + 0x30000.
> # The three GIP descriptors are contiguous, exactly 55 bytes apart, no padding.
> ```
>
> **So Series X is the `95 12` variant, not Elite V2.** §2.1 and §3.1 below say the
> opposite. Publishing `95 11` under PID `0x0B12` made gamecontrollerd adopt us as
> a `GCXboxGamepad` and then discard every `0x20` input report — see
> [`../docs/SESSION_2026-07-24.md`](../docs/SESSION_2026-07-24.md).
>
> Two further corrections to §2.1/§4.1:
> - Apple repeats `75 08` in **every** report block. §4.1's code emitted it once
>   (legal — it is a global item), making our descriptor 49 bytes vs Apple's 55, so
>   it was never a byte-exact clone despite the plan's claim.
> - §3.2's "payload bytes 14–31 are dropped — same information a real Series X pad
>   doesn't have" is wrong. A real Series X carries **15** payload bytes, and
>   payload byte 14 is Share. Share is expressible after all.

```bash
# All descriptors live in plain sight in Apple's dext binary:
python3 - <<'EOF'
import re
data = open('/System/Library/DriverExtensions/XboxGamepad.dext/XboxGamepad','rb').read()
for m in re.finditer(re.escape(bytes.fromhex('05010905a101')), data):
    print(hex(m.start()))
EOF
# macOS 26.5.1 offsets (two arch slices): 0x1c000/0x48000 = Xbox 360 classic
# descriptor (212 B, axes/buttons + 77-byte vendor output 0x31);
# 0x480d4 & 0x48142 = One S / Series X GIP passthrough (input 0x20 = 17 B);
# 0x4810b = Elite V2 variant (input 0x20 = 18 B).
#   ^^^ WRONG — see the corrected table above.
```

GameController DB (OTA asset, useful for future personality archaeology):
`/System/Library/AssetsV2/com_apple_MobileAsset_GameController_DB1/*.asset/AssetData/`
— `GameControllers-SDL.bundle/Personalities/v<decimal VID>/p<decimal PID>/…` and
`GameControllers-Custom.bundle/Personalities/<Vendor>/<Model>/…` (element-predicate
plists; Wolverine V2 Pro present, V3 TE absent).
