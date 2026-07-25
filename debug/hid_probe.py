#!/usr/bin/env python3
"""Deep HID diagnostics for the openwolverine node (ctypes, public IOKit APIs).

Answers two questions hidapi can't:
  1. Is some other client holding the device seized (exclusive)?
     -> IOHIDDeviceOpen(kIOHIDOptionsTypeSeizeDevice) fails with 0xe00002c5
        (kIOReturnExclusiveAccess) if so.
  2. Do the kernel's element values update when controls are pressed?
     -> IOHIDDeviceGetValue on the report-0x20 input element reflects
        handleReport processing even if queue delivery to clients is broken.

Run:  uv run python hid_probe.py [seconds]
"""
import ctypes as C
import ctypes.util
import sys
import time

iokit = C.CDLL("/System/Library/Frameworks/IOKit.framework/IOKit")
cf = C.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")

CFIndex = C.c_long
cf.CFNumberCreate.restype = C.c_void_p
cf.CFNumberCreate.argtypes = [C.c_void_p, CFIndex, C.c_void_p]
cf.CFStringCreateWithCString.restype = C.c_void_p
cf.CFStringCreateWithCString.argtypes = [C.c_void_p, C.c_char_p, C.c_uint32]
cf.CFDictionaryCreateMutable.restype = C.c_void_p
cf.CFDictionaryCreateMutable.argtypes = [C.c_void_p, CFIndex, C.c_void_p, C.c_void_p]
cf.CFDictionarySetValue.argtypes = [C.c_void_p, C.c_void_p, C.c_void_p]
cf.CFArrayGetCount.restype = CFIndex
cf.CFArrayGetCount.argtypes = [C.c_void_p]
cf.CFArrayGetValueAtIndex.restype = C.c_void_p
cf.CFArrayGetValueAtIndex.argtypes = [C.c_void_p, CFIndex]
cf.CFSetGetCount.restype = CFIndex
cf.CFSetGetCount.argtypes = [C.c_void_p]
cf.CFSetGetValues.argtypes = [C.c_void_p, C.POINTER(C.c_void_p)]
cf.CFRunLoopRunInMode.restype = C.c_int32
cf.CFRunLoopRunInMode.argtypes = [C.c_void_p, C.c_double, C.c_bool]
cf.CFRunLoopGetCurrent.restype = C.c_void_p

kCFAllocator = None
kCFRunLoopDefaultMode = C.c_void_p.in_dll(cf, "kCFRunLoopDefaultMode")

iokit.IOHIDManagerCreate.restype = C.c_void_p
iokit.IOHIDManagerCreate.argtypes = [C.c_void_p, C.c_uint32]
iokit.IOHIDManagerSetDeviceMatching.argtypes = [C.c_void_p, C.c_void_p]
iokit.IOHIDManagerCopyDevices.restype = C.c_void_p
iokit.IOHIDManagerCopyDevices.argtypes = [C.c_void_p]
iokit.IOHIDDeviceOpen.restype = C.c_uint32
iokit.IOHIDDeviceOpen.argtypes = [C.c_void_p, C.c_uint32]
iokit.IOHIDDeviceClose.restype = C.c_uint32
iokit.IOHIDDeviceClose.argtypes = [C.c_void_p, C.c_uint32]
iokit.IOHIDDeviceCopyMatchingElements.restype = C.c_void_p
iokit.IOHIDDeviceCopyMatchingElements.argtypes = [C.c_void_p, C.c_void_p, C.c_uint32]
iokit.IOHIDElementGetReportID.restype = C.c_uint32
iokit.IOHIDElementGetReportID.argtypes = [C.c_void_p]
iokit.IOHIDElementGetType.restype = C.c_uint32
iokit.IOHIDElementGetType.argtypes = [C.c_void_p]
iokit.IOHIDElementGetCookie.restype = C.c_uint32
iokit.IOHIDElementGetCookie.argtypes = [C.c_void_p]
iokit.IOHIDElementGetReportSize.restype = C.c_uint32
iokit.IOHIDElementGetReportSize.argtypes = [C.c_void_p]
iokit.IOHIDDeviceGetValue.restype = C.c_uint32
iokit.IOHIDDeviceGetValue.argtypes = [C.c_void_p, C.c_void_p, C.POINTER(C.c_void_p)]
iokit.IOHIDValueGetLength.restype = CFIndex
iokit.IOHIDValueGetLength.argtypes = [C.c_void_p]
iokit.IOHIDValueGetBytePtr.restype = C.POINTER(C.c_uint8)
iokit.IOHIDValueGetBytePtr.argtypes = [C.c_void_p]
iokit.IOHIDValueGetTimeStamp.restype = C.c_uint64
iokit.IOHIDValueGetTimeStamp.argtypes = [C.c_void_p]
REPORT_CB = C.CFUNCTYPE(None, C.c_void_p, C.c_uint32, C.c_void_p,
                        C.c_uint32, C.c_uint32, C.POINTER(C.c_uint8), CFIndex)

iokit.IOHIDDeviceRegisterInputReportCallback.restype = None
iokit.IOHIDDeviceRegisterInputReportCallback.argtypes = [
    C.c_void_p, C.POINTER(C.c_uint8), CFIndex, REPORT_CB, C.c_void_p]
iokit.IOHIDDeviceScheduleWithRunLoop.restype = None
iokit.IOHIDDeviceScheduleWithRunLoop.argtypes = [C.c_void_p, C.c_void_p, C.c_void_p]

def cfnum(v):
    n = C.c_int32(v)
    return cf.CFNumberCreate(kCFAllocator, 3, C.byref(n))  # 3 = kCFNumberSInt32Type

def cfstr(s):
    return cf.CFStringCreateWithCString(kCFAllocator, s.encode(), 0x08000100)

def main():
    duration = float(sys.argv[1]) if len(sys.argv) > 1 else 15.0

    iokit.IOHIDDeviceGetProperty.restype = C.c_void_p
    iokit.IOHIDDeviceGetProperty.argtypes = [C.c_void_p, C.c_void_p]
    cf.CFNumberGetValue.restype = C.c_bool
    cf.CFNumberGetValue.argtypes = [C.c_void_p, CFIndex, C.c_void_p]

    def num_prop(d, key):
        v = iokit.IOHIDDeviceGetProperty(d, cfstr(key))
        if not v:
            return None
        out = C.c_int32(0)
        cf.CFNumberGetValue(v, 3, C.byref(out))
        return out.value

    mgr = iokit.IOHIDManagerCreate(kCFAllocator, 0)
    iokit.IOHIDManagerSetDeviceMatching(mgr, None)  # match everything, filter below
    devset = iokit.IOHIDManagerCopyDevices(mgr)
    if not devset:
        print("no HID devices"); return
    n = cf.CFSetGetCount(devset)
    buf = (C.c_void_p * n)()
    cf.CFSetGetValues(devset, buf)
    dev = None
    for d in buf:
        if num_prop(d, "VendorID") == 0x045E and num_prop(d, "ProductID") == 0x0B12:
            dev = d
            break
    if not dev:
        print("device 045e:0b12 not found"); return
    print(f"found device (of {n} HID devices)")

    # --- Test 1: seize probe -------------------------------------------------
    kIOHIDOptionsTypeSeizeDevice = 1
    ret = iokit.IOHIDDeviceOpen(dev, kIOHIDOptionsTypeSeizeDevice)
    if ret == 0:
        print("seize-open: SUCCESS -> nobody else holds the device seized")
        iokit.IOHIDDeviceClose(dev, kIOHIDOptionsTypeSeizeDevice)
    else:
        print(f"seize-open: FAILED 0x{ret:08x}"
              f"{' (kIOReturnExclusiveAccess: someone seized it)' if ret == 0xe00002c5 else ''}")

    # --- open normally, register report callback, poll element values --------
    ret = iokit.IOHIDDeviceOpen(dev, 0)
    print(f"normal open: 0x{ret:08x}")

    elems = iokit.IOHIDDeviceCopyMatchingElements(dev, None, 0)
    target = None
    for i in range(cf.CFArrayGetCount(elems)):
        el = cf.CFArrayGetValueAtIndex(elems, i)
        rid = iokit.IOHIDElementGetReportID(el)
        ty = iokit.IOHIDElementGetType(el)
        ck = iokit.IOHIDElementGetCookie(el)
        sz = iokit.IOHIDElementGetReportSize(el)
        print(f"  element cookie={ck} reportID=0x{rid:02x} type={ty} bits={sz}")
        if rid == 0x20 and ty in (1, 2, 3) and sz >= 100:  # the 136-bit input blob
            target = el

    counts = {"reports": 0}
    def on_report(ctx, result, sender, rtype, rid, data, length):
        counts["reports"] += 1
        if counts["reports"] <= 3:
            b = bytes(data[i] for i in range(min(length, 18)))
            print(f"  REPORT id=0x{rid:02x} len={length} {b.hex(' ')}")
    cb = REPORT_CB(on_report)
    rbuf = (C.c_uint8 * 64)()
    iokit.IOHIDDeviceRegisterInputReportCallback(dev, rbuf, CFIndex(64), cb, None)
    iokit.IOHIDDeviceScheduleWithRunLoop(dev, cf.CFRunLoopGetCurrent(), kCFRunLoopDefaultMode)

    print(f"polling {duration:g}s — PRESS CONTROLS NOW")
    last = None
    ts_first = None
    end = time.time() + duration
    while time.time() < end:
        cf.CFRunLoopRunInMode(kCFRunLoopDefaultMode, 0.05, True)
        if target:
            val = C.c_void_p()
            r = iokit.IOHIDDeviceGetValue(dev, target, C.byref(val))
            if r == 0 and val:
                ln = iokit.IOHIDValueGetLength(val)
                bp = iokit.IOHIDValueGetBytePtr(val)
                ts = iokit.IOHIDValueGetTimeStamp(val)
                b = bytes(bp[i] for i in range(min(ln, 17)))
                if b != last:
                    print(f"  ELEMENT value changed (ts={ts}): {b.hex(' ')}")
                    last = b
                if ts_first is None:
                    ts_first = ts
    print(f"done: {counts['reports']} reports via callback; "
          f"element polling {'saw changes' if last else 'saw nothing'}")

if __name__ == "__main__":
    main()
