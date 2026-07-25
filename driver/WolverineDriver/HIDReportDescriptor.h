// Byte-for-byte clone of the descriptor Apple's XboxGamepad.dext publishes for
// XboxSeriesXGamepad (macOS 26.5.1). Report ID = GIP command byte; report body =
// rest of the GIP packet verbatim.
//
// Located by SYMBOL, not by byte-pattern search — the three GIP descriptors sit
// contiguously (55 bytes apart) in the arm64e slice, whose fat offset is
// 0x30000, so symbol addresses map to file offsets directly:
//
//   XboxOneSGamepadUSBHIDDeviceDescriptor     slice 0x180d4 -> file 0x480d4  95 11
//   XboxSeriesXGamepadUSBHIDDeviceDescriptor  slice 0x1810b -> file 0x4810b  95 12  <-- this one
//   XboxEliteV2GamepadUSBHIDDeviceDescriptor  slice 0x18142 -> file 0x48142  95 11
//
// ⚠️ PLAN_STANDARD_IDENTITY.md §2.1/appendix A mislabelled these: it identified
// descriptors by searching for 05 01 09 05 a1 01 and then guessed the model,
// concluding "One S / Series X share 95 11; the 95 12 variant is Elite V2". The
// symbol table says the opposite — Series X is the 95 12 (19-byte report)
// variant. Publishing 95 11 under PID 0x0B12 made gamecontrollerd's Series X
// decoder discard every 0x20 input report (it expects an 18-byte body) while
// still handling 0x07, which is identical across all three variants. That was
// the "adopted as GCXboxGamepad but no element values" bug of 2026-07-24.

#ifndef OPENWOLVERINE_HID_REPORT_DESCRIPTOR_H
#define OPENWOLVERINE_HID_REPORT_DESCRIPTOR_H

#include <stdint.h>

// 55 bytes, byte-for-byte identical to XboxSeriesXGamepadUSBHIDDeviceDescriptor.
//
// ⚠️ Apple repeats Report Size (75 08) inside EVERY report block. HID treats it as
// a global item that persists, so omitting the repeats parses identically — which
// is why PLAN_STANDARD_IDENTITY.md §4.1's code block dropped them and nobody
// noticed. But it made our published descriptor 49 bytes where Apple's is 55, so
// it was never actually a byte-exact clone. Keep the redundant items: a consumer
// that recognises Apple's descriptor by comparing bytes can only match the real
// thing. Verify with:
//   ioreg -l | grep ReportDescriptor      (expect the 55-byte blob below)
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
    0x75, 0x08,        //   Report Size (8)
    0x95, 0x04,        //   Report Count (4)
    0x91, 0x02,        //   Output (Data,Var,Abs)
    0x85, 0x07,        //   Report ID (0x07 — GIP guide, device→host)
    0x09, 0x07,        //   Usage (0x07)
    0x75, 0x08,        //   Report Size (8)
    0x95, 0x05,        //   Report Count (5)
    0x81, 0x02,        //   Input (Data,Var,Abs)
    0x85, 0x20,        //   Report ID (0x20 — GIP input, device→host)
    0x09, 0x20,        //   Usage (0x20)
    0x75, 0x08,        //   Report Size (8)
    0x95, 0x12,        //   Report Count (18 — Series X; body = flags,seq,len,payload[15])
    0x81, 0x02,        //   Input (Data,Var,Abs)
    0xC0               // End Collection
};

#endif // OPENWOLVERINE_HID_REPORT_DESCRIPTOR_H
