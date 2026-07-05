# Plan: Keyboard/Mouse Mapper (interim "play games now" path)

*Created 2026-07-04. Companion to `HANDOFF.md` §7 follow-up #1.*

## Goal

Extend the existing Python driver so the Wolverine can play **kb/m-friendly
native Mac games today** by translating controller input into synthetic
keyboard and mouse events. No drivers, no developer account, no system
changes — only the standard **Accessibility** permission for the terminal.

Explicit non-goal: games that require a real gamepad will *not* see the
controller through this. That's the CoreHID plan's job
(`PLAN_COREHID_VIRTUAL_GAMEPAD.md`).

## Approach

New module `python/mapper.py` layered on the existing driver
(`python/wolverine.py` — `UsbBackend` for reads, `parse_gip_input()` at
`wolverine.py:90` for decoding into `PadState`). Events are posted with
Quartz `CGEventPost` via **pyobjc-framework-Quartz** (add with
`uv add pyobjc-framework-Quartz`).

Two event kinds:

- **Keyboard**: `CGEventCreateKeyboardEvent(None, keycode, down)` for buttons,
  D-pad, and digitized left-stick (WASD).
- **Mouse**: `CGEventCreateMouseEvent` for clicks (triggers → LMB/RMB);
  mouse-look from the right stick posts `kCGEventMouseMoved` events whose
  `kCGMouseEventDeltaX/Y` integer fields carry relative deltas — games that
  capture the mouse read the deltas, not the cursor position.

### The timing problem (core design point)

GIP only sends packets **on state change** (verified in milestone 1), but a
held stick must produce *continuous* mouse motion and held WASD keys stay
down on their own. So the mapper cannot be purely event-driven:

- Buttons/keys: edge-triggered — key-down on press, key-up on release.
  Driven directly by input packets.
- Mouse-look: a **~120 Hz timer loop** reads the *last known* right-stick
  state each tick and posts a delta event when outside the deadzone.
  The USB read loop only updates shared state.

### Default mapping (config-overridable)

| Controller | Output |
|---|---|
| Left stick | W/A/S/D (threshold ~30% with hysteresis, 8-way) |
| Right stick | Mouse-look (deadzone ~10%, response curve, sensitivity setting) |
| RT / LT | Left / right mouse button (threshold ~25% of 0..1023) |
| A / B / X / Y | Space / Ctrl / R / F |
| LB / RB | Q / E |
| D-pad | 1 / 2 / 3 / 4 |
| Menu / View | Esc / Tab |
| L3 / R3 | Shift / C |
| Guide | **Mapper on/off toggle** (never forwarded) |

Config file `python/mappings/default.toml`, one file per game profile,
selected with `--profile <name>`. Keycodes are macOS virtual keycodes
(document the common ones in the file's comments — they are non-obvious,
e.g. W=13, A=0, S=1, D=2).

## Milestones

1. **Skeleton + buttons** (half day): `uv add pyobjc-framework-Quartz`;
   `mapper.py` consuming `PadState` diffs; edge-triggered key events for
   buttons and D-pad; `wolverine.py --map` flag to enable; Guide toggles
   mapping on/off with a TUI indicator. *Test:* buttons type into TextEdit.
2. **Left stick → WASD** (half day): threshold + hysteresis digitization
   (press at 35%, release at 25% to avoid flapping), diagonal = two keys.
   *Test:* walk around in any WASD game.
3. **Right stick → mouse + triggers → clicks** (1 day): the 120 Hz timer
   thread, deadzone, quadratic response curve, `--sensitivity`. *Test:*
   aim and shoot in a real shooter; tune curve until it feels right.
4. **Profiles** (half day): TOML config loading, `--profile`, document the
   format in `python/README.md`.

Total: ~2–3 days of work.

## Risks & mitigations

- **Accessibility permission**: `CGEventPost` silently no-ops without it.
  On first run, detect via `AXIsProcessTrusted()` and print instructions
  (System Settings → Privacy & Security → Accessibility → add the terminal).
- **Games that read raw HID and ignore synthetic events**: rare on macOS
  (most read NSEvent/CGEvent), but possible. Nothing to do but document.
- **Secure input** (password fields, some launchers): blocks synthetic
  keyboard events system-wide while active. Detect with
  `IsSecureEventInputEnabled()` if debugging "keys stopped working".
- **Analog fidelity is lost by design**: WASD is 8-way digital. Racing games
  will feel bad. That's inherent — the CoreHID path fixes it.
- **Runaway input safety**: if the mapper crashes with keys held down, keys
  stay "stuck". Register `atexit`/signal handlers that release every
  currently-down key before exiting.
