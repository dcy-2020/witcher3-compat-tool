"""Read legacy mod localization and verify a complete 164 round trip."""
import struct

MAGICS = {0: 0, 0x83496237: 0x73946816, 0x43975139: 0x79321793,
          0x75886138: 0x42791159, 0x45931894: 0x12375973,
          0x23863176: 0x75921975, 0x24987354: 0x21793217,
          0x18796651: 0x42387566, 0x18632176: 0x16875467,
          0x63481486: 0x42386347, 0x42378932: 0x67823218,
          0x54834893: 0x59825646}


def check(condition, message="Malformed or unsupported mod data"):
    if not condition:
        raise ValueError(message)


def number(data, pos):
    first = data[pos]
    check(first <= 128)
    value, shift, more = first & 63, 6, first & 64
    while more:
        check(shift < 35)
        pos += 1
        byte = data[pos]
        value |= (byte & 127) << shift
        shift += 7
        more = byte & 128
    return value, pos + 1


def encode(value):
    check(0 <= value < 2 ** 31)
    result = bytearray([value & 63 | (64 if value >= 64 else 0)])
    value >>= 6
    while value:
        result.append(value & 127 | (128 if value >= 128 else 0))
        value >>= 7
    return bytes(result)


def crypt(data, magic, unit):
    key = (magic >> 8) & 65535
    result = bytearray(data)
    count = len(data) // unit
    for i in range(0, len(data), unit):
        mask = ((count + 1) * key) & 65535
        result[i] ^= mask & 255
        if unit == 2:
            result[i + 1] ^= mask >> 8
        key = ((key << 1) | (key >> 15)) & 65535
    return bytes(result)


def parse(data):
    check(data[:4] == b"RTSW" and len(data) >= 15)
    version, prefix = struct.unpack_from("<IH", data, 4)
    check(version in (162, 163, 164), "Unsupported localization version")
    count, start = number(data, 10)
    check(count < 500000 and start + 12 * count < len(data))
    end = start + 12 * count
    keys, pos = number(data, end)
    check(keys < 500000 and pos + 8 * keys < len(data))
    pos += keys * 8
    size, offset = number(data, pos)
    unit = 1 if version == 164 else 2
    footer = offset + size * unit
    check(footer + 2 <= len(data))
    suffix, = struct.unpack_from("<H", data, footer)
    key = (prefix << 16) | suffix
    check(key in MAGICS, "Unknown localization key")
    rows, total = [], 0
    for i in range(start, end, 12):
        sid, at, n = struct.unpack_from("<III", data, i)
        total += n
        check(at + n <= size and total <= 32 * 1024 * 1024)
        raw = data[offset + at * unit:offset + (at + n) * unit]
        text = crypt(raw, MAGICS[key], unit).decode("utf-8" if unit == 1 else "utf-16-le")
        rows.append((sid, text))
    return key, data[10:start], data[end:pos], rows


def convert_strings(raw):
    check(raw[:4] == b"RTSW" and len(raw) >= 15, "Invalid localization header")
    if raw[4:8] == struct.pack("<I", 164):
        return raw
    model = parse(raw)
    key, count, keys, rows = model
    body, records = bytearray(), bytearray()
    for sid, text in rows:
        data = text.encode("utf-8")
        records.extend(struct.pack("<III", sid, len(body), len(data)))
        body.extend(crypt(data, MAGICS[key], 1))
        body.append(0)
    out = (b"RTSW" + struct.pack("<IH", 164, key >> 16) + count + bytes(records) + keys +
           encode(len(body)) + bytes(body) + struct.pack("<H", key & 65535))
    check(parse(out) == model, "Localization round trip failed")
    return out
