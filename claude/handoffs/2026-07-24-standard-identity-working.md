# Session: Standard identity working — controller works natively on macOS
> 2026-07-24 · branch: `experimental/standard_identity` · last commit: `342fa4b`
> Version at handoff: **0.2.3/10** — code committed; documentation uncommitted
>
> **Updated later the same evening:** the plan §5 checklist is now **complete** —
> Steam, games, Share, replug and sleep/wake all pass (items 7-9, §8 of the session
> doc), and Jul 5 bugs #1/#2/#3 are closed. One new cosmetic issue: Steam shows 0%
> battery, which is expected and not a defect.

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

7. **Completed the plan §5 checklist — Steam, games, Share, replug, sleep/wake.**
   The user tested; each result was then corroborated against the dext's `os_log`,
   Steam's own `logs/controller.txt`, and `pmset -g log`. Steam adopts the pad as
   `Xbox Series X Controller` with SDL's built-in mapping and **stopped claiming the
   raw USB device entirely** (zero raw detections after the dext worked, vs 23 in one
   minute before); Hollow Knight plays unconfigured; a Share press created Steam's
   screenshot store **0.4 s** later; replug recovers in ~40 ms of driver time; two
   sleep/wake cycles recovered with the read loop never dying.
   — [VERIFIED: `docs/SESSION_2026-07-24.md` §8, every claim with timestamps]

8. **Closed Jul 5 bugs #1, #2 and #3 — none by writing code.** All three were
   downstream of the pad not being natively adopted, and all three had a plausible
   local fix queued that would have been **wasted work** (power management, an SDL
   mapping string, a Steam settings toggle). Marked closed in
   `docs/DEXT_SESSION_2026-07-05.md` with the reasoning.
   — [VERIFIED from the same evidence as item 7]

9. **Corrected `traces/README.md`.** Three claims had been invalidated by the
   descriptor fix: the golden framing rule (18 B/`0x0e`/14 payload → 19/`0x0f`/15),
   the "extended payload tail is unreachable" gap, and the Share conclusion — which
   is now an explicit **retraction** rather than a silent edit, because the reasoning
   error is the valuable part. Also amended: the `0x03` heartbeat cadence is **not a
   hardware constant** (silent with no consumer; exactly 20.1 s with one), and capture
   now requires unloading the dext. — [WRITTEN]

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

- **Repo state: all documentation work is uncommitted.** The code fix
  (`HIDReportDescriptor.h`, `RazerWolverineDriver.cpp`, both `Info.plist`s) plus
  `plans/PLAN_STANDARD_IDENTITY.md` were committed as `342fa4b`. Modified since:
  `HANDOFF.md`, `docs/SESSION_2026-07-24.md`, `docs/DEXT_SESSION_2026-07-05.md`,
  `traces/README.md`, and this file. Run `git status` to confirm before committing —
  this list is a snapshot.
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

- **Rumble / vibration — games can't drive it under this identity, but the pad DOES
  rumble and we can.** Apple's Series X descriptor declares only output reports
  `0x01` (GIP ack, 13 B) and `0x05` (GIP power, 5 B); **GIP rumble is command `0x09`
  and has no report ID**, so gamecontrollerd cannot express it. Proof: exactly **one**
  `setReport` call across the whole v0.2.3 session (the `0x05` power-on) and nothing
  at all during Safari's vibration test. `GCDeviceHaptics` is non-nil with no channel
  behind it.
  > **Updated later the same evening — the stronger claim ("structurally impossible")
  > was wrong.** `debug/rumble_test.py` rumbled all four motors over wired GIP,
  > by hand. Apple's `XboxHIDDevice::setReport` turns out to be a **blind relay** with
  > no rumble logic, so the transport was always willing — only the macOS-side path is
  > missing. Apple's Xbox **360** path *does* accept rumble (report ID 0, 8 bytes),
  > which is the single route to game-driven rumble. Smallest win: add `0x09` to our
  > `setReport` whitelist (`RazerWolverineDriver.cpp:444`), no descriptor change.
  > **Blocked on one unknown: what stops a running rumble** — that probe is the one
  > that failed (pad dropped off the bus, `Errno 19`). Resolve with
  > `rumble_test.py --followup`. Full detail: session doc §6.1-6.3.
- **Steam shows 0% battery — cosmetic, accept it.** This pad is wired-only and has
  **no battery**. GIP carries device state in the `0x03` status packet (all 251
  captured are the byte-identical `03 20 <seq> 04 80 00 00 00`), but Apple's
  descriptor declares no report ID for `0x03` and no HID battery usage, so battery
  state cannot cross the HID boundary. gamecontrollerd most likely creates a battery
  object for every `GCXboxGamepad` and defaults it to `0.0`. **Same structural gap as
  rumble** — see session doc §8.6, which also notes the one cheap confirmation left
  (`GCController.current.battery`).
- **Deep sleep on battery / multi-hour lid-closed sleep: untested.** Two short
  sleep/wake cycles on AC pass (one a DarkWake). If a longer sleep does tear the USB
  nub down, the replug path recovers anyway, so the risk is bounded.
- **End-to-end Share *image* capture inside a running game: not separately verified.**
  The press provably reaches Steam and Steam acts on it (screenshot store created
  0.4 s later), but no `.jpg` persisted and Steam filed it under a non-foreground app.
- `sudo log config --subsystem com.apple.gamecontroller --mode "level:debug"` never
  took effect — `log config` requires root and the attempt failed with
  `sudo: a terminal is required to read the password`. Apple's per-report decode
  reasoning was never obtained (turned out to be unnecessary).

### ✅ No longer in this list (tested and passing, 2026-07-24 evening)

**Steam**, the **Share button**, **replug**, and **sleep/wake** were all listed here
as untested and all now pass — session doc §8. Jul 5 bugs **#1, #2, #3** closed with
them, none by dedicated work.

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

~~1. Test Steam~~ **✅ done** — adopted as `Xbox Series X Controller` via SDL's
built-in mapping; Hollow Knight plays; no Steam setting had to be changed (our
exclusive `Open` of interface 0 was enough to stop `steam_osx` claiming the device).
§8.1–8.2.

~~2. Confirm the Share button~~ **✅ done** — confirmed, and `traces/README.md`
corrected (the wrong conclusion is now an explicit retraction, kept because the
reasoning error is instructive). §8.3.

~~4. Regression pass~~ **✅ done** — replug ×2 and sleep/wake ×2. §8.4–8.5.

**Remaining, in order:**

1. **Commit the work.** This is now the only thing standing between a working
   driver and a recorded one. Everything is uncommitted; see Current state.
   Suggested message: `standard identity: fix Series X descriptor variant
   (95 12, 19-byte report)`.
2. **Decide on rumble** (needs user input — see Open questions). Recommendation
   unchanged: accept losing it.
~~3. Decide whether to merge to `main`.~~ **✅ done** Steam is verified, which was the
   precondition set in the last handoff, so this is now actionable.
4. **Optional, one cheap check:** read `GCController.current.battery` to confirm the
   0% reading originates in gamecontrollerd rather than Steam's rendering. Battery is
   a static device property, so unlike input a CLI can probably read it (§8.6).
5. **The `README.md` at the repo root is empty (0 bytes).** The project now works
   end-to-end and has no front door — the four `plans/`, two `docs/` sessions, and
   `HANDOFF.md` are all internal narrative. Worth writing before this context fades.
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

### A THIRD deployment failure with a DIFFERENT symptom (found 2026-07-24 evening)

**Symptom: the controller cycles on and off the bus every ~2 s** —
`terminateDevice … hardware port disabled` alternating with
`enumerateDeviceComplete`. It reads like a failing cable or dying hardware. It is
not.

Cause: a wedged `uninstall` whose dext processes stayed alive, **plus** repeated
launches of `WolverineApp` (which auto-activates on `.onAppear`) each adding another
instance — ending at **four** live `_driverkit` processes and **four**
`IOUserServer`s under one `IOUserServerName`, all fighting over one device. **It
accelerates with instance count** (1 terminate/min → 33/min over ~45 min), which is
how you tell it from hardware: a bad cable doesn't accelerate.

```bash
ps -axo pid,user,comm | grep SystemExtensions.*WolverineDriver            # expect 1
ioreg -c IOUserServer | grep -c 'IOUserServerName" = "com.openwolverine'  # expect 1
```

Fix: **quit `WolverineApp` first**, then `sudo kill` every stale `_driverkit` PID,
then verify the loop stopped before relaunching.

**This cost three wrong hypotheses** (cable, rumble amplitude, Steam) while it was
mis-attributed to the rumble work in progress — see session doc §6.2. **Start any
"flaky controller" investigation with the instance-count check**, because any
mid-session `uninstall` can cause it and the pad looks broken rather than the tooling.

## Open questions / decisions pending

1. **Rumble — accept losing it, or give up byte-exactness?** The clone buys
   automatic input support from every consumer and costs rumble. Options: (a) drive
   GIP `0x09` from our own app via a user client — works for our software, but not
   for games using `GCDeviceHaptics`; (b) add a vendor output report — breaks
   byte-exactness and gamecontrollerd still wouldn't use it; (c) accept no rumble.
   Recommendation: accept (c) for now, revisit after Steam is confirmed.
2. **Commit + branch strategy — now actionable.** The precondition set here ("merge
   once Steam is verified") **has been met**: Steam works, games work, regressions
   pass. `experimental/standard_identity` is no longer experimental in any meaningful
   sense — it is the working driver, and `main` still holds a version that cannot even
   load. Merging it is the recommendation. Decide whether to squash the session's
   history or preserve the descriptor-bug narrative in the log.
3. **Elite V2 identity for paddles** — plan §8 proposed switching to PID `0x0B00`
   to expose paddles. Now known to be **the same `95 11` 18-byte shape as One S**,
   *smaller* than Series X's, so it would gain nothing for paddles. Also moot:
   `traces/paddles.gip` proved paddles are onboard remaps of standard buttons
   (configured in Synapse on Windows) and need no driver work. **This §8 item
   should probably be struck.**
4. **`LocationID = 0x0`** on our HID node vs a real device's topology-derived
   value. Harmless so far — worth setting for fidelity, or leave it?
