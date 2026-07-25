// Razer Wolverine V3 TE GIP→HID driver.
// Protocol reference: python/wolverine.py (verified against the real controller).

#include <os/log.h>

#include <DriverKit/IOLib.h>
#include <DriverKit/OSData.h>
#include <DriverKit/OSString.h>
#include <DriverKit/OSNumber.h>
#include <DriverKit/OSDictionary.h>
#include <DriverKit/IOBufferMemoryDescriptor.h>
#include <DriverKit/IOMemoryMap.h>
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
                                           kGIPMaxPacket, 0, &ivars->reportBuffer);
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

    // Standard identity: present as a wired Xbox Series X pad so gamecontrollerd
    // adopts us natively (PLAN_STANDARD_IDENTITY.md §3.1). Only this virtual HID
    // node is spoofed — the USB device underneath keeps its real Razer IDs.
    struct { const char *key; uint32_t value; } numbers[] = {
        { "VendorID",         0x045E },  // Microsoft — required for GC profile match
        { "ProductID",        0x0B12 },  // Xbox Series X wired
        { "VersionNumber",    0x0511 },
        { "PrimaryUsagePage", 0x01 },    // Generic Desktop
        { "PrimaryUsage",     0x05 },    // Game Pad
        { "OpenWolverine",    1 },       // marker so ioreg/hidutil can tell us from a real pad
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
        { "Manufacturer", "Microsoft" },
        { "Product",      "Controller" },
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

// reportData[0] is the report ID (= GIP command byte), body follows.
static void postReport(RazerWolverineDriver *self, RazerWolverineDriver_IVars *iv,
                       uint64_t timestamp, uint32_t length)
{
    if (timestamp == 0) {
        timestamp = mach_absolute_time();
    }
    // The buffer is kGIPMaxPacket long; without SetLength the kernel sees every
    // report as 64 bytes, which mismatches the descriptor sizes per report ID
    // and gets dropped before reaching any HID client.
    iv->reportBuffer->SetLength(length);
    kern_return_t ret = self->handleReport(timestamp, iv->reportBuffer, length,
                                           kIOHIDReportTypeInput, 0);
    if (ret != kIOReturnSuccess) {
        WLOG("handleReport failed: 0x%08x", ret);
    }
}

// Diagnostic probe: observe whether any consumer (gamecontrollerd's driver in
// WindowServer) tries to prime state via GetReport. Unsupported for now — log
// and defer to the default so we learn what, if anything, is requested.
kern_return_t RazerWolverineDriver::getReport(IOMemoryDescriptor *report,
                                              IOHIDReportType reportType,
                                              IOOptionBits options,
                                              uint32_t completionTimeout,
                                              OSAction *action)
{
    WLOG("getReport type=%u id=0x%02x timeout=%u", (unsigned)reportType,
         (uint8_t)(options & 0xFF), completionTimeout);
    return super::getReport(report, reportType, options, completionTimeout, action);
}

// Host→device output reports. Per the passthrough descriptor these are GIP
// packets minus the command byte (= report ID), so reconstruct and forward to
// the OUT pipe. Log everything: this is also the probe for how the GC framework
// attempts rumble/power on wired pads (open question §7.1 of the plan).
kern_return_t RazerWolverineDriver::setReport(IOMemoryDescriptor *report,
                                              IOHIDReportType reportType,
                                              IOOptionBits options,
                                              uint32_t completionTimeout,
                                              OSAction *action)
{
    const uint8_t reportID = (uint8_t)(options & 0xFF);

    IOMemoryMap *map = nullptr;
    kern_return_t ret = report ? report->CreateMapping(0, 0, 0, 0, 0, &map) : kIOReturnBadArgument;
    if (ret != kIOReturnSuccess || !map) {
        WLOG("setReport: CreateMapping failed: 0x%08x", ret);
        OSSafeReleaseNULL(map);
        return kIOReturnError;
    }
    const uint8_t *bytes = (const uint8_t *)map->GetAddress();
    const uint32_t len = (uint32_t)map->GetLength();

    {
        char hex[3 * kGIPMaxPacket + 1];
        hexdump(hex, sizeof(hex), bytes, len < kGIPMaxPacket ? len : kGIPMaxPacket);
        WLOG("setReport type=%u id=0x%02x len=%u data=%{public}s",
             (unsigned)reportType, reportID, len, hex);
    }

    // Which GIP command is this? Prefer the report ID from options; fall back to
    // the buffer's first byte (the ID-included convention, §7.2 of the plan).
    //
    // kGIPCmdRumble (0x09) is accepted even though our report descriptor does not
    // declare an output report for it. That is deliberate: the descriptor is a
    // byte-exact clone of Apple's Series X one, which declares only 0x01 and 0x05,
    // and changing it would cost us the automatic GameController adoption that makes
    // input work at all. gamecontrollerd will therefore never send 0x09 — but
    // anything that can reach IOHIDDevice::setReport directly can, which is what
    // gives our own tooling rumble for free. See docs/SESSION_2026-07-24.md §6.3.
    //
    // Whether IOHIDFamily actually delivers a setReport for an undeclared report ID
    // is unverified; if it filters upstream of us this branch is simply never taken
    // and a user client is the fallback. Accepting it costs nothing either way.
    uint8_t cmd = 0;
    if (reportID == kGIPCmdAck || reportID == kGIPCmdPower || reportID == kGIPCmdRumble) {
        cmd = reportID;
    } else if (len >= 1 && (bytes[0] == kGIPCmdAck || bytes[0] == kGIPCmdPower ||
                            bytes[0] == kGIPCmdRumble)) {
        cmd = bytes[0];
    }

    if (reportType != kIOHIDReportTypeOutput || cmd == 0 || len < 1 || len > kGIPMaxPacket) {
        WLOG("setReport: unhandled (type=%u cmd=0x%02x len=%u)", (unsigned)reportType, cmd, len);
        OSSafeReleaseNULL(map);
        return kIOReturnUnsupported;
    }

    uint8_t pkt[kGIPMaxPacket];
    uint32_t pktLen;
    if (bytes[0] == cmd) {
        // Buffer already carries the report ID / command byte.
        pktLen = len;
        memcpy(pkt, bytes, pktLen);
    } else {
        pkt[0] = cmd;
        pktLen = (len < kGIPMaxPacket) ? len + 1 : kGIPMaxPacket;
        memcpy(pkt + 1, bytes, pktLen - 1);
    }
    OSSafeReleaseNULL(map);

    // ⚠️ Double-ACK watch: we ACK guide packets in-dext too (the controller
    // needs it with no HID consumer attached). Host acks are logged above.
    //
    // gipQueueWrite only *enqueues*: it returns kIOReturnBusy when the 1-deep
    // pending slot is already full (packet dropped) or propagates an AsyncIO
    // failure. Reporting success then would tell the host its power-on landed
    // when it never reached the wire, and it would never retry — so surface the
    // failure. gamecontrollerd's power-on arrives right after start, exactly
    // when the init burst may still be in flight, so this path is reachable.
    kern_return_t queued = gipQueueWrite(ivars, pkt, pktLen);
    if (queued != kIOReturnSuccess) {
        // Error return: the HID stack completes the request itself with this
        // status — the same contract the "unhandled" path above relies on — so
        // do NOT also call CompleteReport, that would double-complete.
        WLOG("setReport: queue failed for cmd=0x%02x: 0x%08x", cmd, queued);
        return queued;
    }

    if (action) {
        CompleteReport(action, kIOReturnSuccess, len);
    }
    return kIOReturnSuccess;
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
        if (cmd == kGIPCmdInput && actualByteCount >= 19) {
            // Reframe to the real Series X input report: 4-byte header with the
            // length rewritten to Series X's 15-byte payload, plus the first 15
            // payload bytes. 19 bytes total = descriptor report 0x20 count 18
            // (the body) + 1 report-ID byte.
            //
            // This size is not cosmetic: gamecontrollerd picks its decoder from
            // the spoofed PID (0x0B12 = Series X) and silently discards any 0x20
            // report that isn't 19 bytes. Publishing the One S 18-byte shape here
            // is what made macOS adopt us as a GCXboxGamepad yet report no
            // element values (see HIDReportDescriptor.h).
            //
            // Bonus: payload byte 14 (packet byte 18) carries Share, so Share
            // *does* fit a faithful Series X clone — the old 14-byte framing is
            // what dropped it.
            //
            // The Wolverine's remaining tail (payload bytes 15-31) is discarded,
            // as a real pad has no equivalent. Across the whole corpus — 2510
            // 0x20 packets in traces/*.gip — no byte at packet index >= 19 is
            // ever non-zero, so nothing observable is lost. Note this is NOT yet
            // established for the paddles specifically: traces/paddles.gip holds
            // only 5 reports with a single distinct non-zero state (b4=0x40),
            // suggesting the onboard profile remaps paddles onto face buttons
            // rather than the tail. Re-capture with the paddles unmapped before
            // treating the paddle question as closed.
            ivars->reportData[0] = kGIPCmdInput;
            ivars->reportData[1] = data[1];   // flags
            ivars->reportData[2] = data[2];   // sequence
            ivars->reportData[3] = 0x0F;      // len: 15, not the Wolverine's 0x20
            memcpy(ivars->reportData + 4, data + 4, 15);
            postReport(this, ivars, completionTimestamp, 19);
        } else if (cmd == kGIPCmdGuide && actualByteCount >= 6) {
            // Forward the 0x07 packet verbatim — consumers track guide state
            // from these themselves, as they do for real pads.
            memcpy(ivars->reportData, data, 6);
            postReport(this, ivars, completionTimestamp, 6);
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
