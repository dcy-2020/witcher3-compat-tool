"""Adapt an identified font patch and SmoothGUI using local stock resources."""
import re
import struct
import zlib

from .assets import entries, payload
from .localization import check
from .paths import reject_links
from .scan import digest

STOCK = {
    "r4gui.bundle": "0ba2f28421f021de01afba972754d286c815fe96911b276746614b3cfe5cc671",
    "startup.bundle": "3b9b883dc40fe6883f5a820e6ef50de54222b04c8c20faf15fb01a5a4a8cf6c0",
    "xml.bundle": "fb854d08873984fbe204b7bda66563b71a54a5e163d8e36de9d90e281cd82a63",
}


def _stock(root, name):
    path = reject_links(root / "content/content0/bundles" / name)
    check(path.is_file() and path.stat().st_size <= 128 * 1024 * 1024, "Missing 5.02 " + name)
    raw = path.read_bytes()
    check(digest(raw) == STOCK[name], "Unknown 5.02 " + name)
    return raw, entries(raw)[2]


def _fonts(root, active):
    for owner, expected in (
        ("modcnfont", "829550719a4c1b1aa2c880f387ab34aba128b84cba97f595b5baedbc8cc4b1eb"),
        ("modzhfont", "41955a16328add9253b811c947393cc4777e5a55ca92cd0ed41a2e44be55c03c"),
    ):
        check(owner in active, "Missing companion font")
        path = reject_links(root / active[owner] / "content/codebayin.bundle")
        check(path.is_file() and path.stat().st_size < 24 * 1024 * 1024
              and digest(path.read_bytes()) == expected, "Font revision mismatch")
    raw, table = _stock(root, "xml.bundle")
    key = r"gameplay\gui_new\fonts.xml"
    check(key in table)
    text = payload(raw, table[key]).decode("utf-8-sig")
    for lang, family in (("CN", "AR UDJingXiHeiG30 DB"), ("ZH", "PMingLiU")):
        pattern = r'(<lang\s+name="' + lang + r'"[^>]*>)(.*?)(</lang>)'
        def replace(m):
            body = re.sub(r'(<(?:NormalFont|ItalicFont|BoldFont)\b[^>]*\bfont=")[^"]*(")',
                          lambda tag: tag[1] + family + tag[2], m[2])
            return m[1] + re.sub(r'(<CreditsFont\b[^>]*\bfont=")[^"]*(")', r'\1PF Din Text Cond Pro\2', body) + m[3]
        text, count = re.subn(pattern, replace, text, flags=re.S)
        check(count == 1)
    check(digest(text.encode()) == "6b172e02d84f9e453be52a8d2237557cb3b23c25f27035f9437e42bcd46eb25b")
    return {key: text.encode()}


def _movie(raw):
    found = []
    for m in re.finditer(b"CFX", raw):
        pos = m.start()
        if pos < 4 or pos + 8 >= len(raw) or raw[pos + 3] > 32:
            continue
        dec = zlib.decompressobj()
        try:
            data = dec.decompress(raw[pos + 8:], 32 * 1024 * 1024)
        except zlib.error:
            continue
        end = len(raw) - len(dec.unused_data)
        if not dec.eof or not data or struct.unpack_from("<I", raw, pos - 4)[0] != end - pos:
            continue
        offset = (12 + 4 * (data[0] >> 3)) // 8
        check(offset + 2 <= len(data))
        found.append((pos, end, data, offset))
    check(len(found) == 1, "Ambiguous movie payload")
    return found[0]


def _tables(raw):
    check(raw[:8] == b"CR2W\xa4\0\0\0" and struct.unpack_from("<II", raw, 24) == (len(raw), len(raw)))
    header = bytearray(raw[:160])
    struct.pack_into("<I", header, 32, 0xDEADBEEF)
    check(zlib.crc32(header) == struct.unpack_from("<I", raw, 32)[0])
    tables = []
    for i, width in enumerate((1, 8, 8, 16, 24, 0, 0, 0, 0, 0)):
        start, count, crc = struct.unpack_from("<III", raw, 40 + i * 12)
        end = start + width * count
        if count:
            check(width and end <= len(raw) and zlib.crc32(raw[start:end]) == crc)
        tables.append((start, end))
    start, end = tables[4]
    for i in range(start, end, 24):
        size, offset, _, crc = struct.unpack_from("<IIII", raw, i + 8)
        check(offset + size <= len(raw) and zlib.crc32(raw[offset:offset + size]) == crc)
    return tables


def frame_rate(native, old):
    """Rebuild one 164 container. Transfer only the two fixed-point FPS bytes."""
    tables = _tables(native)
    pos, end, body, offset = _movie(native)
    _, _, original, at = _movie(old)
    fps = original[at:at + 2]
    check(0 < int.from_bytes(fps, "little") <= 255 * 256)
    if body[offset:offset + 2] == fps:
        return native
    changed = body[:offset] + fps + body[offset + 2:]
    packed = zlib.compress(changed, 9)
    result = bytearray(native[:pos + 8] + packed + native[end:])
    delta = len(result) - len(native)
    struct.pack_into("<I", result, pos - 4, len(packed) + 8)
    check(all(stop <= pos - 4 for start, stop in tables if start != stop))
    start, stop = tables[4]
    owners = 0
    for i in range(start, stop, 24):
        size, where = struct.unpack_from("<II", native, i + 8)
        if where <= pos - 4 and end <= where + size:
            owners += 1
            size += delta
        elif where >= end:
            where += delta
        else:
            check(where + size <= pos - 4)
        struct.pack_into("<II", result, i + 8, size, where)
        struct.pack_into("<I", result, i + 20, zlib.crc32(result[where:where + size]))
    check(owners == 1)
    struct.pack_into("<I", result, 96, zlib.crc32(result[start:stop]))
    struct.pack_into("<III", result, 24, len(result), len(result), 0xDEADBEEF)
    struct.pack_into("<I", result, 32, zlib.crc32(result[:160]))
    _tables(result)
    check(_movie(result)[2] == changed)
    return bytes(result)


def resources(root, name, raw, active):
    if name == "modoldversionfontpatch":
        return _fonts(root, active)
    source = entries(raw)[2]
    smooth = name == "modsmoothgui"
    wanted = {k for k in source if k.endswith(".redswf")}
    check(len(wanted) == (42 if smooth else 2))
    updates = {}
    for filename in (("r4gui.bundle", "startup.bundle") if smooth else ("r4gui.bundle",)):
        native, index = _stock(root, filename)
        for key in wanted & index.keys():
            movie = payload(native, index[key])
            check(movie[:8] == b"CR2W\xa4\0\0\0")
            updates[key] = frame_rate(movie, payload(raw, source[key])) if smooth else movie
    check(updates.keys() == wanted)
    return updates
