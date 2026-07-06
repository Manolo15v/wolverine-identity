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
    kGIPCmdLED      = 0x0A,
    kGIPCmdInput    = 0x20,
};

enum : uint8_t {
    kGIPFlagInternal = 0x20,
    kGIPFlagNeedsAck = 0x10,
};

enum : uint32_t {
    kGIPMaxPacket = 64,
};

#endif // OPENWOLVERINE_GIP_H
