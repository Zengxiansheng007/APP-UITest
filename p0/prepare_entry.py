"""Select a pilot and compare current evidence against its recoverable starting point."""
from pathlib import Path
import hashlib
import struct
import zlib
from uuid import uuid4
from . import device


def validate_screenshot(png):
    """Check PNG chunks and the complete scanline stream before retaining an Android capture."""
    if not png.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("截图缺少 PNG 文件头")
    index = 8
    expected_size = None
    decoded_size = 0
    stream = zlib.decompressobj()
    while index + 12 <= len(png):
        size = int.from_bytes(png[index:index+4], "big")
        kind = png[index+4:index+8]
        end = index + 8 + size
        if end+4 > len(png) or zlib.crc32(png[index+4:end]) != int.from_bytes(png[end:end+4], "big"):
            raise ValueError("PNG 数据块被截断或 CRC 校验失败")
        data = png[index+8:end]
        if kind == b"IHDR":
            if index != 8 or size != 13:
                raise ValueError("PNG 图像头的位置或长度无效")
            width, height, depth, color, compression, filtering, interlace = struct.unpack(">IIBBBBB", data)
            channels = {0:1, 2:3, 3:1, 4:2, 6:4}.get(color)
            depths = {0:(1,2,4,8,16), 2:(8,16), 3:(1,2,4,8), 4:(8,16), 6:(8,16)}
            if (not width or not height or not channels or depth not in depths[color]
                    or compression or filtering or interlace not in (0,1)):
                raise ValueError("PNG 图像头中的尺寸或颜色格式无效")
            passes = ([(0,0,8,8),(4,0,8,8),(0,4,4,8),(2,0,4,4),(0,2,2,4),(1,0,2,2),(0,1,1,2)]
                      if interlace else [(0,0,1,1)])
            expected_size = 0
            for x, y, dx, dy in passes:
                if x < width and y < height:
                    columns = (width-x+dx-1)//dx
                    rows = (height-y+dy-1)//dy
                    expected_size += rows * (1 + (columns*channels*depth+7)//8)
        elif expected_size is None:
            raise ValueError("PNG 首块必须为图像头")
        elif kind == b"IDAT":
            try:
                while data:
                    decoded_size += len(stream.decompress(data, 1 << 20))
                    if decoded_size > expected_size or stream.unused_data:
                        raise ValueError("PNG 像素数据超出图像范围")
                    data = stream.unconsumed_tail
            except zlib.error as exc:
                raise ValueError("PNG 像素数据解压失败") from exc
        elif kind == b"IEND":
            if size or end+4 != len(png) or not stream.eof or decoded_size != expected_size:
                raise ValueError("PNG 像素或文件结尾不完整")
            return
        index = end+4
    raise ValueError("PNG 文件结尾被截断")


def check(request: dict, *, page_source=None) -> dict:
    kind = request["evidence_kind"]
    if kind not in ("simulated", "live"):
        raise ValueError("请选择 simulated 或 live 证据")
    root = Path(request["root"])
    action = request["action"]
    if action == "bind":
        pilot = device.pilot_record(request["pilot"], kind)
        if (root / "pilot.json").exists() and device.load_pilot(root) != pilot:
            raise ValueError("该目录已绑定另一试点，请为不同绑定使用新目录")
    elif action == "recheck":
        pilot = device.load_pilot(root)
    else:
        raise ValueError("请选择 bind 或 recheck")
    if pilot.get("evidence_kind", "live") != kind:
        raise ValueError("起点核对必须使用已绑定的证据类型")

    differences = []
    if device.apk_digest(pilot["apk"]) != pilot["apk_sha256"]:
        differences.append("APK 文件已变更，请重新绑定")
    if kind == "simulated":
        observed = request["observation"]
    elif page_source is None:
        observed = device.observe(pilot)
    else:
        observed = device.observe(pilot, page_source=page_source)
    if not isinstance(observed, dict) or not isinstance(observed.get("texts"), list):
        raise ValueError("页面观察必须包含可见文字列表 texts")
    if isinstance(observed.get("screenshot"), bytes):
        validate_screenshot(observed["screenshot"])
    differences.extend(device.check_start(pilot, observed))
    context = request.get("context", {})
    for key in ("role", "data", "start_state"):
        if context.get(key) != pilot[key]:
            actual = context.get(key) or "未核对"
            differences.append(f"{device.FIELDS[key]}：预期 {pilot[key]}，实际 {actual}")
    return dict(status="blocked" if differences else "ready", evidence_kind=kind,
                pilot=pilot, observation=observed, differences=differences, recovery=pilot["recovery"])


def capture_start(observed, folder):
    png = observed.get("screenshot")
    if not isinstance(png, bytes):
        return observed
    path = folder.resolve() / "start.png"
    path.write_bytes(png)
    return dict(observed, screenshot=path.name, screenshot_sha256=hashlib.sha256(png).hexdigest())


def run(request: dict) -> dict:
    result = check(request)
    root = Path(request["root"])
    if isinstance(result["observation"].get("screenshot"), bytes):
        folder = root / "preparations" / uuid4().hex
        folder.mkdir(parents=True)
        result.update(attempt=folder.name, observation=capture_start(result["observation"], folder))
    if request["action"] == "bind" and result["status"] == "ready":
        device.persist_binding(root, result["pilot"])
    return result
