"""Enumerate USB devices and identify the Razer Wolverine V3 GIP interface.

Prints every USB device with its interfaces and endpoints, and flags:
  - Razer devices (VID 0x1532)
  - GIP interfaces  (class 0xFF, subclass 0x47, protocol 0xD0) -> Xbox One/Series protocol
  - XInput interfaces (class 0xFF, subclass 0x5D, protocol 0x01) -> Xbox 360 protocol
"""

import sys

import usb.core
import usb.util
import usb.backend.libusb1

RAZER_VID = 0x1532
GIP_SIG = (0xFF, 0x47, 0xD0)
XINPUT_SIG = (0xFF, 0x5D, 0x01)


def get_backend():
    backend = usb.backend.libusb1.get_backend()
    if backend is None:
        backend = usb.backend.libusb1.get_backend(
            find_library=lambda x: "/opt/homebrew/lib/libusb-1.0.0.dylib"
        )
    if backend is None:
        sys.exit("libusb backend not found — is libusb installed? (brew install libusb)")
    return backend


def safe_string(dev, index):
    if not index:
        return None
    try:
        return usb.util.get_string(dev, index)
    except Exception:
        return None  # reading strings needs device access we may not have


def ep_dir(addr):
    return "IN " if addr & 0x80 else "OUT"


def main():
    devices = list(usb.core.find(find_all=True, backend=get_backend()))
    if not devices:
        sys.exit("No USB devices visible to libusb at all.")

    found_targets = []
    for dev in devices:
        is_razer = dev.idVendor == RAZER_VID
        manufacturer = safe_string(dev, dev.iManufacturer)
        product = safe_string(dev, dev.iProduct)
        tag = "  <-- RAZER" if is_razer else ""
        name = " ".join(filter(None, [manufacturer, product])) or "(no strings readable)"
        print(f"{dev.idVendor:04x}:{dev.idProduct:04x}  {name}{tag}")

        try:
            configs = list(dev)
        except usb.core.USBError as exc:
            print(f"    (cannot read config descriptors: {exc})")
            continue

        for cfg in configs:
            for intf in cfg:
                sig = (intf.bInterfaceClass, intf.bInterfaceSubClass, intf.bInterfaceProtocol)
                label = ""
                if sig == GIP_SIG:
                    label = "  <== GIP (Xbox One/Series protocol)"
                elif sig == XINPUT_SIG:
                    label = "  <== XINPUT (Xbox 360 protocol)"
                if is_razer or label:
                    print(
                        f"    intf {intf.bInterfaceNumber} alt {intf.bAlternateSetting}: "
                        f"class {sig[0]:02x}/{sig[1]:02x}/{sig[2]:02x}{label}"
                    )
                    for ep in intf:
                        xfer = ep.bmAttributes & 0x3
                        xfer_name = ["ctrl", "iso", "bulk", "intr"][xfer]
                        print(
                            f"        ep 0x{ep.bEndpointAddress:02x} {ep_dir(ep.bEndpointAddress)} "
                            f"{xfer_name} maxpkt {ep.wMaxPacketSize}"
                        )
                if label and intf.bAlternateSetting == 0:
                    found_targets.append((dev, intf, sig))

    print()
    if not found_targets:
        print("No GIP/XInput interface found.")
        print("If the controller is plugged in but absent above, macOS may be hiding it,")
        print("or check the mode switch on the controller (set to Xbox mode) and the cable (data-capable).")
        return

    for dev, intf, sig in found_targets:
        proto = "GIP" if sig == GIP_SIG else "XInput"
        print(
            f"TARGET: {dev.idVendor:04x}:{dev.idProduct:04x} interface {intf.bInterfaceNumber} ({proto})"
        )


if __name__ == "__main__":
    main()
