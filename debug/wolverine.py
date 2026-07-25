"""Userspace driver + live input tester for the Razer Wolverine V3 (wired, GIP protocol).

Backends, tried in order unless --backend is given:
  usb  - talk raw GIP over libusb/pyusb (the "real driver" path)
  hid  - read HID reports via hidapi, if macOS exposes the pad as HID
  gc   - Apple GameController framework via pyobjc (works whenever macOS
         itself recognizes the pad; no USB claiming fight)

Usage:
  uv run wolverine.py [--backend usb|hid|gc] [--raw]
  sudo .venv/bin/python wolverine.py --backend usb   # if claiming needs root
"""

import argparse
import struct
import sys
import time

RAZER_VID = 0x1532
GIP_SIG = (0xFF, 0x47, 0xD0)

# GIP commands
CMD_ACK = 0x01
CMD_ANNOUNCE = 0x02
CMD_STATUS = 0x03
CMD_IDENTIFY = 0x04
CMD_POWER = 0x05
CMD_GUIDE = 0x07
CMD_LED = 0x0A
CMD_INPUT = 0x20

FLAG_INTERNAL = 0x20
FLAG_NEEDS_ACK = 0x10


class PadState:
    """Controller state shared by all backends, rendered by draw()."""

    BUTTONS = ["A", "B", "X", "Y", "LB", "RB", "L3", "R3", "Menu", "View", "Guide"]

    def __init__(self):
        self.buttons = {name: False for name in self.BUTTONS}
        self.dpad = {"Up": False, "Down": False, "Left": False, "Right": False}
        self.lt = 0.0  # normalized 0..1
        self.rt = 0.0
        self.lx = self.ly = self.rx = self.ry = 0.0  # normalized -1..1
        self.packets = 0
        self.last_raw = ""
        self.unknown = {}  # cmd -> last hex dump (for reverse-engineering M1-M4 etc.)


def draw(state, backend_name):
    def btn(name):
        label = f" {name} "
        return f"\x1b[7m{label}\x1b[0m" if state.buttons.get(name) else label

    def dpad(name, glyph):
        return f"\x1b[7m {glyph} \x1b[0m" if state.dpad[name] else f" {glyph} "

    def bar(value, width=20):
        filled = int(round(value * width))
        return "█" * filled + "·" * (width - filled)

    lines = [
        f"openwolverine input tester   backend: {backend_name}   packets: {state.packets}",
        "",
        f"  {btn('A')}{btn('B')}{btn('X')}{btn('Y')}   {btn('LB')}{btn('RB')}   "
        f"{btn('L3')}{btn('R3')}   {btn('Menu')}{btn('View')}{btn('Guide')}",
        "",
        f"  D-pad: {dpad('Up', '▲')}{dpad('Down', '▼')}{dpad('Left', '◀')}{dpad('Right', '▶')}",
        "",
        f"  LT [{bar(state.lt)}] {state.lt:5.2f}    RT [{bar(state.rt)}] {state.rt:5.2f}",
        "",
        f"  Left stick  ({state.lx:+.3f}, {state.ly:+.3f})    Right stick ({state.rx:+.3f}, {state.ry:+.3f})",
        "",
        f"  last packet: {state.last_raw}",
    ]
    for cmd, dump in sorted(state.unknown.items()):
        lines.append(f"  unknown cmd 0x{cmd:02x}: {dump}")
    lines.append("")
    lines.append("  Ctrl-C to quit")
    out = "\x1b[H" + "\x1b[2K\n".join(lines) + "\x1b[0J"
    sys.stdout.write(out)
    sys.stdout.flush()


# ---------------------------------------------------------------- usb backend


def parse_gip_input(state, data):
    """Standard GIP input report 0x20: 4-byte header + >=14-byte payload."""
    if len(data) < 18:
        return
    b0, b1 = data[4], data[5]
    state.buttons["Menu"] = bool(b0 & 0x04)
    state.buttons["View"] = bool(b0 & 0x08)
    state.buttons["A"] = bool(b0 & 0x10)
    state.buttons["B"] = bool(b0 & 0x20)
    state.buttons["X"] = bool(b0 & 0x40)
    state.buttons["Y"] = bool(b0 & 0x80)
    state.dpad["Up"] = bool(b1 & 0x01)
    state.dpad["Down"] = bool(b1 & 0x02)
    state.dpad["Left"] = bool(b1 & 0x04)
    state.dpad["Right"] = bool(b1 & 0x08)
    state.buttons["LB"] = bool(b1 & 0x10)
    state.buttons["RB"] = bool(b1 & 0x20)
    state.buttons["L3"] = bool(b1 & 0x40)
    state.buttons["R3"] = bool(b1 & 0x80)
    lt, rt, lx, ly, rx, ry = struct.unpack_from("<HHhhhh", data, 6)
    state.lt = lt / 1023.0
    state.rt = rt / 1023.0
    state.lx = lx / 32767.0
    state.ly = ly / 32767.0
    state.rx = rx / 32767.0
    state.ry = ry / 32767.0


class UsbBackend:
    name = "usb (GIP over libusb)"

    def __init__(self):
        import usb.core
        import usb.util
        import usb.backend.libusb1

        self.usb = usb
        backend = usb.backend.libusb1.get_backend() or usb.backend.libusb1.get_backend(
            find_library=lambda x: "/opt/homebrew/lib/libusb-1.0.0.dylib"
        )
        if backend is None:
            raise RuntimeError("libusb backend not found (brew install libusb)")

        self.dev, self.intf = self._find_gip_device(backend)
        self.seq = 0
        self._claim()
        self.ep_in, self.ep_out = self._find_endpoints()
        self._power_on()

    def _find_gip_device(self, backend):
        usb = self.usb
        for dev in usb.core.find(find_all=True, backend=backend):
            try:
                configs = list(dev)
            except usb.core.USBError:
                continue
            for cfg in configs:
                for intf in cfg:
                    sig = (intf.bInterfaceClass, intf.bInterfaceSubClass, intf.bInterfaceProtocol)
                    if sig == GIP_SIG and intf.bAlternateSetting == 0:
                        return dev, intf
        raise RuntimeError("no GIP interface found on the bus (is the controller plugged in, in Xbox mode?)")

    def _claim(self):
        usb = self.usb
        try:
            self.dev.set_configuration()
        except usb.core.USBError:
            pass  # already configured by the OS driver
        try:
            usb.util.claim_interface(self.dev, self.intf.bInterfaceNumber)
        except usb.core.USBError as exc:
            if exc.errno in (13, None) or "Access" in str(exc):
                # macOS driver holds the device; a privileged reset+claim can capture it
                try:
                    self.dev.reset()
                    usb.util.claim_interface(self.dev, self.intf.bInterfaceNumber)
                    return
                except usb.core.USBError:
                    pass
                raise RuntimeError(
                    "claim failed (macOS driver owns the device). "
                    "Retry with: sudo .venv/bin/python wolverine.py --backend usb"
                ) from exc
            raise

    def _find_endpoints(self):
        usb = self.usb
        ep_in = ep_out = None
        for ep in self.intf:
            if (ep.bmAttributes & 0x3) != usb.util.ENDPOINT_TYPE_INTR:
                continue
            if ep.bEndpointAddress & 0x80:
                ep_in = ep_in or ep
            else:
                ep_out = ep_out or ep
        if ep_in is None or ep_out is None:
            raise RuntimeError("GIP interface missing interrupt endpoints")
        return ep_in, ep_out

    def _send(self, cmd, flags, payload):
        self.seq = (self.seq + 1) & 0xFF or 1
        pkt = bytes([cmd, flags, self.seq, len(payload)]) + bytes(payload)
        self.ep_out.write(pkt)

    def _power_on(self):
        self._send(CMD_POWER, FLAG_INTERNAL, [0x00])
        # third-party init quirk (xpad PDP-style): LED on + repeat power-on
        self._send(CMD_LED, FLAG_INTERNAL, [0x00, 0x01, 0x14])
        self._send(CMD_POWER, FLAG_INTERNAL, [0x00])

    def _ack(self, data):
        cmd, seq, length = data[0], data[2], data[3]
        payload = bytes([0x00, cmd, 0x20, length, 0x00, 0x00, 0x00, 0x00, 0x00])
        pkt = bytes([CMD_ACK, FLAG_INTERNAL, seq, len(payload)]) + payload
        self.ep_out.write(pkt)

    def poll(self, state):
        usb = self.usb
        try:
            data = bytes(self.ep_in.read(self.ep_in.wMaxPacketSize, timeout=250))
        except usb.core.USBTimeoutError:
            return
        except usb.core.USBError as exc:
            if exc.errno == 60 or "time" in str(exc).lower():
                return
            raise
        if not data:
            return
        state.packets += 1
        state.last_raw = data.hex(" ")
        cmd = data[0]
        if data[1] & FLAG_NEEDS_ACK:
            self._ack(data)
        if cmd == CMD_INPUT:
            parse_gip_input(state, data)
        elif cmd == CMD_GUIDE and len(data) >= 5:
            state.buttons["Guide"] = bool(data[4])
        elif cmd in (CMD_ANNOUNCE, CMD_STATUS):
            pass  # housekeeping
        else:
            state.unknown[cmd] = data.hex(" ")

    def close(self, state):
        usb = self.usb
        try:
            usb.util.release_interface(self.dev, self.intf.bInterfaceNumber)
        except Exception:
            pass
        usb.util.dispose_resources(self.dev)


# ---------------------------------------------------------------- hid backend


class HidBackend:
    name = "hid (hidapi)"

    def __init__(self):
        import hid

        # The dext publishes under a spoofed Xbox Series X identity
        # (plans/PLAN_STANDARD_IDENTITY.md); older builds used the Razer IDs.
        infos = [i for i in hid.enumerate()
                 if i["vendor_id"] == RAZER_VID
                 or (i["vendor_id"], i["product_id"]) == (0x045E, 0x0B12)]
        if not infos:
            raise RuntimeError("no Razer/openwolverine HID device exposed by macOS")
        info = infos[0]
        self.dev = hid.device()
        self.dev.open_path(info["path"])
        self.dev.set_nonblocking(True)
        print(f"opened HID: {info.get('product_string')}")

    def poll(self, state):
        data = self.dev.read(64)
        if not data:
            time.sleep(0.005)
            return
        data = bytes(data)
        state.packets += 1
        state.last_raw = data.hex(" ")
        # HID gamepad layouts vary; show raw and try GIP-ish parse if it matches
        if data[0] == CMD_INPUT:
            parse_gip_input(state, data)
        else:
            state.unknown[data[0]] = data.hex(" ")

    def close(self, state):
        self.dev.close()


# ----------------------------------------------------------------- gc backend


class GcBackend:
    name = "gc (Apple GameController framework)"

    def __init__(self):
        import GameController  # pyobjc
        from Foundation import NSRunLoop, NSDate

        self.GC = GameController
        self.runloop = NSRunLoop.currentRunLoop()
        self.NSDate = NSDate
        # let the framework discover already-connected controllers
        deadline = time.time() + 3.0
        while time.time() < deadline:
            self._spin(0.1)
            if list(GameController.GCController.controllers()):
                break
        self.pad = None
        controllers = list(GameController.GCController.controllers())
        if not controllers:
            raise RuntimeError("GameController framework sees no controller")
        self.controller = controllers[0]
        self.pad = self.controller.extendedGamepad()
        if self.pad is None:
            raise RuntimeError("controller has no extendedGamepad profile")
        print(f"GC controller: {self.controller.vendorName()}")

    def _spin(self, seconds):
        self.runloop.runUntilDate_(self.NSDate.dateWithTimeIntervalSinceNow_(seconds))

    def poll(self, state):
        self._spin(0.016)
        p = self.pad
        state.packets += 1
        state.buttons["A"] = bool(p.buttonA().isPressed())
        state.buttons["B"] = bool(p.buttonB().isPressed())
        state.buttons["X"] = bool(p.buttonX().isPressed())
        state.buttons["Y"] = bool(p.buttonY().isPressed())
        state.buttons["LB"] = bool(p.leftShoulder().isPressed())
        state.buttons["RB"] = bool(p.rightShoulder().isPressed())
        state.buttons["Menu"] = bool(p.buttonMenu().isPressed())
        opts = p.buttonOptions()
        state.buttons["View"] = bool(opts.isPressed()) if opts else False
        home = p.buttonHome()
        state.buttons["Guide"] = bool(home.isPressed()) if home else False
        ls, rs = p.leftThumbstickButton(), p.rightThumbstickButton()
        state.buttons["L3"] = bool(ls.isPressed()) if ls else False
        state.buttons["R3"] = bool(rs.isPressed()) if rs else False
        state.dpad["Up"] = bool(p.dpad().up().isPressed())
        state.dpad["Down"] = bool(p.dpad().down().isPressed())
        state.dpad["Left"] = bool(p.dpad().left().isPressed())
        state.dpad["Right"] = bool(p.dpad().right().isPressed())
        state.lt = float(p.leftTrigger().value())
        state.rt = float(p.rightTrigger().value())
        state.lx = float(p.leftThumbstick().xAxis().value())
        state.ly = float(p.leftThumbstick().yAxis().value())
        state.rx = float(p.rightThumbstick().xAxis().value())
        state.ry = float(p.rightThumbstick().yAxis().value())
        state.last_raw = "(state via GameController framework, no raw packets)"

    def close(self, state):
        pass


# ----------------------------------------------------------------------- main


BACKENDS = {"usb": UsbBackend, "hid": HidBackend, "gc": GcBackend}


def open_backend(choice):
    order = [choice] if choice else ["usb", "hid", "gc"]
    errors = []
    for key in order:
        try:
            backend = BACKENDS[key]()
            return backend
        except Exception as exc:
            errors.append(f"  {key}: {exc}")
    sys.exit("No backend could open the controller:\n" + "\n".join(errors))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=BACKENDS, help="force a backend (default: auto)")
    parser.add_argument("--raw", action="store_true", help="print raw packets instead of the TUI")
    args = parser.parse_args()

    backend = open_backend(args.backend)
    state = PadState()
    print(f"backend: {backend.name}")

    if not args.raw:
        sys.stdout.write("\x1b[2J\x1b[H\x1b[?25l")
    last_draw = 0.0
    try:
        while True:
            backend.poll(state)
            if args.raw:
                if state.last_raw:
                    print(f"[{state.packets}] {state.last_raw}")
                    state.last_raw = ""
            else:
                now = time.time()
                if now - last_draw > 0.03:
                    draw(state, backend.name)
                    last_draw = now
    except KeyboardInterrupt:
        pass
    finally:
        if not args.raw:
            sys.stdout.write("\x1b[?25h\n")
        backend.close(state)
        print("bye")


if __name__ == "__main__":
    main()
