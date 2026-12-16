"""One-folder migration. Use the game's own 5.02 data and local mods only."""
from collections import Counter
import json
import os
from pathlib import Path
import re
import struct
import zlib

from .assets import TEXT, convert_text, patch_bundle
from .inventory import inventory
from .interface import resources
from .localization import convert_strings
from .migration import NATIVE, _index, _inputs, _read, migrate
from .paths import SafetyError, game_root, is_link, reject_links, safe_relative
from .profiles import index
from .recovery import BROKEN, CACHE, CONFIG, MANIFEST, PC, RESTORED, RUNS, Plan, hash_file, new_run
from .scan import MAX_SCRIPT_BYTES, catalog, digest, mod_settings
from .selection import SUBSTITUTES, Selection, fingerprint, owner
from .transaction import atomic_write, json_bytes, operation_lock, require_game_closed

MENUS = {
    "ahdautolootconfig.xml": "modautolootmenu", "amm.xml": "modamm", "ammroach.xml": "modamm",
    "modacs.xml": "mod_acs", "modamagicspells.xml": "modmagicspells", "modfhudconfig.xml": "modfriendlyhud",
    "modfmeditationconfig.xml": "modfriendlymeditation", "modfriendlystashconfig.xml": "modfriendlystash",
    "modgodmodegui.xml": "modgodmode", "modgwentreduxconfig.xml": "modgwentredux",
    "modrandomencountersreworked.xml": "modrandomencountersreworked", "modscaar.xml": "modscaaraiovengeance",
    "modsorteverything.xml": "modsorteverything", "modsss.xml": "modz_sss6",
    "modsubtitlecolor.xml": "modsubtitlecolors", "shieldbehavior.xml": "modshield", "ulm_menu.xml": "modkngulm_redux_reborn",
}
LIMIT = 256 * 1024 * 1024


def documents():
    if os.name == "nt":
        import ctypes
        buf = ctypes.create_unicode_buffer(32768)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0:
            return Path(buf.value)
    return Path.home() / "Documents"


def _settings_repair(root, path, settings, plan, warnings):
    """Only the complete, previously verified failure snapshot can change a profile."""
    if not path or path != documents() / "The Witcher 3" / "mods.settings":
        return path
    raw = _read(path)
    if digest(raw) != BROKEN:
        return path
    seen = [k for k, v in settings.items() if "0" in v["states"] and v.get("priority") is None]
    owners = {mod["name"].casefold() for mod in catalog(root)[0] if mod["active"] and mod["kind"] == "Mods"}
    if len(seen) != 17 or not set(seen) <= owners:
        return path
    chunks = re.split(rb"(?m)(?=^\[)", raw)
    filtered = b"".join(c for c in chunks if b"Enabled=false" not in c)
    if digest(filtered) != RESTORED:
        raise SafetyError("Settings restoration fingerprint mismatch")
    plan.add(CONFIG, "settings", "Undo 19 verified compiler disable records", filtered, BROKEN)
    warnings.append("Recognized an exact compiler failure snapshot. Repair removes 19 false-only sections "
                    "and preserves existing preferences. No save or input settings are changed.")
    return plan.folder / "next" / CONFIG


def find_inventory(root, warnings):
    paths = [root / "MergeInventory.xml"]
    for child in root.iterdir():
        if child.name.startswith(".") or child.name.lower() in ("mods", "dlc", "bin", "content") or is_link(child):
            continue
        if child.is_dir():
            paths.append(child / "MergeInventory.xml")
    paths = [reject_links(p) for p in paths if p.is_file()]
    if len(paths) == 1:
        try:
            inventory(paths[0])
        except ValueError:
            warnings.append("Invalid MergeInventory.xml left untouched. Inferred merges from installed paths.")
            return None
        return paths[0]
    warnings.append(("Several inventories found" if paths else "No MergeInventory.xml found") +
                    ". Inferred merges from installed paths. External inventories are unchanged.")
    return None


def known_outputs(root):
    """Only recognize previously verified installed bytes at the very same mod path."""
    previous = set()
    runs = reject_links(root / RUNS)
    if runs.is_dir():
        for folder in runs.iterdir():
            if is_link(folder) or not folder.is_dir():
                continue
            manifest = reject_links(folder / MANIFEST)
            if not manifest.is_file():
                continue
            if manifest.stat().st_size > 24 * 1024 * 1024:
                raise SafetyError("Oversized local transaction")
            info = json.loads(manifest.read_bytes())
            if info.get("kind") != "auto" or info.get("root") != str(root):
                continue
            if info.get("status") in ("prepared", "interrupted"):
                raise SafetyError("Check recovery for the interrupted migration first: " + str(folder))
            if info.get("status") == "installed":
                previous.update((r["path"], r["after"]) for r in info["files"] if r["after"])
    return previous


def classify(root, jobs, warnings):
    data = index()["auto"]
    previous = known_outputs(root)
    ready = set(data["ready"])
    known, votes, hashes = {}, Counter(), {}
    for rel, key, path, state in jobs:
        if path.stat().st_size > MAX_SCRIPT_BYTES:
            hashes[rel] = hash_file(path)
            continue
        raw = _read(path)
        sha = hashes[rel] = digest(raw)
        if state != "selected":
            continue
        version = data["versions"].get(sha)
        try:
            if (rel, sha) in previous or fingerprint(key, raw) in ready:
                known[rel] = sha
                if version == "5.02":
                    votes[version] += 1
            elif version:
                votes[version] += 1
        except ValueError:
            pass
    legacy = [(n, version) for version, n in votes.items() if version != "5.02"]
    version = max(legacy)[1] if legacy else "4.04"
    if not legacy and len(known) != len(hashes):
        warnings.append("No distinctive old release found. Trying the 4.04 profile for unrecognized overrides.")
    if len(legacy) > 1 and sorted(legacy)[-2][0] >= max(1, max(legacy)[0] // 10):
        warnings.append("Mixed versions detected. Using the strongest old profile with per-file checks.")
    return version, known, hashes, dict(votes)


def _files(directory):
    if not directory.is_dir():
        return
    reject_links(directory)
    def failed(exc):
        raise exc
    for base, dirs, files in os.walk(directory, onerror=failed):
        dirs.sort()
        for name in dirs + sorted(files):
            path = Path(base) / name
            if is_link(path):
                raise SafetyError("Linked content inside an active mod")
            if path.is_file():
                yield path


def _assets(selection, plan):
    root = selection.root
    legacy = index()["auto"]["legacy"]
    for name, folder in sorted(selection.active.items()):
        if name in selection.disabled:
            continue
        content = root / folder / "content"
        pending = {}
        for path in _files(content):
            ext = path.suffix.lower()
            if ext == ".redswf":
                with path.open("rb") as f:
                    header = f.read(8)
                if header.startswith(b"CR2W") and header[4:] in (b"\xa2\0\0\0", b"\xa3\0\0\0"):
                    selection.exclude(name, "Legacy loose movie " + path.name)
                    break
            if ext not in (*TEXT, ".w3strings", ".bundle"):
                continue
            rel = path.relative_to(root).as_posix()
            if path.stat().st_size > (LIMIT if ext == ".bundle" else 32 * 1024 * 1024):
                selection.warnings.append("Too large for conversion. Unchecked asset " + rel)
                continue
            raw = path.read_bytes()
            sha = digest(raw)
            try:
                if ext == ".w3strings":
                    out, reason = convert_strings(raw), "Localization 162/163 to 164"
                elif ext == ".bundle":
                    old = legacy.get(sha) == name
                    if old and name not in ("modgwentredux", "modsmoothgui", "modoldversionfontpatch"):
                        pending[rel] = (None, "Legacy UI override disabled. Use native 5.02 menus", sha)
                        meta = path.parent / "metadata.store"
                        if len(list(path.parent.glob("*.bundle"))) != 1:
                            raise ValueError("Legacy UI shares a bundle index")
                        if meta.exists():
                            pending[meta.relative_to(root).as_posix()] = (None, "Paired legacy UI metadata", hash_file(reject_links(meta)))
                        continue
                    if raw[:8] != b"POTATO70":
                        raise ValueError("Unrecognized resource package")
                    updates = resources(root, name, raw, selection.active) if old else None
                    metadata = reject_links(path.parent / "metadata.store")
                    meta_rel = metadata.relative_to(root).as_posix()
                    original = metadata.read_bytes() if metadata.is_file() else None
                    before = pending[meta_rel][0] if meta_rel in pending else original
                    out, newmeta, movies = patch_bundle(raw, before, path.name, updates)
                    if movies and name == "modgwentredux":
                        selection.warnings.append(f"{folder} uses {movies} stock Gwent movies. Custom UI features are unavailable.")
                    if newmeta != before:
                        pending[meta_rel] = (newmeta, "Bundle data offsets and sizes", digest(original))
                    reason = "Bundle UTF-8 definitions"
                    if old:
                        reason = {"modgwentredux": "Gwent data and native UI fallback",
                                  "modsmoothgui": "SmoothGUI frame rates on 42 local 5.02 movies",
                                  "modoldversionfontpatch": "Preserve CN and ZH fonts on the 5.02 layout"}[name]
                else:
                    out, reason = convert_text(raw, path.name), "Loose UTF-8 data"
                if out != raw:
                    pending[rel] = (out, reason, sha)
            except (ValueError, IndexError, struct.error, zlib.error) as exc:
                selection.exclude(name, SUBSTITUTES.get(name, path.name) + " / " + str(exc))
                break
        if name not in selection.disabled:
            for rel, (data, reason, sha) in pending.items():
                plan.add(rel, "park" if data is None else "write", reason, data, sha)


def _menus(selection, plan):
    root = selection.root
    directory = reject_links(root / PC)
    candidates = list(directory.glob("*.xml"))
    if "modgodmode" in selection.active and "modgodmode" not in selection.disabled:
        local = root / selection.active["modgodmode"] / PC / "modGodModeGUI.xml"
        if local.is_file():
            candidates.append(local)
    for p in candidates:
        name = p.name.lower()
        if name not in MENUS:
            continue
        raw = _read(reject_links(p))
        sha = digest(raw)
        rel = p.relative_to(root).as_posix()
        if index()["auto"]["menus"].get(sha) != name:
            selection.warnings.append("Unrecognized menu revision left unchanged: " + rel)
            continue
        if MENUS[name] in selection.disabled or (name == "modsss.xml" and selection.sss):
            plan.add(rel, "park", "Menu for disabled mod", expected=sha)
            continue
        god = name == "modgodmodegui.xml" and selection.sss
        out = convert_text(raw, name, god)
        if out != raw:
            plan.add(rel, "write", "Remove two legacy mutation controls" if god else "UTF-8 mod menu", out, sha)


def _report(plan, details):
    counts = Counter(r["action"] for r in plan.rows.values())
    disabled = [r for r in plan.rows.values() if r["action"] in ("disable", "park")]
    effects = [r for r in plan.rows.values() if r["reason"] in ("Gwent data and native UI fallback", "Remove two legacy mutation controls")]
    lines = ["# Auto Migrate / 5.02", "", "Status  " + details["status"],
             f"Profile  {details['profile']}  /  {details['scripts']} scripts scanned",
             f"Files to update  {counts['write'] + counts['inventory'] + counts['settings']}  /  New scripts  {counts['create']}",
             f"Disabled mods  {counts['disable']}  /  Disabled components  {counts['park']}", "",
             "## Disabled or selected for disabling", ""]
    lines.extend(f"- {r['path']} — {r['reason']}" for r in disabled)
    lines.extend(f"- {r['path']} — {r['reason']}" for r in effects)
    if not disabled and not effects:
        lines.append("None.")
    if details["status"] == "blocked":
        lines.extend(["", "Nothing installed. Enable disabling to apply the plan or resolve the listed items manually."])
    lines.extend(["", "## Review before playing", "",
                  "Check compilation, the main menu, a separate save and mod features. Avoid overwriting the only save.",
                  "A disabled mod or custom DLC can make existing saves unavailable. Native plug-ins, third-party "
                  "dependencies and unrecognized assets still require testing."])
    lines.extend("- " + item for item in details["warnings"])
    lines.extend(["", "## Restore", "", "Use Restore with this game root and the run folder below. "
                  "For installed changes, original files and disabled folders are in original/. "
                  "Restore the newest run first. Do not share this folder.", str(plan.folder), "",
                  "## Planned operations", ""])
    lines.extend(f"- {r['action']}  {r['path']}  /  {r['reason']}" for r in plan.rows.values())
    report = plan.folder / "auto.md"
    atomic_write(report, ("\n".join(lines) + "\n").encode())
    result = dict(**details, report=str(report), counts=dict(counts),
                  disabled=[dict(path=r["path"], reason=r["reason"]) for r in disabled])
    atomic_write(plan.folder / "auto.json", json_bytes(dict(**result, operations=list(plan.rows.values()))))
    return result


def automatic(root, *, check=False, disable=True, settings_path=None):
    root = game_root(root)
    use_profile = settings_path is None
    if use_profile:
        cfg = documents() / "The Witcher 3" / "mods.settings"
        settings_path = cfg if cfg.is_file() else None
    with operation_lock(root):
        if not check:
            require_game_closed()
        natives, _, target = _index(root / NATIVE)
        if target["version"] != "5.02":
            raise SafetyError("Expected an exact 5.02 script tree. Verify game files or use Advanced.")
        warnings = []
        if not settings_path:
            warnings.append("No mods.settings found. Selection follows installed folders.")
        inventory_path = find_inventory(root, warnings)
        inputs = {p: digest(_read(reject_links(p))) for p in (settings_path, inventory_path) if p}
        records = inventory(inventory_path)
        folder = new_run(root)
        plan = Plan(root, folder)
        if use_profile:
            settings_path = _settings_repair(root, settings_path, mod_settings(settings_path), plan, warnings)
        settings = mod_settings(settings_path)
        jobs, flags, skipped = _inputs(root, settings, None)
        active = {}
        for mod in catalog(root)[0]:
            name = mod["name"].casefold()
            if mod["active"] and mod["path"] not in skipped:
                if name in active:
                    raise SafetyError("Ambiguous mod and DLC owner " + name)
                active[name] = mod["path"]
        version, known, hashes, votes = classify(root, jobs, warnings)
        review = folder / "review"
        migrate(root, review, settings_path=settings_path, inventory_path=inventory_path, from_version=version, verified=known)
        report = json.loads((review / "migration.json").read_bytes())
        if {f["path"]: f.get("sha256") for f in report["files"]} != hashes:
            raise SafetyError("Selection changed during analysis")
        selection = Selection(root, active, records, warnings)
        for flag in flags:
            selection.exclude(owner(flag["owner"]), "Conflicting enabled states in mods.settings")
        selection.plan_scripts(report, review, natives)
        _assets(selection, plan)
        selection.settle()
        for rel in list(plan.rows):
            if owner(rel) in selection.disabled:
                del plan.rows[rel]
        selection.emit(plan)
        if inventory_path:
            rel = inventory_path.relative_to(root).as_posix()
            raw = _read(inventory_path)
            data = selection.update_inventory(raw)
            if data != raw:
                plan.add(rel, "inventory", "Refresh Script Merger members and hashes", data, inputs[inventory_path])
        _menus(selection, plan)
        if not disable and any("Gwent data and native UI fallback" == r["reason"] for r in plan.rows.values()):
            warnings.append("The Gwent UI fallback requires permission to disable incompatible components.")
        if plan.rows and reject_links(root / CACHE).is_file():
            plan.add(CACHE, "cache", "Recompile on next launch")
        if skipped:
            warnings.append("Already disabled in settings and left alone: " + ", ".join(skipped))
        unchecked = sum(owner(rel) not in selection.disabled and rel not in selection.parked for rel in selection.unverified)
        if unchecked:
            warnings.append(f"{unchecked} custom scripts have no stock equivalent. Syntax checks cannot prove behavior.")
        blocked = not disable and any(r["action"] in ("disable", "park") or r["reason"] == "Gwent data and native UI fallback"
                                      for r in plan.rows.values())
        status = "blocked" if blocked else "preview" if check else "prepared" if plan.rows else "no_changes"
        label = "5.02" if votes.get("5.02") and len(known) == len(jobs) else version
        details = dict(status=status, profile=label, votes=votes, scripts=len(jobs), warnings=warnings)
        result = _report(plan, details)
        if status == "prepared":
            if any(digest(_read(p)) != checksum for p, checksum in inputs.items()) or _index(root / NATIVE)[2] != target:
                raise SafetyError("Game files, settings or inventory changed. Please retry.")
            current = _inputs(root, settings, None)[0]
            if {rel: hash_file(p) for rel, _, p, _ in current} != hashes:
                raise SafetyError("Mod script changed. Please retry.")
            try:
                plan.commit()
            except BaseException:
                _report(plan, dict(details, status="failed / check recovery"))
                raise
            result = _report(plan, dict(details, status="installed", transaction=str(folder)))
        return result
