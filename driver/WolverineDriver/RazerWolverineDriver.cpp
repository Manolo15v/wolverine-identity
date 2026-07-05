// Razer Wolverine V3 TE GIP→HID driver.
// Protocol reference: python/wolverine.py (verified against the real controller).

#include <os/log.h>

#include <DriverKit/IOLib.h>
#include <DriverKit/OSData.h>
#include <DriverKit/OSString.h>
#include <DriverKit/OSNumber.h>
#include <DriverKit/OSDictionary.h>
#include <DriverKit/IOBufferMemoryDescriptor.h>
#include <USBDriverKit/IOUSBHostInterface.h>
#include <USBDriverKit/IOUSBHostPipe.h>
#include <HIDDriverKit/IOHIDDeviceTypes.h>

#include "RazerWolverineDriver.h"
#include "GIP.h"
#include "HIDReportDescriptor.h"

#define WLOG(fmt, ...) os_log(OS_LOG_DEFAULT, "openwolverine: " fmt, ##__VA_ARGS__)

static const uint8_t kEndpointIn  = 0x81;
static const uint8_t kEndpointOut = 0x01;

// Init burst stages, driven one write at a time from WriteComplete
// (single interrupt OUT pipe — writes must be strictly serialized).
enum InitStage : uint8_t {
    kInitIdle = 0,
    kInitPowerOnSent,
    kInitLedSent,
    kInitDone,
};

struct PendingPacket {
    uint8_t bytes[kGIPMaxPacket];
    uint32_t length;
    bool valid;
};

struct RazerWolverineDriver_IVars {
    IOUSBHostInterface *interface;
    IOUSBHostPipe *inPipe;
    IOUSBHostPipe *outPipe;
    IOBufferMemoryDescriptor *inBuffer;
    IOBufferMemoryDescriptor *outBuffer;
    IOBufferMemoryDescriptor *reportBuffer;
    uint8_t *inData;
    uint8_t *outData;
    uint8_t *reportData;
    OSAction *readAction;
    OSAction *writeAction;
    uint8_t seq;
    uint8_t initStage;
    bool writeBusy;
    PendingPacket pending;
    bool guideDown;
    WolverineHIDReport report;
};

// ---------------------------------------------------------------- helpers

static void hexdump(char *out, size_t outLen, const uint8_t *data, uint32_t len)
{
    static const char digits[] = "0123456789abcdef";
    size_t pos = 0;
    for (uint32_t i = 0; i < len && pos + 3 < outLen; i++) {
        if (i) out[pos++] = ' ';
        out[pos++] = digits[data[i] >> 4];
        out[pos++] = digits[data[i] & 0x0F];
    }
    out[pos] = '\0';
}

// Serialize writes: send now if idle, else park in the 1-deep pending slot.
static kern_return_t gipQueueWrite(RazerWolverineDriver_IVars *iv, const uint8_t *pkt, uint32_t len)
{
    if (len > kGIPMaxPacket) {
        return kIOReturnBadArgument;
    }
    if (iv->writeBusy) {
        if (iv->pending.valid) {
            WLOG("write queue overflow — dropping packet cmd=0x%02x", pkt[0]);
            return kIOReturnBusy;
        }
        memcpy(iv->pending.bytes, pkt, len);
        iv->pending.length = len;
        iv->pending.valid = true;
        return kIOReturnSuccess;
    }
    memcpy(iv->outData, pkt, len);
    iv->writeBusy = true;
    kern_return_t ret = iv->outPipe->AsyncIO(iv->outBuffer, len, iv->writeAction, 0);
    if (ret != kIOReturnSuccess) {
        iv->writeBusy = false;
        WLOG("AsyncIO write failed: 0x%08x", ret);
    }
    return ret;
}

// GIP packet: [command, flags, sequence, payload_len, ...payload]
static kern_return_t gipSend(RazerWolverineDriver_IVars *iv, uint8_t cmd, uint8_t flags,
                             const uint8_t *payload, uint8_t payloadLen)
{
    uint8_t pkt[kGIPMaxPacket];
    iv->seq = (uint8_t)(iv->seq + 1);
    if (iv->seq == 0) iv->seq = 1;
    pkt[0] = cmd;
    pkt[1] = flags;
    pkt[2] = iv->seq;
    pkt[3] = payloadLen;
    memcpy(pkt + 4, payload, payloadLen);
    return gipQueueWrite(iv, pkt, 4u + payloadLen);
}

// Byte-exact port of python _ack (wolverine.py:201); echoes the incoming sequence.
static void gipSendAck(RazerWolverineDriver_IVars *iv, const uint8_t *data)
{
    uint8_t pkt[13] = {
        kGIPCmdAck, kGIPFlagInternal, data[2], 0x09,
        0x00, data[0], 0x20, data[3], 0x00, 0x00, 0x00, 0x00, 0x00,
    };
    gipQueueWrite(iv, pkt, sizeof(pkt));
}

static const uint8_t kPowerOnPayload[] = { 0x00 };
static const uint8_t kLedPayload[]     = { 0x00, 0x01, 0x14 };  // xpad-style LED-on quirk

// ---------------------------------------------------------------- lifecycle

bool RazerWolverineDriver::init()
{
    if (!super::init()) {
        return false;
    }
    ivars = IONewZero(RazerWolverineDriver_IVars, 1);
    if (!ivars) {
        return false;
    }
    ivars->report.hat = 8;  // hat centered
    WLOG("init");
    return true;
}

void RazerWolverineDriver::free()
{
    WLOG("free");
    IOSafeDeleteNULL(ivars, RazerWolverineDriver_IVars, 1);
    super::free();
}

// Releases everything handleStart acquired. Mandatory on failure: a leaked
// interface Open leaves the USB device node stuck in termination (busy)
// forever, wedging all future matching until reboot.
static void teardownUSB(RazerWolverineDriver *self, RazerWolverineDriver_IVars *iv)
{
    OSSafeReleaseNULL(iv->readAction);
    OSSafeReleaseNULL(iv->writeAction);
    OSSafeReleaseNULL(iv->inBuffer);
    OSSafeReleaseNULL(iv->outBuffer);
    OSSafeReleaseNULL(iv->reportBuffer);
    OSSafeReleaseNULL(iv->inPipe);
    OSSafeReleaseNULL(iv->outPipe);
    if (iv->interface) {
        iv->interface->Close(self, 0);
        OSSafeReleaseNULL(iv->interface);
    }
}

bool RazerWolverineDriver::handleStart(IOService *provider)
{
    if (!super::handleStart(provider)) {
        WLOG("super::handleStart failed");
        return false;
    }

    ivars->interface = OSDynamicCast(IOUSBHostInterface, provider);
    if (!ivars->interface) {
        WLOG("provider is not an IOUSBHostInterface");
        return false;
    }
    ivars->interface->retain();

    // Both of the Wolverine's interfaces carry the FF/47/D0 triple, so the
    // personality matches interface 1 (GIP audio) too. Reject it before Open —
    // adding bInterfaceNumber to the personality breaks matching outright.
    {
        OSContainer *prop = nullptr;
        if (ivars->interface->SearchProperty("bInterfaceNumber", "IOService", 0, &prop) == kIOReturnSuccess) {
            OSNumber *num = OSDynamicCast(OSNumber, prop);
            uint32_t interfaceNumber = num ? num->unsigned32BitValue() : 0xFF;
            OSSafeReleaseNULL(prop);
            if (interfaceNumber != 0) {
                WLOG("skipping interface %u (GIP data is interface 0)", interfaceNumber);
                OSSafeReleaseNULL(ivars->interface);
                return false;
            }
        }
    }

    kern_return_t ret = ivars->interface->Open(this, 0, nullptr);
    if (ret != kIOReturnSuccess) {
        WLOG("interface Open failed: 0x%08x", ret);
        OSSafeReleaseNULL(ivars->interface);
        return false;
    }
    WLOG("interface opened");

    ret = ivars->interface->CopyPipe(kEndpointIn, &ivars->inPipe);
    if (ret != kIOReturnSuccess || !ivars->inPipe) {
        WLOG("CopyPipe(0x81 IN) failed: 0x%08x", ret);
        teardownUSB(this, ivars);
        return false;
    }
    ret = ivars->interface->CopyPipe(kEndpointOut, &ivars->outPipe);
    if (ret != kIOReturnSuccess || !ivars->outPipe) {
        WLOG("CopyPipe(0x01 OUT) failed: 0x%08x", ret);
        teardownUSB(this, ivars);
        return false;
    }
    WLOG("pipes 0x81/0x01 acquired");

    IOAddressSegment range;

    // InOut: kIOMemoryDirectionOut buffers map read-only into the dext, and the
    // memcpy staging outgoing packets SIGBUSes (verified via crash report).
    ret = ivars->interface->CreateIOBuffer(kIOMemoryDirectionInOut, kGIPMaxPacket, &ivars->inBuffer);
    if (ret != kIOReturnSuccess) {
        WLOG("CreateIOBuffer(in) failed: 0x%08x", ret);
        teardownUSB(this, ivars);
        return false;
    }
    ivars->inBuffer->GetAddressRange(&range);
    ivars->inData = (uint8_t *)range.address;

    ret = ivars->interface->CreateIOBuffer(kIOMemoryDirectionInOut, kGIPMaxPacket, &ivars->outBuffer);
    if (ret != kIOReturnSuccess) {
        WLOG("CreateIOBuffer(out) failed: 0x%08x", ret);
        teardownUSB(this, ivars);
        return false;
    }
    ivars->outBuffer->GetAddressRange(&range);
    ivars->outData = (uint8_t *)range.address;

    ret = IOBufferMemoryDescriptor::Create(kIOMemoryDirectionInOut,
                                           sizeof(WolverineHIDReport), 0, &ivars->reportBuffer);
    if (ret != kIOReturnSuccess) {
        WLOG("report buffer Create failed: 0x%08x", ret);
        teardownUSB(this, ivars);
        return false;
    }
    ivars->reportBuffer->GetAddressRange(&range);
    ivars->reportData = (uint8_t *)range.address;

    ret = CreateActionReadComplete(0, &ivars->readAction);
    if (ret != kIOReturnSuccess) {
        WLOG("CreateActionReadComplete failed: 0x%08x", ret);
        teardownUSB(this, ivars);
        return false;
    }
    ret = CreateActionWriteComplete(0, &ivars->writeAction);
    if (ret != kIOReturnSuccess) {
        WLOG("CreateActionWriteComplete failed: 0x%08x", ret);
        teardownUSB(this, ivars);
        return false;
    }

    // Arm the read loop first so the 03 20 heartbeat reply isn't missed,
    // then start the init burst (power-on → LED quirk → power-on).
    ret = ivars->inPipe->AsyncIO(ivars->inBuffer, kGIPMaxPacket, ivars->readAction, 0);
    if (ret != kIOReturnSuccess) {
        WLOG("initial AsyncIO read failed: 0x%08x", ret);
        teardownUSB(this, ivars);
        return false;
    }

    ivars->initStage = kInitPowerOnSent;
    ret = gipSend(ivars, kGIPCmdPower, kGIPFlagInternal, kPowerOnPayload, sizeof(kPowerOnPayload));
    if (ret != kIOReturnSuccess) {
        WLOG("power-on send failed: 0x%08x", ret);
        teardownUSB(this, ivars);
        return false;
    }

    WLOG("handleStart complete — read loop armed, GIP init sent");
    return true;
}

kern_return_t IMPL(RazerWolverineDriver, Start)
{
    kern_return_t ret = Start(provider, SUPERDISPATCH);
    if (ret != kIOReturnSuccess) {
        WLOG("super Start failed: 0x%08x", ret);
        return ret;
    }
    // IOUserHIDDevice does not register the service itself; without this the
    // AppleUserHIDDevice node stays !registered and no HID stack builds on it.
    ret = RegisterService();
    if (ret != kIOReturnSuccess) {
        WLOG("RegisterService failed: 0x%08x", ret);
        return ret;
    }
    WLOG("Start complete — HID device registered");
    return kIOReturnSuccess;
}

kern_return_t IMPL(RazerWolverineDriver, Stop)
{
    WLOG("Stop");
    if (ivars->inPipe) {
        ivars->inPipe->Abort(0, kIOReturnAborted, nullptr);
    }
    if (ivars->outPipe) {
        ivars->outPipe->Abort(0, kIOReturnAborted, nullptr);
    }
    OSSafeReleaseNULL(ivars->readAction);
    OSSafeReleaseNULL(ivars->writeAction);
    OSSafeReleaseNULL(ivars->inBuffer);
    OSSafeReleaseNULL(ivars->outBuffer);
    OSSafeReleaseNULL(ivars->reportBuffer);
    OSSafeReleaseNULL(ivars->inPipe);
    OSSafeReleaseNULL(ivars->outPipe);
    if (ivars->interface) {
        ivars->interface->Close(this, 0);
        OSSafeReleaseNULL(ivars->interface);
    }
    return Stop(provider, SUPERDISPATCH);
}

// ---------------------------------------------------------------- HID surface

OSDictionary *RazerWolverineDriver::newDeviceDescription(void)
{
    OSDictionary *dict = OSDictionary::withCapacity(8);
    if (!dict) {
        return nullptr;
    }

    struct { const char *key; uint32_t value; } numbers[] = {
        { "VendorID",         0x1532 },
        { "ProductID",        0x0A43 },
        { "VersionNumber",    0x0100 },
        { "PrimaryUsagePage", 0x01 },  // Generic Desktop
        { "PrimaryUsage",     0x05 },  // Game Pad
    };
    for (auto &entry : numbers) {
        OSString *key = OSString::withCString(entry.key);
        OSNumber *num = OSNumber::withNumber(entry.value, 32);
        if (key && num) {
            dict->setObject(key, num);
        }
        OSSafeReleaseNULL(key);
        OSSafeReleaseNULL(num);
    }

    struct { const char *key; const char *value; } strings[] = {
        { "Transport",    "USB" },
        { "Manufacturer", "Razer (openwolverine)" },
        { "Product",      "Razer Wolverine V3 Tournament Edition" },
    };
    for (auto &entry : strings) {
        OSString *key = OSString::withCString(entry.key);
        OSString *str = OSString::withCString(entry.value);
        if (key && str) {
            dict->setObject(key, str);
        }
        OSSafeReleaseNULL(key);
        OSSafeReleaseNULL(str);
    }

    return dict;
}

OSData *RazerWolverineDriver::newReportDescriptor(void)
{
    return OSData::withBytes(kWolverineReportDescriptor, sizeof(kWolverineReportDescriptor));
}

static void postReport(RazerWolverineDriver *self, RazerWolverineDriver_IVars *iv, uint64_t timestamp)
{
    memcpy(iv->reportData, &iv->report, sizeof(WolverineHIDReport));
    if (timestamp == 0) {
        timestamp = mach_absolute_time();
    }
    kern_return_t ret = self->handleReport(timestamp, iv->reportBuffer,
                                           sizeof(WolverineHIDReport),
                                           kIOHIDReportTypeInput, 0);
    if (ret != kIOReturnSuccess) {
        WLOG("handleReport failed: 0x%08x", ret);
    }
}

// ---------------------------------------------------------------- USB completions

void IMPL(RazerWolverineDriver, ReadComplete)
{
    if (status != kIOReturnSuccess) {
        // Unplug/abort: do not re-arm; DriverKit re-matches on replug.
        WLOG("read completed with status 0x%08x — read loop stopped", status);
        return;
    }

    const uint8_t *data = ivars->inData;
    if (actualByteCount >= 4) {
        char hex[3 * kGIPMaxPacket + 1];
        hexdump(hex, sizeof(hex), data, actualByteCount);
        WLOG("rx %{public}s", hex);

        if (data[1] & kGIPFlagNeedsAck) {
            gipSendAck(ivars, data);
        }

        const uint8_t cmd = data[0];
        if (cmd == kGIPCmdInput && actualByteCount >= 18) {
            gip_translate_input(data, &ivars->report, ivars->guideDown);
            postReport(this, ivars, completionTimestamp);
        } else if (cmd == kGIPCmdGuide && actualByteCount >= 5) {
            ivars->guideDown = (data[4] & 0x01) != 0;
            if (ivars->guideDown) {
                ivars->report.buttons |= kBtnGuide;
            } else {
                ivars->report.buttons &= (uint16_t)~kBtnGuide;
            }
            postReport(this, ivars, completionTimestamp);
        } else if (cmd == kGIPCmdAnnounce) {
            // The controller (re)announced itself — it booted after our init
            // burst (hot-plug race). Run the power-on sequence again.
            WLOG("announce received — re-running GIP init");
            ivars->initStage = kInitPowerOnSent;
            gipSend(ivars, kGIPCmdPower, kGIPFlagInternal, kPowerOnPayload, sizeof(kPowerOnPayload));
        } else if (cmd == kGIPCmdStatus) {
            // heartbeat — already hex-logged above
        } else {
            WLOG("unknown GIP command 0x%02x", cmd);
        }
    }

    kern_return_t ret = ivars->inPipe->AsyncIO(ivars->inBuffer, kGIPMaxPacket, ivars->readAction, 0);
    if (ret != kIOReturnSuccess) {
        WLOG("read re-arm failed: 0x%08x", ret);
    }
}

void IMPL(RazerWolverineDriver, WriteComplete)
{
    ivars->writeBusy = false;
    if (status != kIOReturnSuccess) {
        WLOG("write completed with status 0x%08x", status);
    }

    // Continue the init burst before draining any pending packet.
    if (ivars->initStage == kInitPowerOnSent) {
        ivars->initStage = kInitLedSent;
        gipSend(ivars, kGIPCmdLED, kGIPFlagInternal, kLedPayload, sizeof(kLedPayload));
        return;
    }
    if (ivars->initStage == kInitLedSent) {
        ivars->initStage = kInitDone;
        gipSend(ivars, kGIPCmdPower, kGIPFlagInternal, kPowerOnPayload, sizeof(kPowerOnPayload));
        WLOG("GIP init burst complete");
        return;
    }

    if (ivars->pending.valid) {
        ivars->pending.valid = false;
        gipQueueWrite(ivars, ivars->pending.bytes, ivars->pending.length);
    }
}
