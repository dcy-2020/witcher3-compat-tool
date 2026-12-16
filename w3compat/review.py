"""Release-specific checks. Guide matches are informational and never select a patch."""
from collections import Counter, defaultdict
import re

from .script import decode


def propose_settings(current, old, dest):
    """Only offer a private copy when deleting new false-only sections restores all old values."""
    def split(path):
        text, encoding, bom = decode(path.read_bytes())
        parts = re.split(r"(?m)(?=^\[)", text)
        blocks = []
        for part in parts[1:]:
            lines = [s.strip() for s in part.splitlines() if s.strip() and not s.strip().startswith((";", "#"))]
            if not lines or not re.fullmatch(r"\[[^]]+\]", lines[0]):
                return None
            blocks.append(((lines[0].casefold(), tuple(sorted(lines[1:]))), part))
        return blocks, parts[0], encoding, bom

    a, b = split(old), split(current)
    if not a or not b or not a[0]:
        return 0
    expected = Counter(k for k, _ in a[0])
    result, removed = [b[1]], 0
    for key, part in b[0]:
        if expected[key]:
            expected[key] -= 1
            result.append(part)
        elif len(key[1]) == 1 and key[1][0].casefold() == "enabled=false":
            removed += 1
        else:
            return 0
    if any(expected.values()) or not removed or len(a[0]) != len({key[0] for key, _ in a[0]}):
        return 0
    (dest / "proposed.mods.settings").write_bytes(b[3] + "".join(result).encode(b[2]))
    return removed

GUIDES = (
    ("meditation", ("friendlymeditation",), "Verify menu lifetime, speed, silent mode, camping and time progression."),
    ("effects", ("magicspells", "godmode"), "Check effect ranges, timers and the projectile state machine."),
    ("skills", ("sss6", "godmode"), "Review saved skills and all character-menu merges before enabling legacy slots."),
    ("regions", ("sharedutils", "mapquest", "randomencounters", "telepin", "mod_acs", "nighttoremember"),
     "Use named regions for world lookup. Keep persisted IDs and Flash event parameters separate."),
    ("imports", ("sharedimports", "bootstrapper"), "Check for duplicate native imports and bootstrap hooks."),
    ("inventory", ("accessoryslot", "sorteverything", "friendlystash", "hoods", "shopping", "exoticarsenal"),
     "Check slots, sort callbacks, glossary routing and item definitions together with their UI."),
    ("gameplay", ("autoloot", "friendlyhud", "deathrespawn", "scaar", "shield", "balanceditm", "alwaysfull", "doorunlock"),
     "Preserve mod callbacks while checking native filters, state transitions and return values."),
    ("gwent", ("gwent", "gwint"), "Verify named decks, XML definitions, card lookup and the menu as a unit."),
    ("assets", ("smooth", "fontpatch", "shadesofiron", "modamm", "mod_acs"),
     "Check UI assets, localization, input bindings and XML registrations in addition to scripts."),
)


def guide_matches(rows):
    owners = sorted({r["path"].split("/")[1] for r in rows})
    result = []
    for section, patterns, note in GUIDES:
        matches = [owner for owner in owners if any(p in owner.casefold() for p in patterns)]
        if matches:
            result.append(dict(section=section, owners=matches, note=note))
    return result


def eligible(report, include_merges, trust_base=False):
    """Select whole engine paths only. A dirty group must never be partially installed."""
    if not report["base"] or report["target"]["version"] != "5.02" or not report["settings_sha256"]:
        return []
    if not trust_base and report["base"]["version"] == "unknown":
        return []
    groups = {g["script"]: g for g in report["merges"]}
    by_key = defaultdict(list)
    for row in report["files"]:
        by_key[row["script"]].append(row)
    selected = []
    for key, rows in by_key.items():
        group = groups.get(key)
        if group:
            if not include_merges or group["issues"] or not group["output"] or not report["inventory_sha256"]:
                continue
            if group["sources"] != group["matched_sources"]:
                continue
            # If only a source changed, an unchanged output must be checked by the user.
            if not any(r["path"] == group["output"] and r["status"] == "candidate" for r in rows):
                continue
        elif len(rows) != 1 or "mergedfiles" in rows[0]["path"].split("/")[1].casefold():
            continue
        if any(r["activation"] != "selected" or r["status"] not in
               ("candidate", "matches_target", "reviewed_keep") for r in rows):
            continue
        selected.extend(r for r in rows if r["status"] == "candidate")
    return sorted(selected, key=lambda row: row["path"])


def summary_english(report):
    def cell(value):
        return str(value).replace("|", "\\|").replace("<", "&lt;").replace(">", "&gt;").replace("\n", " ").replace("\r", " ")

    summary, base = report["summary"], report["base"] or {}
    valid = {r["path"] for r in eligible(report, True)}
    groups = {m["script"] for m in report["merges"]}
    lines = ["# Witcher 3 migration review", "",
             "**Private output. No installation or game test has taken place. Do not copy the whole candidate folder.**", "",
             f"Source **{base.get('version', 'diagnosis only')}** · Target **{report['target']['version']}** · {report['engine']}",
             f"· {summary['scripts']} inspected · {summary['candidates']} proposals · {summary['conflicts']} conflicts", "",
             f"Eligible standalone files: {summary['standalone_files']}. Including reviewed merge groups: {summary['eligible_files']}.",
             "Eligibility is a file-level check. Unresolved scripts may still block launch. Back up your entire setup first.", "",
             "See preview.diff for changes. Resolve blocked paths and run Preview again before installing.",
             "Do not edit the preview. Installation independently recreates the plan.", ""]
    if base.get("mode") == "local_recovery":
        lines += [f"Recovered {base['scripts']} normalized ancestors from your local files. Coverage is partial.",
                  "A missing ancestor cannot establish whether an override needs changes.", ""]
    lines += ["## Review flags", "", ", ".join(report["review_reasons"]) or "No flags in the inspected scope.",
              "", " · ".join(f"{k} = {v}" for k, v in sorted(summary["by_status"].items())), ""]
    for f in report["settings_review"]:
        lines.append(f"- {cell(f['owner'])} — {f['activation']}")
    if report.get("settings_proposal"):
        lines += ["", "An exact settings comparison produced proposed.mods.settings for manual review only.",
                  "Check the newly disabled mods before making any change. This tool never writes your live settings."]
    if any(r.get("reason") == "ambiguous_custom_identifiers" or r.get("encoding_change") for r in report["files"]):
        lines += ["", "See migration.json for identifier issues and verified legacy encoding changes."]
    if any("sss6" in r["path"].casefold() for r in report["files"]):
        lines += ["", "**Legacy SSS detected.** Resolve the talent tree and regenerate affected merges first.",
                  "Partial installation does not make an incompatible talent tree usable. See the skills field note."]
    if report["log"]:
        log = report["log"]
        lines += ["", "## Compiler clues", "", f"{log['error_count']} errors, {log['warning_count']} warnings. "
                  "Names may match unrelated methods. Only signatures are compared."]
        for item in log["symbols"]:
            for p in item["potential_providers"]:
                names = sorted({r["path"].split("/")[1] for r in p["overrides"] if r["before"] is not True})
                left = sum(r["preview"] is not True for r in p["overrides"])
                lines.append(f"- {item['name']} — {cell(p['script'])} — {cell(', '.join(names)) or 'no suspect overrides'}"
                             f" · {left} remaining or unknown")
    lines += ["", "## Field guide", "", "Name matches only. See docs/MOD_NOTES.md.", ""]
    for hint in report["hints"]:
        lines.append(f"- **{hint['section']}** · {cell(', '.join(hint['owners']))} — {hint['note']}")
    lines += ["", "## Script decisions", "", "| Path | Decision | Method or reason | Installation |", "|---|---|---|---|"]
    for r in report["files"]:
        if r["status"] in ("custom_unchecked", "unchanged_native", "matches_target"):
            continue
        reason = r.get("reason") or r.get("rule") or ", ".join(r.get("group_issues", []))
        install = ("group opt-in" if r["script"] in groups else "standalone") if r["path"] in valid else "skip"
        lines.append(f"| {cell(r['path'])} | {r['status']} | {cell(reason)} | {install} |")
    lines += ["", "## Merge groups", ""]
    for g in report["merges"]:
        if g["issues"] or g["needs_refresh"]:
            lines.append(f"- {cell(g['script'])} · {g['matched_sources']}/{g['sources']} verified · "
                         + (", ".join(g["issues"]) or "compare merged behavior before opting in"))
    return "\n".join(lines) + "\n"
