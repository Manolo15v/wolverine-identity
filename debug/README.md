# openwolverine (python)

Userspace driver + live input tester for the **Razer Wolverine V3 Tournament Edition**
on macOS, written with Python + pyusb (libusb). Razer doesn't support this controller
on Mac; this talks Microsoft's GIP protocol to it directly over USB.

## Verified findings (macOS 26.5.1, wired USB-C)

- Device: `1532:0a43` "Razer Wolverine V3 Tournament Edition"
- GIP interface 0 (class `ff/47/d0`), interrupt endpoints `0x81` IN / `0x01` OUT
  (interface 1 is GIP audio, isochronous — unused here)
- **Claiming works without sudo** — macOS did not capture the device
- Init: GIP power-on `05 20 <seq> 01 00` is enough; controller then streams
  input reports (`0x20`) on every state change
- Input report: 4-byte header + **32-byte payload** (extended, vs the standard 14);
  the first 14 payload bytes follow the standard GIP layout (buttons, triggers
  0..1023, sticks int16), verified live for A/B/X/Y and full D-pad incl. diagonals

## Setup

```bash
brew install libusb
uv sync
```

## Usage

```bash
uv run gip_discover.py          # enumerate USB bus, find the GIP interface
uv run wolverine.py             # live TUI input tester (auto backend: usb → hid → gc)
uv run wolverine.py --raw       # hex-dump raw GIP packets (for reverse-engineering)
uv run wolverine.py --backend gc  # Apple GameController framework fallback
```

Press Ctrl-C to quit.

## Debug scripts

Standalone helpers collected here from the design/session docs for easy access.

```bash
uv run hid_verify.py [seconds]        # decode the dext's published HID reports
                                      #   (proves the GIP→HID pipeline, no GUI)
python3 extract_descriptors.py [bin]  # find HID descriptor offsets in Apple's
                                      #   XboxGamepad.dext (default path built in)
./observe.sh <cmd>                    # dext observability: state | logs | stream
                                      #   | ioreg | hid | crashes | all
```

- `hid_verify.py` — from `docs/DEXT_SESSION_2026-07-05.md`. Opens `1532:0a43`
  and prints each decoded input report (sticks, triggers, hat, buttons).
- `extract_descriptors.py` — from `plans/PLAN_STANDARD_IDENTITY.md`. Locates
  every HID report descriptor inside Apple's dext binary for cloning.
- `observe.sh` — from `docs/DEXT_SESSION_2026-07-05.md`. Wraps the unified-log,
  `ioreg`, `hidutil`, and crash-report queries. Uses `/usr/bin/log` (the shell
  `log` alias silently breaks queries). If the usb backend ever fails with an access error
(a macOS driver grabbed the device), retry with
`sudo .venv/bin/python wolverine.py --backend usb` or use `--backend gc`.

## GIP crash course

Every packet: `[command, flags, sequence, payload_len, ...payload]`.

| Command | Meaning |
|---|---|
| `0x03` | status/heartbeat |
| `0x05` | power (payload `00` = on, `04` = sleep) |
| `0x07` | Guide/Xbox button report |
| `0x20` | input report (buttons byte 4-5, LT/RT uint16 @6, sticks int16 @10) |

Unknown commands are hex-dumped in the TUI — useful for mapping the M1/M2
paddles and Razer vendor packets.
