// GIP (Xbox One/Series wire protocol) constants and GIP→HID translation.
// Byte layout mirrors the verified Python reference: python/wolverine.py
// (parse_gip_input at line 90, _power_on at 195, _ack at 201) and HANDOFF.md §5.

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

// HID input report; field order must match kWolverineReportDescriptor.
struct __attribute__((packed)) WolverineHIDReport {
    int16_t  x;        // left stick X
    int16_t  y;        // left stick Y (HID: down-positive)
    int16_t  rx;       // right stick X
    int16_t  ry;       // right stick Y
    uint16_t z;        // left trigger, 0..1023
    uint16_t rz;       // right trigger, 0..1023
    uint8_t  hat;      // low nibble: 0..7 clockwise from north, 8 = centered
    uint16_t buttons;  // bits 0..14 = buttons 1..15
};

enum : uint16_t {
    kBtnA     = 1 << 0,
    kBtnB     = 1 << 1,
    kBtnX     = 1 << 2,
    kBtnY     = 1 << 3,
    kBtnLB    = 1 << 4,
    kBtnRB    = 1 << 5,
    kBtnL3    = 1 << 6,
    kBtnR3    = 1 << 7,
    kBtnMenu  = 1 << 8,
    kBtnView  = 1 << 9,
    kBtnGuide = 1 << 10,
};

// Index = D-pad bits from data[5]: U=1, D=2, L=4, R=8. Value = HID hat, 8 = null.
static const uint8_t kGIPHatLookup[16] = {
    8, 0, 4, 8,   // -, U, D, U+D
    6, 7, 5, 8,   // L, U+L, D+L, invalid
    2, 1, 3, 8,   // R, U+R, D+R, invalid
    8, 8, 8, 8,   // L+R combos: invalid
};

static inline int16_t gip_s16le(const uint8_t *p)
{
    return (int16_t)(uint16_t)(p[0] | ((uint16_t)p[1] << 8));
}

static inline uint16_t gip_u16le(const uint8_t *p)
{
    return (uint16_t)(p[0] | ((uint16_t)p[1] << 8));
}

// GIP up-positive Y → HID down-positive, clamping -32768 (whose negation overflows).
static inline int16_t gip_negate_axis(int16_t v)
{
    return (v == INT16_MIN) ? INT16_MAX : (int16_t)-v;
}

// data = full GIP 0x20 packet (4-byte header + >=14-byte payload), len >= 18.
// Guide arrives out-of-band (0x07 packets), so it is passed in latched.
static inline void gip_translate_input(const uint8_t *data, WolverineHIDReport *r, bool guideDown)
{
    const uint8_t b0 = data[4];
    const uint8_t b1 = data[5];

    uint16_t buttons = 0;
    if (b0 & 0x10) buttons |= kBtnA;
    if (b0 & 0x20) buttons |= kBtnB;
    if (b0 & 0x40) buttons |= kBtnX;
    if (b0 & 0x80) buttons |= kBtnY;
    if (b1 & 0x10) buttons |= kBtnLB;
    if (b1 & 0x20) buttons |= kBtnRB;
    if (b1 & 0x40) buttons |= kBtnL3;
    if (b1 & 0x80) buttons |= kBtnR3;
    if (b0 & 0x04) buttons |= kBtnMenu;
    if (b0 & 0x08) buttons |= kBtnView;
    if (guideDown) buttons |= kBtnGuide;

    r->buttons = buttons;
    r->hat = kGIPHatLookup[b1 & 0x0F];
    r->z  = gip_u16le(data + 6);
    r->rz = gip_u16le(data + 8);
    r->x  = gip_s16le(data + 10);
    r->y  = gip_negate_axis(gip_s16le(data + 12));
    r->rx = gip_s16le(data + 14);
    r->ry = gip_negate_axis(gip_s16le(data + 16));
}

#endif // OPENWOLVERINE_GIP_H
