"""Check Script Merger membership and XXH32 without trusting paths from XML."""
from pathlib import Path
import struct
import xml.etree.ElementTree as ET

from .paths import SafetyError, reject_links

MASK = 0xffffffff
P1, P2, P3, P4, P5 = 2654435761, 2246822519, 3266489917, 668265263, 374761393


def _rol(x, n):
    x &= MASK
    return ((x << n) | (x >> (32 - n))) & MASK


def xxh32(data):
    """Seed-zero XXH32, returned as unpadded uppercase hex for Script Merger."""
    offset = 0
    if len(data) < 16:
        h = P5
    else:
        lanes = [P1 + P2, P2, 0, -P1]
        while offset + 16 <= len(data):
            for i, v in enumerate(struct.unpack_from("<4I", data, offset)):
                lanes[i] = _rol(lanes[i] + v * P2, 13) * P1 & MASK
            offset += 16
        h = sum(_rol(v, r) for v, r in zip(lanes, [1, 7, 12, 18]))
    h = (h + len(data)) & MASK
    while offset + 4 <= len(data):
        h = _rol(h + struct.unpack_from("<I", data, offset)[0] * P3, 17) * P4 & MASK
        offset += 4
    for v in data[offset:]:
        h = _rol(h + v * P5, 11) * P1 & MASK
    h = ((h ^ (h >> 15)) * P2) & MASK
    h = ((h ^ (h >> 13)) * P3) & MASK
    return format(h ^ (h >> 16), "X")


def inventory(path):
    if path is None:
        return {}
    path = reject_links(Path(path))
    if path.stat().st_size > 8 * 1024 * 1024:
        raise SafetyError("Oversized Script Merger inventory")
    xml = path.read_bytes().decode("utf-8-sig")
    if "<!DOCTYPE" in xml.upper() or "<!ENTITY" in xml.upper():
        raise SafetyError("Unsupported XML declaration")
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as error:
        raise SafetyError("Invalid merge inventory XML") from error
    if root.tag != "MergeInventory":
        raise SafetyError("Expected a Script Merger MergeInventory")
    records = {}
    for node in root.findall("Merge"):
        key = node.findtext("RelativePath", "").replace("\\", "/").casefold()
        if not key.endswith(".ws"):
            continue
        output = node.findtext("MergedModName", "").casefold()
        names = node.findall("IncludedMod")
        sources = {(n.text or "").casefold(): n.get("Hash", "").upper() for n in names}
        if (key in records or len(sources) != len(names) or not sources or "" in sources
                or not output or output in sources or any(s in ("", ".", "..") for s in key.split("/"))):
            raise SafetyError("Invalid or repeated Script Merger entry")
        records[key] = (output, sources)
    return records


def audit(groups, records):
    """Compare only script paths already enumerated from disk. Never open an XML-supplied path."""
    rows = []
    for key in sorted(groups.keys() | records.keys()):
        members = groups.get(key, [])
        if len(members) < 2 and key not in records:
            continue
        output, expected = records.get(key, ("", {}))
        by_name = {x["path"].split("/")[1].casefold(): x for x in members}
        issues = []
        if key not in records:
            issues.append("no_inventory_entry")
        elif (len(by_name) != len(members) or set(by_name) != {output, *expected}
              or any(not m["path"].startswith("Mods/") for m in members)):
            issues.append("membership_mismatch")
        checks = 0
        for name, value in expected.items():
            if name in by_name:
                if by_name[name].get("xxh32") != value:
                    issues.append("source_hash_mismatch")
                else:
                    checks += 1
        if any(m["status"] in ("conflict", "manual", "no_base", "removed", "unknown_origin") for m in members):
            issues.append("review_whole_group")
        if any(m["activation"] != "selected" for m in members):
            issues.append("config_review")
        rows.append(dict(script=key, issues=sorted(set(issues)), sources=len(expected),
                         matched_sources=checks, output=by_name.get(output, {}).get("path"),
                         needs_refresh=any("candidate_sha256" in m for m in members)))
    return rows
