"""In-memory adb transport for replaying the synthetic SIM-A001 order fixture."""
import hashlib
import re
import struct
import xml.etree.ElementTree as ET
import zlib


PACKAGE = "cn.example.orders"
BASE_APK = "/data/app/cn.example.orders/base.apk"
ORDER = "SIM-A001"
ROW_BOUNDS = (16, 135, 304, 189)


def screenshot(detail):
    """Render a reproducible 320×640 synthetic frame using PNG truecolor scanlines."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    width, height = 320, 640
    left, top, right, bottom = ROW_BOUNDS
    background = b"\xf8\xf8\xf8"
    highlight = b"\x27\x82\x53" if detail else b"\x36\x68\xa8"
    plain = b"\0" + background * width
    bar = b"\0" + background * left + highlight * (right - left) + background * (width - right)
    pixels = plain * top + bar * (bottom - top) + plain * (height - bottom)
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(pixels)) + chunk(b"IEND", b"")


class SimulatedAdb:
    """Use one instance per run. The only input is the adb argument sequence."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.detail = False
        self.dumps = {}

    def _xml(self):
        root = ET.Element("hierarchy", rotation="0")
        def label(resource, value, bounds, clickable):
            ET.SubElement(root, "node", {
                "class": "android.widget.TextView", "package": PACKAGE, "text": value,
                "resource-id": PACKAGE + ":id/" + resource, "bounds": bounds,
                "clickable": clickable, "enabled": "true", "visible-to-user": "true",
            })

        if not self.detail:
            label("title", "查询订单", "[16,20][304,76]", "false")
        left, top, right, bottom = ROW_BOUNDS
        label("detail_number" if self.detail else "order_SIM_A001", ORDER,
              f"[{left},{top}][{right},{bottom}]", "false" if self.detail else "true")
        return ET.tostring(root, encoding="utf-8", xml_declaration=True)

    def __call__(self, *args, timeout=30):
        if args == ("devices",):
            return b"List of devices attached\nSIM-01\tdevice\n"
        if args[:2] != ("-s", "SIM-01"):
            raise RuntimeError("模拟设备只接受明确指定的 SIM-01")
        command = args[2:]
        if command in (("shell", "dumpsys", "window", "windows"), ("shell", "dumpsys", "window")):
            activity = "Detail" if self.detail else "Home"
            return f"mCurrentFocus=Window{{f123 u0 {PACKAGE}/.{activity}}}\n".encode()
        if command == ("shell", "dumpsys", "package", PACKAGE):
            return b"  versionName=1.0\n"
        if command == ("shell", "pm", "path", PACKAGE):
            return f"package:{BASE_APK}\n".encode()
        if command == ("shell", "sha256sum", BASE_APK):
            return f"{hashlib.sha256(b'fixture').hexdigest()}  {BASE_APK}\n".encode()
        if command == ("exec-out", "screencap", "-p"):
            return screenshot(self.detail)
        if len(command) == 5 and command[:3] == ("shell", "input", "tap"):
            x, y = map(int, command[3:])
            left, top, right, bottom = ROW_BOUNDS
            if left <= x < right and top <= y < bottom:
                self.detail = True
            return b""
        if command and re.fullmatch(r"/data/local/tmp/p0-[0-9a-f]{32}\.xml", command[-1]):
            path = command[-1]
            if command[:-1] == ("shell", "uiautomator", "dump"):
                self.dumps[path] = self._xml()  # Preserve the frame captured at dump time.
                return f"UI hierarchy dumped to: {path}\n".encode()
            if command[:-1] == ("exec-out", "cat"):
                if path not in self.dumps:
                    raise RuntimeError("模拟设备上没有该次导出的 XML")
                return self.dumps[path]
            if command[:-1] == ("shell", "rm", "-f"):
                self.dumps.pop(path, None)
                return b""
        raise RuntimeError("订单查询模拟样本不支持该 adb 操作")
