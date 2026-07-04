# openwolverine — Handoff Document

*Last updated: 2026-07-04*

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
- **Input report `0x20`**: this controller sends a 32-byte payload (extended vs
  the standard 14). First 14 payload bytes follow the standard GIP layout:
  - byte 4: bit2 Menu, bit3 View, bit4 A, bit5 B, bit6 X, bit7 Y *(A/B/X/Y verified)*
  - byte 5: bit0-3 D-pad U/D/L/R *(verified incl. diagonals)*, bit4 LB, bit5 RB, bit6 L3, bit7 R3
  - bytes 6-9: LT, RT — uint16 LE, 0..1023
  - bytes 10-17: LX, LY, RX, RY — int16 LE
- **Guide button** arrives as a separate `0x07` packet (needs ACK; ACK logic implemented).
- **`0x03`** = status/heartbeat. Unknown commands are hex-dumped in the TUI.
- Payload bytes 14-31 were all zero during our capture — the M1/M2 paddles were
  either not pressed or map to standard buttons. **Not yet mapped.**

## 6. How to run

```bash
cd python
uv run gip_discover.py        # find the controller on the bus
uv run wolverine.py           # live TUI input tester
uv run wolverine.py --raw     # raw packet hex dump (for reverse-engineering)
uv run wolverine.py --backend gc   # GameController-framework fallback
```

## 7. Suggested next steps

Roughly in order of effort:

1. **Map the M1/M2 paddles and Mute/Share extras.** Run `uv run wolverine.py --raw`,
   press each paddle, and diff the packets: either a standard-button bit fires
   (paddles are remap-mirrors by default) or the extra payload bytes 14-31 /
   an unknown command lights up. Update `parse_gip_input()` accordingly.
2. **Rumble/vibration output.** GIP rumble is command `0x09`
   (`09 00 <seq> 09 00 0f <left-trigger> <right-trigger> <left> <right> <duration> <delay> <repeat>`).
   Add a `--rumble` test flag. Good first write-path feature.
3. **RGB / Razer Chroma control.** The Wolverine's lighting is driven by Razer
   vendor commands over GIP (undocumented). Capture what Synapse sends on a
   Windows machine (Wireshark + USBPcap) and replay.
4. **Make games see the controller.** The current tool only *reads* input. Options:
   - **Virtual HID device**: feed parsed input into a virtual gamepad via
     Karabiner-DriverKit-VirtualHIDDevice — moderate effort, no Apple entitlement.
   - **DriverKit system extension** (`c++/` or `swift/` folders are placeholders
     for this): a real HIDDriverKit driver so macOS recognizes it natively.
     Requires full Xcode, `systemextensionsctl developer on`, and eventually
     Apple's DriverKit entitlement for distribution. This is the "real driver"
     end-game.
5. **Port to C++ or Swift** (`c++/`, `swift/` skeleton folders exist): the Python
   code is the reference implementation; a libusb C++ port or an IOUSBHost Swift
   port would be a natural learning step and the base for the DriverKit work.
6. **Robustness niceties**: hot-plug detection (re-find device on disconnect),
   controller battery/status decoding from `0x03` packets, packets/sec display,
   input latency measurement.

## 8. Known risks / open questions

- macOS's native GIP driver left the device alone this time, but an OS update
  could change that — the `gc` backend is the guaranteed fallback, and
  `sudo .venv/bin/python wolverine.py --backend usb` is the escape hatch.
- Wolverine paddle behavior may depend on onboard profiles configured via
  Synapse on Windows (paddles might be mirrors of standard buttons by default).
- Firmware updates still require a Windows PC (Razer tooling).

## 9. References

- [quantus/xbox-one-controller-protocol](https://github.com/quantus/xbox-one-controller-protocol) — GIP packet structure
- [TheNathannator's GIP notes](https://gist.github.com/TheNathannator/c5d3b41a12db739b7ffc3d8d1a87c60a) — commands, ACK format
- [medusalix/xone](https://github.com/medusalix/xone) — Linux GIP driver (init sequences, rumble)
- [golden-narwhal12/xbox-controller-driver-macos](https://github.com/golden-narwhal12/xbox-controller-driver-macos) — libusb GIP on macOS
- [openrazer issue #2364](https://github.com/openrazer/openrazer/issues/2364) — Wolverine V3 PIDs
- Karabiner-DriverKit-VirtualHIDDevice — virtual gamepad path for step 7.4
