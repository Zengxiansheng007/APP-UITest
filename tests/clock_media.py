"""Add one synthetic camera metadata packet to a generated MP4 for transport tests."""
from struct import pack, unpack_from


def box(kind, data):
    return pack(">I4s", len(data)+8, kind) + data


def children(data):
    pos = 0
    while pos < len(data):
        size, kind = unpack_from(">I4s", data, pos)
        if size < 8:
            raise ValueError("unsupported fixture box")
        yield kind, data[pos+8:pos+size]
        pos += size


def metadata_video(source, destination, stamps):
    data = source.read_bytes()
    moov = dict(children(data))[b"moov"]
    track = dict(children(dict(children(moov))[b"trak"]))
    header = bytearray(track[b"tkhd"])
    header[12:16] = pack(">I", 2)  # Version 0 track ID, after creation and modification times.
    mdhd = dict(children(track[b"mdia"]))[b"mdhd"]
    payload = b"#VV1NSC0PET1ME!#" + pack("<I",len(stamps)) + pack(f"<{len(stamps)}Q", *stamps)
    def table(kind, *values):
        return box(kind, pack(">"+"I"*len(values), *values))
    entry = box(b"gpmd", bytes(6)+pack(">H",1))
    stbl = (box(b"stsd", pack(">II",0,1)+entry) + table(b"stts",0,1,1,1)
            + table(b"stsc",0,1,1,1,1) + table(b"stsz",0,len(payload),1)
            + table(b"stco",0,1,len(data)+8))
    original_minf = dict(children(dict(children(track[b"mdia"]))[b"minf"]))
    handler = box(b"hdlr", bytes(8)+b"meta"+bytes(12)+b"Frame clock\0")
    minf = box(b"minf", table(b"nmhd",0)+box(b"dinf",original_minf[b"dinf"])+box(b"stbl",stbl))
    metadata = box(b"trak", box(b"tkhd",header)+box(b"mdia", box(b"mdhd",mdhd)+handler+minf))
    original = b"".join(box(b"free" if k == b"moov" else k,v) for k,v in children(data))
    destination.write_bytes(original+box(b"mdat",payload)+box(b"moov",moov+metadata))
