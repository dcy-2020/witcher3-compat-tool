"""Combine script results, owner failures and merge membership before writing anything."""
from collections import defaultdict
import re
import xml.etree.ElementTree as ET

from .inventory import xxh32
from .migration import REVIEW
from .paths import SafetyError, safe_relative
from .profiles import _recipe, index
from .rebase import MASK, normal
from .scan import digest
from .script import decode, pair_delimiters, tokenize

MERGED = "mod0000_mergedfiles"
SSS = {"modz_sss6", "mody_sss6_gui_menu"}
SUBSTITUTES = {
    "modz_sss6": "Extra slots, paging and old mutations conflict with the 5.02 skill tree",
    "mody_sss6_gui_menu": "Settings for the old Slots Slots SLOTS skill tree",
    "modsmoothgui": "Old SmoothGUI movies. Use native menu timing",
    "modoldversionfontpatch": "Legacy font definitions. Use stock fonts",
}
LINKS = {
    "modmagicspells": {"modmagicspellsquestrewards", "modmagicspellsrevamped_mod", "magicspellsrevamped",
                       "modmagicspellsnewloc", "modmagicspellsnewloc2", "modmagicspellsnewlocmenu",
                       "modmagicspellsoldloc", "dlc_ritualdaggermagicspells"},
    "modfriendlymeditation": {"modfriendlymeditation_cn"},
    "modwitcherlorecollection": {"modwitcherlorecollection_cn", "dlcwitcherlorecollection"},
    "modrandomencountersreworked": {"dlcmodrandomencountersreworked"},
    "modnighttoremember": {"dlcnighttoremember"},
    "modamm": {"dlcamm", "dlcammhorse"},
    "modz_sss6": {"mody_sss6_gui_menu"},
}


def owner(rel):
    return rel.split("/")[1].casefold()


def fingerprint(key, raw):
    return digest((key + "\n" + digest(normal(decode(raw)[0]).encode())).encode())


def _utf8(raw):
    text, enc, _ = decode(raw)
    return text.encode() if enc != "utf-8" else raw


class Selection:
    def __init__(self, root, active, records, warnings):
        self.root, self.active, self.records, self.warnings = root, active, records, warnings
        self.disabled, self.parked, self.changes, self.created = {}, {}, {}, {}
        self.groups = defaultdict(dict)
        self.detached = set()
        self.unverified = set()
        self.cleaned = set()
        self.sss = False
        self.outputs = {MERGED, *(v[0] for v in records.values() if v[0].startswith("mod") and "merged" in v[0])}

    def exclude(self, name, reason):
        if name in self.active:
            self.disabled.setdefault(name, reason)

    def block(self, row, reason):
        rel = row["path"]
        if owner(rel) in self.outputs:
            self.parked[rel] = reason
        else:
            self.exclude(owner(rel), row["script"] + " / " + reason)

    def plan_scripts(self, report, review, natives):
        data = index()["auto"]
        rows = report["files"]
        self.sss = (any(owner(row["path"]) in SSS and row["status"] in REVIEW for row in rows)
                    or any(data["retire"].get(row.get("sha256")) == [owner(row["path"]), row["script"]]
                           for row in rows))
        if self.sss:
            for name in SSS:
                self.exclude(name, SUBSTITUTES[name])
            self.warnings.append("Native skill tree selected. SSS extensions and the old GodMode mutation unlock "
                                 "and free research controls are unavailable. Test on a separate save.")
        anchors = {}
        for row in rows:
            rel, key = row["path"], row["script"]
            name, checksum = owner(rel), row.get("sha256")
            self.groups[key][name] = row
            anchors[name, key] = checksum
            if name in self.disabled:
                continue
            if row["activation"] != "selected":
                self.exclude(name, "Ambiguous activation in mods.settings")
                continue
            if not checksum:
                self.block(row, "Input could not be inspected")
                continue
            if self.sss and data["retire"].get(checksum) == [name, key]:
                self.parked[rel] = "Remove old skill tree hook and use the native menu"
                continue
            raw = safe_relative(self.root, rel, writable=True).read_bytes()
            if digest(raw) != checksum:
                raise SafetyError("Script changed: " + rel)
            candidate, reason = None, row.get("rule", "UTF-8 script encoding")
            port = data["ports"].get(checksum)
            if port and port[0] == name and (not port[1] or self.sss):
                target = natives[key].read_bytes() if key in natives else None
                candidate = _recipe(port[2], key, raw, target)
                if candidate is not None:
                    reason = "Verified merge without SSS" if port[1] else "Verified 5.02 adapter"
                    if port[1]:
                        self.cleaned.add(key)
            if candidate is None and row.get("candidate_sha256"):
                candidate = safe_relative(review / "candidate", rel).read_bytes()
                if digest(candidate) != row["candidate_sha256"]:
                    raise SafetyError("Generated candidate changed")
            if candidate is None and row["status"] in REVIEW:
                self.block(row, row.get("reason", row["status"]))
                continue
            try:
                updated = _utf8(candidate if candidate is not None else raw)
                if b"GetMarketingProxy" in updated and re.search(r"\bGetMarketingProxy\s*\(", MASK.sub(" ", decode(updated)[0])):
                    self.block(row, "Obsolete GetMarketingProxy reference")
                    continue
                if row["status"] not in ("reviewed_keep", "matches_target"):
                    text = normal(decode(updated)[0])
                    if row["status"] == "custom_unchecked":
                        pair_delimiters(tokenize(text))
                        self.unverified.add(rel)
                    if self.sss and re.search(r"\b(?:SSS_|modSSS_|SlotsSlotsSlots)\w*", MASK.sub(" ", text), re.I):
                        self.block(row, "References the disabled SSS skill tree")
                        continue
            except ValueError as error:
                self.block(row, str(error))
                continue
            if updated != raw:
                self.changes[rel] = (updated, reason, checksum)
        for name, anchor, checksum, path, recipe in data["add"]:
            key = path.casefold()
            if (anchors.get((name, anchor)) != checksum or name in self.disabled or key in self.groups
                    or key not in natives):
                continue
            rel = self.active[name] + "/content/scripts/" + path
            if safe_relative(self.root, rel, writable=True).exists():
                continue
            raw = natives[key].read_bytes()
            result = _recipe(recipe, key, raw, raw)
            if result:
                self.created[rel] = _utf8(result)

    def settle(self):
        """Never keep a stale combined override after a provider was withdrawn."""
        again = True
        while again:
            before = len(self.disabled), len(self.parked)
            for parent, linked in LINKS.items():
                if parent in self.disabled:
                    for name in linked:
                        self.exclude(name, "Requires " + parent)
            for key, group in self.groups.items():
                outputs = set(group) & self.outputs
                recorded, sources = self.records.get(key, (None, {}))
                if recorded in group and recorded not in outputs:
                    self.exclude(recorded, "Unrecognized merger output for " + key)
                valid = {n for n in group if n not in self.disabled and group[n]["path"] not in self.parked}
                live = valid - outputs
                missing = set(sources) - live
                bad_hash = any(group[n].get("xxh32") != sources[n] for n in live & set(sources))
                if missing and key in self.cleaned and missing <= SSS:
                    missing = set()
                stale = (bool(missing) or bad_hash or (bool(sources) and bool(live - sources.keys()))
                         or bool((set(group) - outputs - valid) - (SSS if key in self.cleaned else set())))
                if len(outputs) > 1 or stale:
                    for output in outputs:
                        self.parked.setdefault(group[output]["path"], "Missing, disabled or changed merge source")
                output_active = any(n in valid and group[n]["path"] not in self.parked for n in outputs)
                if not output_active and len(live) > 1:
                    for name in live:
                        self.exclude(name, "Unresolved overlapping scripts in " + key + " without a usable merge")
                if recorded and (not output_active or recorded not in valid):
                    self.detached.add(key)
            again = before != (len(self.disabled), len(self.parked))

    def update_inventory(self, raw):
        tree = ET.fromstring(raw.decode("utf-8-sig"))
        changed = False
        for node in list(tree.findall("Merge")):
            key = node.findtext("RelativePath", "").replace("\\", "/").casefold()
            if key not in self.groups or key not in self.records:
                continue
            if key in self.detached:
                tree.remove(node)
                changed = True
                continue
            for entry in list(node.findall("IncludedMod")):
                name = (entry.text or "").casefold()
                row = self.groups[key].get(name)
                if name in self.disabled or not row or row["path"] in self.parked:
                    node.remove(entry)
                    changed = True
                elif row["path"] in self.changes:
                    new = xxh32(self.changes[row["path"]][0])
                    if new != entry.get("Hash", "").upper():
                        entry.set("Hash", new)
                        changed = True
            if not node.findall("IncludedMod"):
                tree.remove(node)
                changed = True
        return ET.tostring(tree, encoding="utf-8", xml_declaration=True) if changed else raw

    def emit(self, plan):
        for name, reason in sorted(self.disabled.items()):
            plan.add(self.active[name], "disable", reason)
        for rel, reason in sorted(self.parked.items()):
            if owner(rel) not in self.disabled:
                key = "/".join(rel.split("/")[4:]).casefold()
                plan.add(rel, "park", reason, expected=self.groups[key][owner(rel)]["sha256"])
        for rel, (new, reason, checksum) in sorted(self.changes.items()):
            if owner(rel) not in self.disabled and rel not in self.parked:
                plan.add(rel, "write", reason, new, checksum)
        for rel, new in sorted(self.created.items()):
            if owner(rel) not in self.disabled:
                plan.add(rel, "create", "5.02 menu routing adapter", new)
