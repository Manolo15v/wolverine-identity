// GIP (Xbox One/Series wire protocol) constants.
// Byte layout mirrors the verified Python reference: python/wolverine.py
// (parse_gip_input at line 90, _power_on at 195, _ack at 201) and HANDOFF.md §5.
//
// The GIP→HID translation layer (WolverineHIDReport, button/hat/axis mapping)
// was deleted with the switch to the Xbox passthrough identity — the HID report
// is now the GIP packet re-framed, not translated. Git history preserves it if
// the generic-gamepad fallback identity is ever needed.

#ifndef OPENWOLVERINE_GIP_H
#define OPENWOLVERINE_GIP_H

#include <stdint.h>
#include <string.h>

enum : uint8_t {
    kGIPCmdAck      = 0x01,
    kGIPCmdAnnounce = 0x02,
    kGIPCmdStatus   = 0x03,
    kGIPCmdIdentify = 0x04,
    kGIPCmdPower    = 0x05,
    kGIPCmdGuide    = 0x07,
    kGIPCmdRumble   = 0x09,
    kGIPCmdLED      = 0x0A,
    kGIPCmdInput    = 0x20,
};

// GIP 0x09 rumble payload, 9 bytes. Every field below was confirmed by hand on the
// real device (2026-07-24) via debug/rumble_test.py — run `uv run rumble_test.py
// --fields` for the evidence behind each one. Do not "correct" these against xone or
// xow without re-testing: the published layouts disagree with each other, and the
// project has already paid once for trusting an unverified byte.
//
//   [0] reserved   always 0x00 (untested; nothing suggests it matters)
//   [1] mask       motor enable. 0x03 = both grips, 0x0F = all four.
//   [2] LT motor   left trigger  (high-frequency buzz)
//   [3] RT motor   right trigger (high-frequency buzz)
//   [4] left grip  CONFIRMED left
//   [5] right grip CONFIRMED right — but perceptually diffuse above ~0x40, where it
//                  transmits through the shell and feels like both hands. That is a
//                  property of the chassis, not a mapping error.
//   [6] duration   scales the pulse (0x10 ~ 1s, 0xFF ~ 3s)
//   [7] delay      untested
//   [8] repeat     multiplies the pulse
//
// Amplitudes are 0x00-0xFF and 0xFF is SAFE — verified on a clean machine. (Earlier
// notes blamed 0xFF for USB dropouts; that was four wedged dext instances driving an
// enumerate/terminate loop, not amplitude. Do not add a clamp.)
//
// Rumble does NOT latch: a zero-amplitude packet or mask=0x00 cuts a running effect
// off immediately, so a stuck-on motor is unreachable. Sustained rumble is built by
// RE-SENDING (~0.4s cadence reads as continuous).
enum : uint32_t {
    kGIPRumblePayloadLen = 9,
};

enum : uint8_t {
    kGIPFlagInternal = 0x20,
    kGIPFlagNeedsAck = 0x10,
};

enum : uint32_t {
    kGIPMaxPacket = 64,
};

#endif // OPENWOLVERINE_GIP_H
