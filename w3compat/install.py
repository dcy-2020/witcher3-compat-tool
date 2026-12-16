"""Re-create a reviewed migration from explicit input paths. Never execute a preview."""
from contextlib import nullcontext
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET

from .inventory import inventory, xxh32
from .migration import NATIVE, _index, _read, migrate
from .paths import SafetyError, game_root, output_directory, reject_links, safe_relative
from .review import eligible
from .scan import digest
from .transaction import _writable_file, commit_prepared, operation_lock, require_game_closed


def refreshed(raw, replacements):
    """Patch only the Hash attribute text. Check the entire parsed result against expectations."""
    root = ET.fromstring(raw)
    pending = dict(replacements)
    ordered = []
    for group in root.findall("Merge"):
        key = group.findtext("RelativePath", "").replace("\\", "/").casefold()
        for member in group.findall("IncludedMod"):
            name = (member.text or "").casefold()
            change = pending.pop((key, name), None)
            if change:
                old, new = change
                if member.get("Hash", "").upper() != old:
                    raise SafetyError("Source hash drift in inventory")
                member.set("Hash", new)
            ordered.append(change)
    if pending:
        raise SafetyError("Missing merge source")
    blocks = list(re.finditer(rb"<IncludedMod\b[^<>]*>", raw))
    if len(blocks) != len(ordered):
        raise SafetyError("Unsupported inventory layout")
    for match, change in reversed(list(zip(blocks, ordered))):
        if not change:
            continue
        old, new = change
        spans = list(re.finditer(rb"""\sHash\s*=\s*['"]([0-9a-fA-F]+)['"]""", match[0]))
        if len(spans) != 1 or spans[0][1].decode().upper() != old:
            raise SafetyError("Ambiguous source hash attribute")
        start, end = spans[0].span(1)
        raw = raw[:match.start() + start] + new.encode("ascii") + raw[match.start() + end:]
    if ET.tostring(ET.fromstring(raw)) != ET.tostring(root):
        raise SafetyError("Unrelated metadata changes")
    return raw


def _prepare(source, folder, checked, report, chosen, inventory_path):
    entries = []
    replacements = {}
    merged = {m["script"]: m["output"] for m in report["merges"]}
    for item in chosen:
        rel = item["path"]
        target = safe_relative(source, rel, writable=True)
        original = _read(target)
        new = _read(safe_relative(checked / "candidate", rel))
        if digest(original) != item["sha256"] or digest(new) != item["candidate_sha256"] or new == original:
            raise SafetyError("Source or regenerated file changed: " + rel)
        if _read(safe_relative(folder / "candidate", rel)) != new:
            raise SafetyError("The candidate differs from the reviewed preview: " + rel)
        row = dict(path=rel, before_sha256=digest(original), after_sha256=digest(new), rule=item["rule"])
        entries.append((row, target, original, new, _writable_file(target)))
        key = item["script"]
        if key in merged and merged[key] != rel:
            replacements[key, rel.split("/")[1].casefold()] = (xxh32(original), xxh32(new))
    if replacements:
        path = output_directory(inventory_path, source)
        if path.name != "MergeInventory.xml":
            raise SafetyError("Group installation requires the original MergeInventory.xml")
        inventory(path)
        raw = _read(path)
        if digest(raw) != report["inventory_sha256"]:
            raise SafetyError("Merge inventory changed after preview")
        new = refreshed(raw, replacements)
        if new != raw:
            row = dict(path="metadata/MergeInventory.xml", before_sha256=digest(raw),
                       after_sha256=digest(new), inventory_location=digest(str(path).encode()), rule="refresh_sources")
            entries.append((row, path, raw, new, _writable_file(path)))
    return entries, len(replacements)


def install(root, preview, backup_dir, base_scripts=None, mods_root=None, settings_path=None,
            before_settings=None, inventory_path=None, log=None, from_version=None, include_merges=False,
            allow_partial=False, trust_base=False, apply=False):
    root = reject_links(root)
    source = game_root(mods_root or root)
    preview = output_directory(output_directory(preview, root), source)
    backup = output_directory(output_directory(backup_dir, root), source)
    if not settings_path:
        raise SafetyError("Supply current mods.settings for both preview and installation")
    if backup == preview or preview in backup.parents or (base_scripts and
            (backup == reject_links(base_scripts) or reject_links(base_scripts) in backup.parents)):
        raise SafetyError("Keep backups outside the preview and baseline")
    if include_merges:
        if not inventory_path:
            raise SafetyError("Group installation requires a reviewed merge inventory")
        output_directory(inventory_path, root)
    saved = _read(safe_relative(preview, "migration.json"))
    if apply:
        require_game_closed()
    with operation_lock(source) if apply else nullcontext(), TemporaryDirectory(prefix="w3-recheck-") as tmp:
        checked = Path(tmp) / "rebuilt"
        migrate(root, checked, base_scripts, source, settings_path, before_settings, inventory_path, log, from_version)
        if saved != (checked / "migration.json").read_bytes():
            raise SafetyError("Inputs, decisions or tool version changed. Generate a fresh preview.")
        report = json.loads(saved)
        if report["target"]["version"] != "5.02":
            raise SafetyError("Installation requires a recognized 5.02 target")
        if not report["base"]:
            raise SafetyError("Diagnosis only. Select a previous version or a vanilla baseline")
        if report["base"]["version"] == "unknown" and not trust_base:
            raise SafetyError("Confirm the unrecognized old baseline explicitly before installing")
        chosen = eligible(report, include_merges, trust_base)
        skipped = report["summary"]["candidates"] - len(chosen)
        unresolved = bool(skipped or report["settings_review"] or any(
            r["status"] in ("no_base", "manual", "conflict", "removed", "unknown_origin") for r in report["files"])
            or any(g["issues"] for g in report["merges"]) or report["log"].get("error_count", 0))
        entries, hashes = _prepare(source, preview, checked, report, chosen, inventory_path)
        result = dict(status="dry_run", eligible_files=len(chosen), skipped_candidates=skipped, source_hashes=hashes,
                      partial=unresolved, mod_root=str(source), runtime_tested=False)
        if not apply:
            return result
        if not entries:
            raise SafetyError("No eligible changes. Check the report, settings, groups and source version")
        if unresolved and not allow_partial:
            raise SafetyError("Unresolved or excluded paths. Review the report before opting into a partial installation")
        # Check non-written group members, settings and target as well as the selected bytes.
        if _index(root / NATIVE)[2] != report["target"] or digest(_read(reject_links(settings_path))) != report["settings_sha256"]:
            raise SafetyError("Target scripts or settings changed during validation")
        if inventory_path and digest(_read(inventory_path)) != report["inventory_sha256"]:
            raise SafetyError("Inventory changed during validation")
        for row in report["files"]:
            if digest(_read(safe_relative(source, row["path"], writable=True))) != row["sha256"]:
                raise SafetyError("A source changed during validation")
        result.update(commit_prepared(entries, backup))
        return result
