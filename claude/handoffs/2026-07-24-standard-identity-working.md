# Session: Standard identity working — controller works natively on macOS
> 2026-07-24 · branch: `experimental/standard_identity` · last commit: `ea92777: traces and skills`
> Version at handoff: **0.2.3/10** (uncommitted)

## Goal of this session

SIP had been re-disabled, unblocking the Jul 12 signing problem. The task was to
continue development: get the dext loading again and execute the
[`plans/PLAN_STANDARD_IDENTITY.md`](../../plans/PLAN_STANDARD_IDENTITY.md) §5
verification checklist (steps 2–8), which had never been run.

## What was done

1. **Root-caused and fixed the dext not loading** — a **sysextd ↔ kernelmanagerd
   `DextRecordTable` desync**, not code signing. `systemextensionsctl list` said
   `[activated enabled]` while kernelmanagerd logged `Will not activate this
   system extension`. Fix: `systemextensionsctl uninstall` + relaunch the app.
   — [VERIFIED: dext processes spawned under a new staging UUID; full IOKit chain
   `IOUSBHostDevice → RazerWolverineUSBDevice → RazerWolverineDriver` appeared]

2. **Executed plan §5 steps 2, 3, 4** — HID node publishes as `0x045E`/`0x0B12`
   usage 1/5; reports framed correctly; `gamecontrollerd` adopts us as
   `GCXboxGamepad` (`productCategory="Xbox One"`, 35 elements).
   — [VERIFIED: `hidutil list`, `ioreg`, `debug/hid_verify.py`, and a
   `GCController` probe]

3. **Found and fixed the bug blocking all input** — the project published the
   **wrong Series X report descriptor**
   (`driver/WolverineDriver/HIDReportDescriptor.h`,
   `driver/WolverineDriver/RazerWolverineDriver.cpp:499-521`). Two edits: report
   `0x20` count `0x11` → `0x12` with a 19-byte report
   (`20 <flags> <seq> 0f <15 payload>`), and restored Apple's repeated `75 08`
   items so the descriptor is genuinely 55 bytes (it had been 49).
   — [**VERIFIED: Safari's gamepad tester at hardwaretester.com/gamepad shows all
   buttons/sticks/triggers working correctly, no manual configuration**, reported
   by the user ~20:05]

4. **Version bump 0.2.3/10** (both `Info.plist` files), rebuilt, ad-hoc signed,
   redeployed. — [VERIFIED: `xcodebuild` → `** BUILD SUCCEEDED **`;
   `systemextensionsctl list` shows `0.2.3/10 [activated enabled]`; published
   `ReportDescriptor` in `ioreg` is the expected 55 bytes and
   `MaxInputReportSize = 19`]

5. **Answered three plan open questions** — §7.1 (rumble: impossible, see below),
   §7.2 (report ID *is* included in the `setReport` buffer), §7.3 (gamecontrollerd
   *does* host-ACK guide packets, with bytes identical to our own `gipSendAck`).
   — [VERIFIED from dext `os_log` output]

6. **Documentation** — new [`docs/SESSION_2026-07-24.md`](../../docs/SESSION_2026-07-24.md)
   (full detail, evidence, gotchas); `HANDOFF.md` updated (it was from Jul 12 and
   materially wrong); `plans/PLAN_STANDARD_IDENTITY.md` appendix A corrected with
   the symbol-based extraction recipe. — [WRITTEN]

### The descriptor bug, in one paragraph (the key insight of the session)

`PLAN_STANDARD_IDENTITY.md` located Apple's four report descriptors by searching
`XboxGamepad.dext` for the byte pattern `05 01 09 05 a1 01` and then **guessed**
which controller each belonged to, recording "One S / Series X share `95 11`; the
`95 12` variant is Elite V2". The symbol table says the opposite:

```
nm -arch arm64e /System/Library/DriverExtensions/XboxGamepad.dext/XboxGamepad | grep DeviceDescriptor
# arm64e slice offset = 196608 = 0x30000 (lipo -detailed_info); file offset = slice-rel + 0x30000
#   XboxOneSGamepadUSBHIDDeviceDescriptor     0x180d4 -> 0x480d4   95 11 -> 18 B
#   XboxSeriesXGamepadUSBHIDDeviceDescriptor  0x1810b -> 0x4810b   95 12 -> 19 B   <-- Series X
#   XboxEliteV2GamepadUSBHIDDeviceDescriptor  0x18142 -> 0x48142   95 11 -> 18 B
```

The three sit contiguously, exactly 55 bytes apart, so the mapping is arithmetic.
We were advertising PID `0x0B12` (Series X) while emitting One S's report shape, so
gamecontrollerd's Series X decoder discarded **every** `0x20` input report. Report
`0x07` is byte-identical across all three variants, which is precisely why the
guide button (and the macOS Game Overlay long-press) worked while nothing else did.

## Current state

- **Repo state: uncommitted.** Modified: `HANDOFF.md`,
  `driver/WolverineApp/Info.plist`, `driver/WolverineDriver/HIDReportDescriptor.h`,
  `driver/WolverineDriver/Info.plist`,
  `driver/WolverineDriver/RazerWolverineDriver.cpp`,
  `plans/PLAN_STANDARD_IDENTITY.md`. Untracked: `docs/SESSION_2026-07-24.md`,
  `claude/handoffs/` (this file).
- **Tests:** no test suite exists in this project. Verification is manual +
  `debug/` scripts + the `traces/` corpus.
- **Build:** `cd driver && xcodebuild -project OpenWolverine.xcodeproj -scheme
  WolverineApp -configuration Debug CODE_SIGNING_ALLOWED=NO build` → **BUILD
  SUCCEEDED** (run at handoff time).
- **Live system at handoff:** dext `0.2.3/10 [activated enabled]`, dext processes
  running, HID node present (`0x45e 0xb12 … RazerWolverineDriver`), controller on
  the bus (`idProduct = 2627`), **SIP disabled**, `systemextensionsctl developer`
  **on**.

## What doesn't work

- **Rumble / vibration — does not work, and is structurally impossible under this
  identity.** Apple's Series X descriptor declares only output reports `0x01`
  (GIP ack, 13 B) and `0x05` (GIP power, 5 B). **GIP rumble is command `0x09` and
  has no report ID**, so gamecontrollerd cannot express it. Proof: across the
  whole v0.2.3 session there is exactly **one** `setReport` call —
  `setReport type=1 id=0x05 len=5 data=05 20 01 01 00` (the power-on) — and
  **nothing at all** during Safari's vibration test. `GCDeviceHaptics` is non-nil
  but has no channel behind it. Likely true of real wired Xbox pads too; Apple's
  haptic graphs are probably for Bluetooth.
- **Steam: never tested this session** (plan §6).
- **Share / screenshot button: not confirmed.** It *should* now work — the 15-byte
  payload includes packet byte 18 where `traces/README.md` located Share, and
  `Button Share` is in the `GCXboxGamepad` element list. Untested by a press.
- **Replug / sleep-wake regressions: not tested** (plan §8). Sleep/wake was already
  a known-broken bug (#1) from the Jul 5 session.
- `sudo log config --subsystem com.apple.gamecontroller --mode "level:debug"` never
  took effect — `log config` requires root and the attempt failed with
  `sudo: a terminal is required to read the password`. Apple's per-report decode
  reasoning was never obtained (turned out to be unnecessary).

## Dead ends (don't repeat these)

- **⚠️ Do NOT verify controller input with a `GCController` CLI script.** A
  background, non-app process (`uv run python …`) reads **all-zero elements even
  when the controller works perfectly in Safari** — confirmed after the fix.
  `gamecontrollerd` does not deliver input to it. This consumed several rounds of
  the user manually pressing buttons and produced misleading "0 events over 240 s"
  results that looked like hard evidence. **Always verify in a real frontmost
  consumer:** Safari, System Settings → Game Controllers, or Steam.
- **`MaxInputReportSize` / report-size-mismatch hypothesis: disproven.** The node
  correctly advertised `MaxInputReportSize = 18` (now 19) and IOHIDFamily derives
  it, plus `ReportInterval`, automatically. Don't re-investigate.
- **"Missing HID properties" was a red herring** for this bug. Apple sets
  `LocationID`/`CountryCode`/`SerialNumber` and we don't (ours reads
  `LocationID = 0x0`), but input works anyway. Still a divergence, just not a
  functional one — deprioritize.
- **Frontmost-app gating as an explanation for the pre-fix failure: eliminated.**
  Safari (PID 6511) held `setActiveApplicationPID` across the user's presses at
  19:38:19–21 and still showed nothing. The pre-fix bug was real; the post-fix CLI
  zeros are the instrument problem above. Both were true, which made diagnosis
  confusing.
- **Never pipe a live capture through `head -N`** — it closes the pipe and kills
  the reader mid-session (cost us the LT/RT analog trigger data in
  `hid_verify.py`).
- `n=$(grep -c … || echo 0)` yields **two** lines because `grep -c` exits 1 on zero
  matches, breaking every subsequent integer comparison. Cost one wasted test run.
- Test harnesses must not assume the human reacts inside a window they're told
  about in the same message. Two runs produced false negatives; one had literally
  **0** input reports. Log wall-clock on both sides, correlate afterwards, and emit
  liveness heartbeats.

## Next steps

1. **Test Steam** (plan §6) — the north-star goal ("play native Mac/Steam games").
   Delete any old manual controller config for this pad in Steam first, then check
   it appears as an Xbox controller with correct glyphs. Expect it to work, since
   Steam uses `GCController` on macOS (SDL explicitly stands down for wired Xbox
   pads — see plan §1) and Safari already works. If Steam fights at the USB layer
   (known bug #3: `steam_osx` claims the raw device and aborts endpoint reads every
   ~2.5 s), try Steam Settings → Controller → disable Xbox controller support.
2. **Confirm the Share button** — press the screenshot button and check for
   `Button Share` in a frontmost consumer. If it registers, update
   `traces/README.md`, whose conclusion *"the dext discarding packet byte 18 is
   faithful to the standard identity, not a defect"* is now **wrong** (it was based
   on the mislabelled 14-byte payload; a real Series X carries 15).
3. **Commit the work.** Six modified files + `docs/SESSION_2026-07-24.md` + this
   handoff. Suggested message: `standard identity: fix Series X descriptor variant
   (95 12, 19-byte report)`.
4. **Regression pass** (plan §8): replug recovery, unplug teardown, sleep/wake.
5. **Decide on rumble** (needs user input — see below).
6. **Eventually restore SIP** — the machine is in Phase A dev posture. Phase B
   checklist is in `plans/PLAN_DRIVERKIT_DEXT.md`. Note the dext is ad-hoc signed,
   so it will **stop loading** the moment SIP is re-enabled (that was the Jul 12
   blocker). Don't re-enable SIP until either development is finished or a real
   Developer ID + DriverKit entitlements are in place.

## Resume command

```bash
cd /Users/manuelvelazco/Personal/openwolverine && git status
csrutil status && systemextensionsctl list          # expect: disabled + 0.2.3/10 activated enabled
hidutil list | grep -i 0xb12                        # expect the spoofed Xbox node
# plug in the controller, then PRESS A BUTTON — this pad does not enumerate until woken
ioreg -r -c IOUSBHostDevice -w0 | grep idProduct    # expect 2627
# watch the driver (note: `log` is aliased in this zsh — always use /usr/bin/log):
/usr/bin/log stream --info --debug --style compact --predicate 'eventMessage BEGINSWITH "openwolverine:"'
```

Rebuild + redeploy loop:

```bash
cd driver
plutil -replace CFBundleShortVersionString -string "0.2.4" WolverineDriver/Info.plist   # bump BOTH plists
xcodebuild -project OpenWolverine.xcodeproj -scheme WolverineApp -configuration Debug CODE_SIGNING_ALLOWED=NO build
./sign-dev.sh
systemextensionsctl uninstall - com.openwolverine.WolverineApp.WolverineDriver
open ~/Library/Developer/Xcode/DerivedData/OpenWolverine-*/Build/Products/Debug/WolverineApp.app
# then: sudo kill <old _driverkit pid>   (see gotcha below), unplug/replug, press a button
```

### Two deployment gotchas that share one symptom

Symptom for both: **controller present on the bus but zero `IOUSBHostInterface`
nubs** (our device personality never runs, so `SetConfiguration(1, true)` never
happens, so no interfaces exist for the HID personality to match).

- **(a) `DextRecordTable` desync** — kernelmanagerd logs `Will not activate this
  system extension`. Fix: `systemextensionsctl uninstall` + relaunch the app. The
  uninstall wedges at `terminating for uninstall but still running`; **do not wait
  for it**, submit the fresh activation anyway and it supersedes.
- **(b) Stale `IOUserServer`** — the previous version's process is still alive as
  user `_driverkit` holding the same `IOUserServerName`, so IOKit refuses to start
  the new one. Check with `ioreg -c IOUserServer | grep -i wolverine`. Fix:
  `sudo kill <pid>` of the old `_driverkit` process. This also clears wedged
  `terminating for uninstall` entries from `systemextensionsctl list`.

## Open questions / decisions pending

1. **Rumble — accept losing it, or give up byte-exactness?** The clone buys
   automatic input support from every consumer and costs rumble. Options: (a) drive
   GIP `0x09` from our own app via a user client — works for our software, but not
   for games using `GCDeviceHaptics`; (b) add a vendor output report — breaks
   byte-exactness and gamecontrollerd still wouldn't use it; (c) accept no rumble.
   Recommendation: accept (c) for now, revisit after Steam is confirmed.
2. **Commit + branch strategy** — work sits uncommitted on
   `experimental/standard_identity`. Merge to `main` once Steam is verified?
3. **Elite V2 identity for paddles** — plan §8 proposed switching to PID `0x0B00`
   to expose paddles. Now known to be **the same `95 11` 18-byte shape as One S**,
   *smaller* than Series X's, so it would gain nothing for paddles. Also moot:
   `traces/paddles.gip` proved paddles are onboard remaps of standard buttons
   (configured in Synapse on Windows) and need no driver work. **This §8 item
   should probably be struck.**
4. **`LocationID = 0x0`** on our HID node vs a real device's topology-derived
   value. Harmless so far — worth setting for fidelity, or leave it?
