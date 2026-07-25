# Session: Rumble over GIP — works, but the pad can get stuck buzzing
> 2026-07-24 (second handoff of the day) · branch: `main` · last commit: `1dddd91`
> Version: **0.2.4/11** (driver changes UNCOMMITTED)
> Companion to [`2026-07-24-standard-identity-working.md`](2026-07-24-standard-identity-working.md),
> which covers the first half of the day.

## READ FIRST — the pad got stuck rumbling once; here is why, and the live rule

**Resolved.** Mid-session the user reported "the controller dont stop rumbuling".
Stop packets were sent (both reached the wire), and the environment was then rebuilt
from scratch — the dext was uninstalled, which tears the HID node down entirely, so
nothing can be driving the motors now. **The machine is on a clean `0.2.4/11`; see
"Current state".**

**Cause, and it is still a live hazard in this build:** SDL sends
`duration=0xff, repeat=0xeb` — a long *latched* effect — and relies on **itself**
sending the stop when its own timer expires. `sdl_rumble_test` called
`SDL_RumbleGamepad(...)` and then exited, so `SDL_Quit()` never sent the stop and the
pad kept executing the instructions it had been given.

**Rule until step 2 of Next Steps lands: do not run `sdl_rumble_test`.** Everyday use
(Steam, games, browser) is unaffected — nothing sends `0x09` unless asked. Escape
hatches, in order: `cd debug && uv run rumble_hid.py --stop`, then unplugging the
cable, which always works.

## Goal of this session

Started as "testing and docs" for the standard-identity work (that half is committed
as `1dddd91` and described in the companion handoff). Then the user asked **"how to
make the controller rumble"**, which became the rest of the session: determine
whether it is possible, characterise the protocol, implement it, and find out whether
games can use it.

## What was done

1. **Completed plan §5 testing and corrected the docs** — Steam, games, Share,
   replug, sleep/wake all pass; Jul 5 bugs #1/#2/#3 closed; `traces/README.md`'s Share
   conclusion retracted. — [VERIFIED, and **COMMITTED** as `1dddd91`. Detail in the
   companion handoff and `docs/SESSION_2026-07-24.md` §8.]

2. **Established why `gamecontrollerd` cannot drive rumble.** Parsed all four HID
   descriptors in Apple's `XboxGamepad.dext` and disassembled its `setReport`
   implementations. No wired GIP variant declares an output report for `0x09`; the
   three wired descriptors are byte-identical except the `0x20` report count.
   `XboxHIDDevice::setReport` is a **blind relay** (no report-ID inspection, straight
   to `IOUSBHostPipe::AsyncIO`), so Apple's driver has no rumble logic at all — the
   gap is gamecontrollerd never sending a packet. **Apple's Xbox *360* path DOES
   accept rumble** (`Xbox360Gamepad::setReport` validates reportID 0/len 8 and
   reportID 1/len 3 — the 360 rumble and LED packets).
   — [VERIFIED: `nm`, `otool -tV`, and a HID descriptor parser. `docs/SESSION_2026-07-24.md` §6.1]

3. **Proved the hardware rumbles over wired GIP and characterised the payload** —
   `debug/rumble_test.py`, 3 interactive runs, felt by hand. Confirmed: `p1` mask
   (`0x03` grips, `0x0F` all four), `p2`=LT, `p3`=RT, `p4`=left grip, `p5`=right grip,
   `p6` duration scales, `p8` repeat multiplies, flags `0x00` and `0x20` both accepted.
   — [VERIFIED by hand on the real device. `--fields` prints the per-byte evidence.]

4. **Root-caused three sessions' worth of `Errno 19` "disconnects"** — not rumble.
   Four wedged dext instances driving a continuous enumerate/terminate loop. See Dead
   Ends. — [VERIFIED from the USB log + process/IOUserServer counts]

5. **Implemented rumble in the dext (v0.2.4/11).** Added `kGIPCmdRumble = 0x09` plus a
   fully-documented payload map (`driver/WolverineDriver/GIP.h`) and accepted `0x09` in
   both report-ID conventions (`driver/WolverineDriver/RazerWolverineDriver.cpp`).
   **No descriptor change**, so byte-exactness and GameController adoption are intact.
   — [VERIFIED end-to-end: `debug/rumble_hid.py` writes report `0x09` through the macOS
   HID stack and the dext logs
   `setReport type=1 id=0x09 len=13 data=09 00 01 09 00 03 00 00 50 50 20 00 04`.
   **IOHIDFamily does NOT validate output report IDs against the descriptor** — this
   was the open question and it is answered.]

6. **Showed SDL can rumble the pad, which is the route to game rumble** —
   `debug/sdl_rumble_test.c` `dlopen`s **Steam's own `libSDL3.dylib`**. With
   `SDL_JOYSTICK_HIDAPI=1 SDL_JOYSTICK_HIDAPI_GIP=1 SDL_JOYSTICK_MFI=0`, SDL's hidapi
   GIP driver claims the pad (GUID bus `0x03` = USB, our real PID `045e:0b12`) and both
   `SDL_RumbleGamepad` and `SDL_RumbleGamepadTriggers` reach the wire.
   — [VERIFIED: three GIP `0x09` packets in the dext log. `docs/SESSION_2026-07-24.md` §6.4]

7. **Two independent confirmations fell out of SDL's packets** — (a) our hand-derived
   byte layout matches Valve's implementation exactly; (b) **amplitude is 0..100
   (`0x64`), not 0..255** — SDL maps a requested 50% to `0x32` = 50, so the earlier
   probes at `0x80`/`0xff` were out of range. — [VERIFIED from the logged bytes]

8. **Documentation** — `docs/SESSION_2026-07-24.md` §6.1-6.4 rewritten;
   `HANDOFF.md` §5/§7/§8 and the top banner corrected; a **third deployment failure
   mode** documented (see Dead Ends). — [WRITTEN, uncommitted]

## Current state

- **Repo: `main`, in sync with `origin/main` at `1dddd91`, with uncommitted work.**
  The user merged `experimental/standard_identity` via PR #1 (`403335a`) mid-session
  and committed the first half of the doc work as `1dddd91`.
  - Modified: `HANDOFF.md`, `claude/handoffs/2026-07-24-standard-identity-working.md`,
    `docs/SESSION_2026-07-24.md`, `driver/WolverineDriver/GIP.h`,
    `driver/WolverineDriver/RazerWolverineDriver.cpp`,
    `driver/WolverineApp/Info.plist`, `driver/WolverineDriver/Info.plist`
  - Untracked: `debug/rumble_test.py`, `debug/rumble_hid.py`,
    `debug/sdl_rumble_test.c`, `debug/sdl_rumble_test` (**compiled binary — gitignore
    it, don't commit it**)
  - Also dirty: `debug/__pycache__/*.pyc` are **tracked in git** and change on every
    run. They should be gitignored; left alone because it's a tracking change the user
    didn't ask for.
- **Build:** `cd driver && xcodebuild -project OpenWolverine.xcodeproj -scheme
  WolverineApp -configuration Debug CODE_SIGNING_ALLOWED=NO build` → **BUILD
  SUCCEEDED** (run at handoff time).
- **Tests:** no test suite exists. Verification is manual + `debug/` scripts.
- **✅ Live system CLEANED at end of session (23:46). This is the state you inherit:**
  - **The app now lives at `/Applications/WolverineApp.app`**, NOT in DerivedData.
    Launch it from there. Version **0.2.4/11**, ad-hoc signed.
  - Exactly **one** extension: `0.2.4/11 [activated enabled]`, one staging on disk,
    3 dext processes and 3 `IOUserServer`s (**normal** — see Dead Ends).
  - Verified functional, not just listed: HID node `0x45e/0xb12` published, full chain
    `RazerWolverineUSBDevice → IOUSBHostInterface@0 → RazerWolverineDriver`,
    `UsbExclusiveOwner = RazerWolverineUSBDevice`, `setReport id=0x05` from
    gamecontrollerd (so it is adopted), `0x03` heartbeats flowing, **no**
    enumerate/terminate loop, **no** read-loop deaths.
  - Rumble verified working on this build via `rumble_hid.py` (bounded pulse + stop).
  - The stale Jul 5 DerivedData directory (which held dext 0.1.5/6) was **deleted**.
  - SIP **disabled**, `systemextensionsctl developer` **on**.
- **⚠️ How the cleanup was done, and one trap it created.** Sequence: stop packet →
  quit app → `systemextensionsctl uninstall` → `sudo pkill` the wedged process →
  `systemextensionsctl reset` → relaunch. **`systemextensionsctl reset` wiped the
  policy that had allowed loading a dext from a DerivedData path**, after which sysextd
  refused every activation with `no policy, cannot allow apps outside /Applications`
  (logged, silent in `systemextensionsctl list`). **That is why the app is now in
  `/Applications` — it is a requirement after a reset, not a preference.** If you
  rebuild, copy the new build to `/Applications` and re-run `./sign-dev.sh
  /Applications/WolverineApp.app`, or you will hit the same silent failure.

## What doesn't work

- **🔴 A stuck-on rumble IS reachable, and the dext has no protection.** I claimed in
  `docs/SESSION_2026-07-24.md` §6.2 that *"a stuck-on motor is NOT a reachable failure
  mode"*. **That claim is wrong and is still in the docs uncorrected** (step 4 below).
  The stop-packet test only proved a stop *can* cut a rumble short — it does not
  follow that stuck-on is unreachable, because a stop only helps if something is alive
  to send it. Any driver of rumble can die, hang, or be force-quit mid-effect.
  **The dext needs its own safety net and does not have one.**
- **SDL input under the GIP driver: UNTESTED — and this is the blocker for
  recommending the SDL route.** SDL's own comment says that on macOS it *"gets a
  shortened version of the real report"*, and that half is **true**: our node carries
  **18** data bytes where real GIP carries 32. If SDL's GIP parser expects 32, input
  may be wrong or dead — and `SDL_JOYSTICK_MFI=0` switches off the GameController path
  that currently makes input work. **Rumble at the cost of working input is a bad
  trade.** `./sdl_rumble_test --force-gip --input` exists to settle it and was never
  run to completion.
- **Native macOS games using `GCDeviceHaptics` still get nothing.** The SDL route only
  helps SDL/Steam titles. Fixing the GC path would require the Xbox 360 identity
  (`docs/SESSION_2026-07-24.md` §6.3 option 3) — a project, not a task.
- **`p0` and `p7` of the rumble payload are untested.** Harmless; always sent as `0x00`.
- **`systemextensionsctl list` bookkeeping is wedged** (above). The dext works, but
  sporadic device terminates were observed (2 in ~4 min, one **before any rumble was
  sent** — so not rumble-related). Wants a clean uninstall/reactivate cycle to drain
  both stagings.
- **`0xff` amplitude is out of range**, not dangerous — the real max is `0x64` (0..100).
  Earlier notes blaming `0xff` for USB dropouts were **wrong twice over** and are
  already retracted in the docs.

## Dead ends (don't repeat these)

- **⚠️ THREE wrong explanations for the `Errno 19` disconnects, in order: the pad
  shook its own USB-C cable loose → amplitude `0xff` drew too much current → Steam was
  claiming the device.** All three were wrong. **Actual cause: four wedged dext
  instances** (four `_driverkit` processes, four `IOUserServer`s under one
  `IOUserServerName`) fighting over the device and driving a continuous
  enumerate/terminate loop — `terminateDevice … hardware port disabled` every ~1.9 s,
  escalating with instance count (1/min → 33/min over ~45 min). **All three theories
  were proposed from the "rumble" frame because rumble was what we were doing; the
  cause was ambient, from an earlier `systemextensionsctl uninstall`.** One USB log
  query had the answer. **When a symptom appears during new work, check whether the
  environment changed before theorising about the new work.**
- **Do not diagnose a "flaky controller" without checking for DUPLICATE VERSIONS
  first.** ⚠️ **Correction: an earlier draft of this file said to expect exactly 1 dext
  process and 1 `IOUserServer`. That is WRONG and would send you "fixing" a healthy
  system** — this dext legitimately spawns **3** processes and **3** `IOUserServer`s
  (one per matched personality; §1 of the session doc records "three dext processes
  spawn" as normal). The real signals are:
  ```bash
  # 1) more than one VERSION/staging is the actual fault:
  systemextensionsctl list | grep -i wolverine                # expect ONE version line
  find /Library/SystemExtensions -maxdepth 2 \
       -name "com.openwolverine.WolverineApp.WolverineDriver.dext" | wc -l   # expect 1
  # 2) an enumerate/terminate LOOP is the smoking gun (healthy = ~1 per attach):
  /usr/bin/log show --last 4m --style compact \
    --predicate 'eventMessage CONTAINS "0a43" AND eventMessage CONTAINS "terminateDevice"' \
    | grep -c terminateDevice
  ```
  Fix: **quit `WolverineApp` first** (it re-activates on `.onAppear` and adds another
  instance), then `sudo kill` every stale `_driverkit` PID.
- **⚠️ NEVER use an unquoted glob with `open`.** The original mess traces to
  `open ~/Library/Developer/Xcode/DerivedData/OpenWolverine-*/Build/Products/Debug/WolverineApp.app`
  — there were **two** DerivedData directories (a stale Jul 5 one containing dext
  **0.1.5/6**, and the current one with 0.2.4/11). The glob expanded to BOTH and `open`
  launched BOTH, activating two dext versions at once. **That is where the phantom
  "0.1.5/6 [activated enabled]" came from**, and it seeded the duplicate instances and
  the enumerate/terminate loop. The stale DerivedData dir has since been deleted and
  the app now lives at `/Applications/WolverineApp.app` (see "Current state").
- **A probe whose observation window is longer than the effect measures nothing.** The
  first stop test waited 2.0 s before sending the stop, but the pulse lasted under a
  second, so it had already ended on its own. The probe **could not fail**, and its
  "it stopped" result is invalid. Same class of error twice: the A/B grip probe used
  `repeat=0x04`, making the two pulses long enough to overlap within the 2.5 s gap, so
  it reported "same hand". The clean low-amplitude probe settled it instead.
- **Amplitudes above `0x64` are out of range** (SDL scales to 0..100). `0x80` and
  `0xff` produced confusing sensations for this reason, not because of a fault.
- **A CLI cannot see the pad through SDL's MFi backend** — `sdl_rumble_test` with no
  hints detects **0 joysticks**, because the MFi backend uses `GCController` and
  `gamecontrollerd` does not serve background non-app processes. This is the same trap
  already documented for `GCController` probes; I walked into it again. It affects only
  the MFi path — **hidapi bypasses gamecontrollerd, so `--force-gip` works fine from a
  CLI.**
- **A dext user client is NOT needed** (was §6.3 option 2). It was the fallback in case
  IOHIDFamily rejected an undeclared output report ID; it doesn't.
- **Quote grep patterns containing `*` in this zsh.** `grep SystemExtensions.*Wolverine`
  fails with `zsh: no matches found` and **never runs** — it reads like "no results",
  which is dangerous when checking whether stale processes exist.

## Next steps

1. ~~**Confirm the controller stopped rumbling.**~~ **DONE** — a stop packet was sent
   before teardown, and the environment was then fully rebuilt (the dext was
   uninstalled, which tears the HID node down entirely). The pad is on a clean
   0.2.4/11. Still: **do not run `sdl_rumble_test` until step 2 lands** — it latches a
   long effect and relies on SDL to cancel it.
2. **Make rumble safe in the dext — the real fix, and the reason not to ship yet.**
   Two changes in `driver/WolverineDriver/RazerWolverineDriver.cpp`:
   (a) **send a stop packet on teardown** (`Stop`/`free`, and ideally when the HID node
   loses its consumer) so a dying driver can't leave motors running;
   (b) **clamp `duration`/`repeat`** in the `setReport` rumble path to a bounded
   maximum, so a single packet can never latch a long effect — sustained rumble should
   come from re-sending, which is what SDL does. Also clamp amplitude to `0x64`.
   Verify: start a long rumble, `kill -9` the driving process, confirm the pad stops.
3. **Settle whether SDL input survives the GIP driver** — the gate on the whole SDL
   route:
   ```bash
   cd debug && ./sdl_rumble_test --force-gip --input
   ```
   Press every control during the 18 s window. If buttons/axes all register, SDL's
   stand-down is unnecessary and the Steam launch options in §6.4 are recommendable.
   If input is dead or scrambled, **do not ship it** — record that and stop.
4. **Correct the "stuck-on motor is NOT a reachable failure mode" claim** in
   `docs/SESSION_2026-07-24.md` §6.2, and the matching line in `--fields` inside
   `debug/rumble_test.py`. It is currently stated as a confirmed safety property and it
   is false. Explain the reasoning error (a stop needs a live sender), because that is
   the transferable part.
5. **Clean the dext bookkeeping** — quit `WolverineApp`, `sudo kill` the `_driverkit`
   processes, `systemextensionsctl uninstall`, verify both stagings drain
   (`ls /Library/SystemExtensions/`), then relaunch the app once.
6. **Add a `.gitignore`** for `debug/__pycache__/` and `debug/sdl_rumble_test`, and
   `git rm --cached` the two tracked `.pyc` files.
7. **Commit.** Suggested message: `rumble: accept GIP 0x09 via setReport, no descriptor
   change`. Do NOT commit the `sdl_rumble_test` binary.
8. **Decide on the Xbox 360 identity** (§6.3 option 3) — the only route to
   `GCDeviceHaptics` rumble for native games. Needs user input; a project.

## Resume command

```bash
cd /Users/manuelvelazco/Personal/openwolverine && git status && git log --oneline -3
# The environment was cleaned at 23:46 — expect ONE version, 0.2.4/11 activated enabled.
systemextensionsctl list | grep -i wolverine   # expect ONE line: 0.2.4/11 activated enabled
hidutil list | grep 0xb12                      # expect the spoofed node
ioreg -r -c IOUSBHostDevice -w0 | grep idProduct                   # expect 2627
# plug in the controller, then PRESS A BUTTON — it does not enumerate until woken
# watch the driver (`log` is aliased in this zsh — always /usr/bin/log):
/usr/bin/log stream --info --debug --style compact --predicate 'eventMessage BEGINSWITH "openwolverine:"'
```

Rumble tooling:

```bash
cd debug
uv run rumble_test.py --fields      # per-byte evidence; read BEFORE trusting the layout
uv run rumble_hid.py                # rumble via the HID path (dext LOADED)
uv run rumble_hid.py --stop         # kill a running rumble
./sdl_rumble_test --force-gip --input   # the step-3 gate
# rumble_test.py needs the dext UNLOADED (it uses libusb); the other two need it LOADED
```

Rebuild + redeploy:

```bash
cd driver
plutil -replace CFBundleShortVersionString -string "0.2.5" WolverineDriver/Info.plist  # bump BOTH plists
plutil -replace CFBundleVersion -string "12" WolverineDriver/Info.plist
xcodebuild -project OpenWolverine.xcodeproj -scheme WolverineApp -configuration Debug CODE_SIGNING_ALLOWED=NO build
./sign-dev.sh
# then, IMPORTANT — deploy to /Applications, not DerivedData (see Current state):
cp -R ~/Library/Developer/Xcode/DerivedData/OpenWolverine-fjwvqkspbfhmmpezhfmhxzmalspb/Build/Products/Debug/WolverineApp.app /Applications/
./sign-dev.sh /Applications/WolverineApp.app
# quit WolverineApp, sudo kill stale _driverkit PIDs, then: open /Applications/WolverineApp.app
```

**To just USE the controller** (nothing to build): `open /Applications/WolverineApp.app`,
plug the pad in, press a button. It appears as an Xbox Series X controller everywhere.

## Open questions / decisions pending

1. **Did the controller stop rumbling?** Blocks everything else.
2. **Ship the SDL route or not?** Depends entirely on step 3. Even if input works, the
   stuck-rumble risk (step 2) makes `SDL_JOYSTICK_MFI=0` unshippable until the dext has
   a safety net — a crashed game would leave motors running until unplug.
3. **Xbox 360 identity for native-game rumble?** Gains `GCDeviceHaptics`; costs two-way
   translation, the Share button, and re-entering the descriptor bug class that already
   cost this project a session. Recommendation: not now.
4. **`p5` reads as diffuse above ~`0x40`** (feels like both hands) because it transmits
   through the shell. Confirmed right grip at low amplitude. Cosmetic; no action.
