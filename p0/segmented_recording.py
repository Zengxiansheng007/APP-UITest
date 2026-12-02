"""Seal remuxed Android recording parts with a matched per-frame Winscope data stream."""
from hashlib import sha256
from struct import pack, unpack_from
import subprocess

from .record_entry import decoder, video_info

MAGIC = b"#VV1NSC0PET1ME!#"


def track(video, request):
    proc = subprocess.run([decoder(request), "-nostdin", "-v", "error", "-i", str(video),
                           "-map", "0:d:0", "-c", "copy", "-f", "data", "-"], capture_output=True, timeout=180,
                          creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    if proc.returncode:
        return ()
    data = proc.stdout
    if not data.startswith(MAGIC):
        return ()
    if len(data) < 20:
        raise ValueError("分段帧时钟截断")
    count, = unpack_from("<I", data, 16)
    if not count or len(data) != 20+8*count:
        raise ValueError("分段帧时钟样本数无效")
    return unpack_from(f"<{count}Q", data, 20)


def pixels(video, request):
    proc = subprocess.run([decoder(request), "-nostdin", "-v", "error", "-xerror", "-i", str(video),
                           "-map", "0:v:0", "-vsync", "0", "-f", "framehash", "-hash", "sha256", "-"],
                          capture_output=True, check=True, timeout=600,
                          creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    return [line.rsplit(b",",1)[-1].strip() for line in proc.stdout.splitlines() if not line.startswith(b"#")]


def box(kind, data):
    return pack(">I4s", len(data)+8, kind) + data


def children(data):
    pos = 0
    while pos < len(data):
        size, kind = unpack_from(">I4s", data, pos)
        if not 8 <= size <= len(data)-pos:
            raise ValueError("不支持的 MP4 元数据布局")
        yield kind, data[pos+8:pos+size]
        pos += size


def table(kind, *values):
    return box(kind, pack(">"+"I"*len(values), *values))


def add_track(video, stamps):
    """Extend the newly remuxed, single-track MP4 without moving existing video chunks."""
    payload = MAGIC + pack("<I",len(stamps)) + pack(f"<{len(stamps)}Q", *stamps)
    with video.open("r+b") as stream:
        length = stream.seek(0,2)
        pos = 0
        while pos + 8 <= length:
            stream.seek(pos)
            size, kind = unpack_from(">I4s", stream.read(8))
            if not 8 <= size <= length-pos:
                raise ValueError("不支持的合并视频封装")
            if kind == b"moov":
                moov = stream.read(size-8)
                break
            pos += size
        else:
            raise ValueError("合并视频缺少 moov")
        tracks = [data for kind,data in children(moov) if kind == b"trak"]
        if len(tracks) != 1 or length+8 >= 2**32:
            raise ValueError("不支持的合并视频轨道数或文件大小")
        original = dict(children(tracks[0]))
        header = bytearray(original[b"tkhd"])
        if header[0] != 0 or unpack_from(">I",header,12)[0] != 1:
            raise ValueError("不支持的合并视频轨道头")
        header[12:16] = pack(">I",2)
        mdia = dict(children(original[b"mdia"]))
        minf = dict(children(mdia[b"minf"]))
        entry = box(b"mett", bytes(6)+pack(">H",1)+b"\x00application/octet-stream\x00")
        stbl = (box(b"stsd",pack(">II",0,1)+entry) + table(b"stts",0,1,1,1)
                + table(b"stsc",0,1,1,1,1) + table(b"stsz",0,len(payload),1)
                + table(b"stco",0,1,length+8))
        handler = box(b"hdlr", bytes(8)+b"meta"+bytes(12)+b"Android frame clock\0")
        minfo = box(b"minf", table(b"nmhd",0)+box(b"dinf",minf[b"dinf"])+box(b"stbl",stbl))
        meta = box(b"trak",box(b"tkhd",header)+box(b"mdia",box(b"mdhd",mdia[b"mdhd"])+handler+minfo))
        updated = b"".join(box(k,v[:-4]+pack(">I",3) if k==b"mvhd" else v) for k,v in children(moov))
        stream.seek(length)
        stream.write(box(b"mdat",payload)+box(b"moov",updated+meta))
        stream.seek(pos+4)
        stream.write(b"free")


def seal(video, sources, tracks, timeline, request):
    stamps = sum((tuple(s) for s in tracks), ())
    add_track(video, stamps)
    if track(video, request) != stamps:
        raise ValueError("合并成品的帧时钟回读不一致")
    times = video_info(video, request, include_times=True)["times"]
    if len(times) != len(stamps) or any(abs((s-stamps[0])/1000-(t-times[0])) > 2 for s,t in zip(stamps,times)):
        raise ValueError("合并成品帧号或呈现时间与分段时钟不一致")
    hashes = pixels(video, request)
    index = 0
    for path, native, part in zip(sources, tracks, timeline):
        frames = pixels(path, request)
        if len(frames) != len(native) or frames != hashes[index:index+len(native)]:
            raise ValueError("合并成品帧像素与同序原片不符")
        part.update(first_frame=index, frame_count=len(native), pixel_chain_sha256=sha256(b"".join(frames)).hexdigest(),
                    first_elapsed_us=native[0], last_elapsed_us=native[-1])
        index += len(native)
    if len(hashes) != index:
        raise ValueError("合并成品含额外帧")
    return times
