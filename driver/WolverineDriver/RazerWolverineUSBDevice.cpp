#include <os/log.h>

#include <DriverKit/IOLib.h>
#include <USBDriverKit/IOUSBHostDevice.h>

#include "RazerWolverineUSBDevice.h"

#define WLOG(fmt, ...) os_log(OS_LOG_DEFAULT, "openwolverine: usbdevice: " fmt, ##__VA_ARGS__)

struct RazerWolverineUSBDevice_IVars {
    IOUSBHostDevice *device;
};

kern_return_t IMPL(RazerWolverineUSBDevice, Start)
{
    kern_return_t ret = Start(provider, SUPERDISPATCH);
    if (ret != kIOReturnSuccess) {
        WLOG("super Start failed: 0x%08x", ret);
        return ret;
    }

    ivars = IONewZero(RazerWolverineUSBDevice_IVars, 1);
    if (!ivars) {
        return kIOReturnNoMemory;
    }

    ivars->device = OSDynamicCast(IOUSBHostDevice, provider);
    if (!ivars->device) {
        WLOG("provider is not an IOUSBHostDevice");
        return kIOReturnBadArgument;
    }
    ivars->device->retain();

    ret = ivars->device->Open(this, 0, 0);
    if (ret != kIOReturnSuccess) {
        WLOG("device Open failed: 0x%08x", ret);
        return ret;
    }

    // Configuration 1 is the device's only configuration (the Python
    // reference's set_configuration() picked the same one). matchInterfaces=
    // true creates + registers the IOUSBHostInterface nubs so the HID driver
    // personality can match.
    ret = ivars->device->SetConfiguration(1, true);
    if (ret != kIOReturnSuccess) {
        WLOG("SetConfiguration(1) failed: 0x%08x", ret);
        return ret;
    }

    WLOG("configured device, interfaces registered for matching");
    RegisterService();
    return kIOReturnSuccess;
}

kern_return_t IMPL(RazerWolverineUSBDevice, Stop)
{
    WLOG("Stop");
    if (ivars && ivars->device) {
        ivars->device->Close(this, 0);
        OSSafeReleaseNULL(ivars->device);
    }
    IOSafeDeleteNULL(ivars, RazerWolverineUSBDevice_IVars, 1);
    return Stop(provider, SUPERDISPATCH);
}
