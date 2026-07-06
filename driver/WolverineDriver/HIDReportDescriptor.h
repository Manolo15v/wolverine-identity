// Byte-for-byte clone of the descriptor Apple's XboxGamepad.dext publishes for
// XboxSeriesXGamepad / XboxOneSGamepad (extracted from the binary, macOS 26.5.1,
// offset 0x480d4 — see plans/PLAN_STANDARD_IDENTITY.md §2.1 and appendix A).
// Report ID = GIP command byte; report body = rest of the GIP packet verbatim.

#ifndef OPENWOLVERINE_HID_REPORT_DESCRIPTOR_H
#define OPENWOLVERINE_HID_REPORT_DESCRIPTOR_H

#include <stdint.h>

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

#endif // OPENWOLVERINE_HID_REPORT_DESCRIPTOR_H
