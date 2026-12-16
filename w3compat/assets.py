"""Local UTF conversion and append-only data updates for older mod bundles."""
import re
import struct
import xml.etree.ElementTree as ET
import zlib

from .localization import check, number
from .scan import digest
from .script import decode

TEXT = (".xml", ".csv", ".ini")
LIMIT = 16 * 1024 * 1024
FIX_ATTRIBUTES = {"f2fa3efb7694a472b8fa19ca6df36ce5ef9ee6124c0790bb7d79b23d1fafcf83",
                  "130f737c55d1da2e4bdbc34290b9e71bdc1233015303a8b44428ae20e5f26b65"}
FIX_ITEMS = "770a785d0d132e7e7506f87ac941f139d2fcf2a782372cc30a122150d8c88393"


def convert_text(raw, name, god=False):
    check(len(raw) <= LIMIT)
    value, enc, _ = decode(raw)
    if not name.lower().endswith(".xml"):
        return value.encode() if enc != "utf-8" else raw
    check("<!DOCTYPE" not in value.upper() and "<!ENTITY" not in value.upper(), "Unsupported XML declaration")
    if god:
        value = re.sub(r'^[ \t]*<(?:Var|Entry)\b[^\r\n]*\b(?:id|varId)="(?:enableMutagenUnlock|enableFreeResearch)"'
                       r'[^\r\n]*/>[^\r\n]*\r?\n', "", value, flags=re.M)
    def comment(match):
        body = re.sub(r"-{2,}", lambda m: " ".join(m[0]), match[1])
        return "<!--" + body + (" " if body.endswith("-") else "") + "-->"
    value = re.sub(r"<!--(.*?)-->", comment, value, flags=re.S)
    if digest(raw) == FIX_ITEMS:
        value = value.replace("</abilities>", "</abilities>\n<items>", 1)
    if digest(raw) in FIX_ATTRIBUTES:
        def tag(match):
            seen = set()
            def attr(a):
                if a[1] in seen:
                    return ""
                seen.add(a[1])
                return a[0]
            return re.sub(r"""\s+([\w:.-]+)\s*=\s*(?:"[^"]*"|'[^']*')""", attr, match[0])
        value = re.sub(r"""<\w(?:[^<>"']|"[^"]*"|'[^']*')+>""", tag, value)
    if enc == "utf-8" and re.search(r"""encoding\s*=\s*["\x27]utf-8["\x27]""", value[:128], re.I) and not god:
        return raw
    value = re.sub(r"""(<\?xml\b[^?]*\bencoding\s*=\s*["'])[^"']+(["'])""",
                   r"\1UTF-8\2", value, count=1, flags=re.I)
    out = value.encode()
    if enc == "utf-8" and raw.removeprefix(b"\xef\xbb\xbf") == out:
        return raw
    try:
        ET.fromstring(out)
    except ET.ParseError as exc:
        raise ValueError("Could not validate converted XML " + name) from exc
    return out


def _lz4(data, size):
    out = bytearray()
    pos = 0
    def run(n):
        nonlocal pos
        if n == 15:
            while True:
                item = data[pos]
                pos += 1
                n += item
                if item != 255:
                    break
        return n
    while pos < len(data):
        token = data[pos]
        pos += 1
        length = run(token >> 4)
        check(pos + length <= len(data) and len(out) + length <= size)
        out.extend(data[pos:pos + length])
        pos += length
        if pos == len(data):
            break
        distance, = struct.unpack_from("<H", data, pos)
        pos += 2
        length = run(token & 15) + 4
        check(0 < distance <= len(out) and len(out) + length <= size)
        part = out[-distance:][:length]
        out.extend((part * ((length + len(part) - 1) // len(part)))[:length])
    return bytes(out)


def entries(raw):
    check(raw[:8] == b"POTATO70", "Unsupported bundle header")
    length, version = struct.unpack_from("<IH", raw, 16)
    check(version in (3, 5), "Unsupported bundle version")
    stride = 320 if version == 3 else 304
    check(length % stride == 0 and 32 + length <= len(raw) and length <= 32 * 1024 * 1024)
    index = {}
    for pos in range(32, 32 + length, stride):
        name = raw[pos:pos + 256].split(b"\0", 1)[0].decode("utf-8")
        if not name.lower().endswith((*TEXT, ".redswf")):
            continue
        if version == 3:
            size, packed, offset = struct.unpack_from("<III", raw, pos + 276)
            crc, kind = struct.unpack_from("<II", raw, pos + 312)
        else:
            offset, size, packed = struct.unpack_from("<QII", raw, pos + 272)
            kind, = struct.unpack_from("<I", raw, pos + 292)
            crc = None
        check(name not in index and 32 + length <= offset and offset + packed <= len(raw))
        index[name] = (pos, size, offset, packed, kind, crc)
    return version, length, index


def payload(raw, entry):
    _, size, offset, packed, kind, crc = entry
    check(size <= LIMIT and packed <= LIMIT, "Oversized text or movie")
    data = raw[offset:offset + packed]
    if kind == 0:
        result = data
    elif kind == 1:
        try:
            result = zlib.decompressobj().decompress(data, size + 1)
        except zlib.error:
            result = zlib.decompressobj(-15).decompress(data, size + 1)
    elif kind in (4, 5):
        result = _lz4(data, size)
    else:
        raise ValueError("Unsupported compression in mod resource")
    check(len(result) == size and (not crc or zlib.crc32(result) == crc), "Resource checksum or size mismatch")
    return result


def _metadata(raw, bundle, changed, capacity, start):
    check(raw[:8] == b"\x03VTM\x06\0\0\0", "Unsupported metadata.store")
    length, pos = number(raw, 16)
    check(pos + length <= len(raw))
    names = raw[pos:pos + length]
    pos += length
    def name(i):
        stop = names.find(b"\0", i)
        check(stop >= i)
        return names[i:stop].decode()
    arrays = []
    for width in (32, 20, 24, 4, 8, 12, 16):
        n, pos = number(raw, pos)
        check(pos + n * width <= len(raw) and n < 1000000)
        arrays.append(range(pos, pos + n * width, width))
        pos += n * width
    check(pos == len(raw))
    files, records, bundles = arrays[:3]
    def u32(pos):
        return struct.unpack_from("<I", raw, pos)[0]
    ids = [i for i, p in enumerate(bundles) if i and name(u32(p)).lower() == bundle.lower()]
    check(len(ids) == 1, "Missing or ambiguous bundle metadata")
    bid = ids[0]
    out = bytearray(raw)
    owners = {}
    for i, p in enumerate(files):
        if i and name(u32(p)) in changed:
            owners[i] = name(u32(p))
            size, packed, offset = changed[owners[i]]
            struct.pack_into("<II", out, p + 8, packed, size)
            struct.pack_into("<I", out, p + 20, 1)
    check(len(owners) == len(changed) and set(owners.values()) == changed.keys())
    seen = set()
    for p in records:
        fid = u32(p)
        if fid in owners:
            check(u32(p + 4) == bid and u32(p + 16) == 0, "Shared or split resource")
            _, packed, offset = changed[owners[fid]]
            struct.pack_into("<II", out, p + 8, offset, packed)
            seen.add(fid)
    check(seen == owners.keys())
    struct.pack_into("<II", out, bundles[bid] + 12, capacity - start, start)
    for i in (8, 12):
        struct.pack_into("<I", out, i, max(struct.unpack_from("<I", out, p + i)[0] for p in files[1:]))
    return bytes(out)


def patch_bundle(raw, meta, name, updates=None):
    """Never expand a bundle path on disk. Replace only identified data entries."""
    version, length, table = entries(raw)
    replacements = dict(updates or {})
    check(replacements.keys() <= table.keys())
    movies = sum(k.lower().endswith(".redswf") for k in replacements)
    for key, entry in table.items():
        if key not in replacements and key.lower().endswith(TEXT):
            data = payload(raw, entry)
            updated = convert_text(data, key)
            if updated != data:
                replacements[key] = updated
    if not replacements:
        return raw, meta, 0
    check(version == 3 and meta, "Need a v3 bundle and matching metadata.store")
    out, changed = bytearray(raw), {}
    for key, data in replacements.items():
        pos = table[key][0]
        packed = zlib.compress(data, 9)
        offset = (len(out) + 4095) // 4096 * 4096
        out.extend(b"\0" * (offset - len(out)))
        out.extend(packed)
        changed[key] = (len(data), len(packed), offset)
        struct.pack_into("<III", out, pos + 276, *changed[key])
        struct.pack_into("<II", out, pos + 312, zlib.crc32(data), 1)
    capacity = (len(out) + 4095) // 4096 * 4096
    struct.pack_into("<I", out, 8, capacity)
    newmeta = _metadata(meta, name, changed, capacity, 32 + length)
    result = bytes(out)
    final = entries(result)[2]
    check(all(payload(result, final[k]) == v for k, v in replacements.items()), "Bundle round trip failed")
    return result, newmeta, movies
