"""Build private migration previews from local game installations."""
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import difflib
import json
import os
from pathlib import Path
import re

from . import __version__
from .inventory import audit, inventory, xxh32
from .profiles import historical, profile_data, index as profiles, has_state_peer, state_bridge
from .paths import SafetyError, game_root, is_link, output_directory, reject_links, safe_relative
from .rebase import declarations, git_executable, plan_script
from .scan import MAX_SCRIPT_BYTES, catalog, digest, mod_settings
from .script import ScriptError, analyze, decode
from .transaction import json_bytes

NATIVE = "content/content0/scripts"
# Exact file trees observed in local snapshots. No script text or private path is embedded.
TREES = {
    "ada744e3fd287e5d40a7b22039061ac86f72c2fd5e5a941744375b6fd474d492": "5.00b",
    "22c138d74cba7cccdbfa320580a9efa2cf26385cc542f523182565d925bceb67": "5.00c",
    "44c3631c02af15456e4660f8de693a698d407d05ede19d48f09808b50d83082f": "5.01",
    "910342c06ab0b26da3e65d5f97d82d5698451236de49e3f300db9911907152fc": "5.02",
}
REVIEW = {"no_base", "conflict", "manual", "removed", "unknown_origin"}


def _read(path):
    if path.stat().st_size > MAX_SCRIPT_BYTES:
        raise SafetyError("Oversized input")
    return path.read_bytes()


def _scripts(folder):
    reject_links(folder)
    if not folder.is_dir():
        raise SafetyError(f"Missing scripts directory: {folder.name}")

    def failed(error):
        raise SafetyError("Could not enumerate the script tree") from error

    for current, dirs, files in os.walk(folder, onerror=failed):
        dirs.sort()
        for name in dirs:
            if is_link(Path(current) / name):
                raise SafetyError("Linked script directory is unsupported")
        for name in sorted(files):
            if name.lower().endswith(".ws"):
                p = Path(current) / name
                if is_link(p) or not p.is_file():
                    raise SafetyError("Invalid or linked script file")
                yield p


def _index(folder):
    paths, hashes = {}, {}
    for path in _scripts(folder):
        key = path.relative_to(folder).as_posix().casefold()
        if key in paths or any(c in key for c in ("\t", "\r", "\n", "\\", ":")):
            raise SafetyError("Ambiguous native script path")
        paths[key] = path
        hashes[key] = digest(_read(path))
    if not paths:
        raise SafetyError("No native .ws scripts found")
    value = digest("".join(sorted(f"{k}\t{v}\n" for k, v in hashes.items())).encode())
    return paths, hashes, dict(sha256=value, scripts=len(paths), version=TREES.get(value, "unknown"))


def _base(path):
    if path is None:
        return {}, {}, None, None
    folder = reject_links(path)
    manifest = reject_links(folder / "snapshot.json")
    snapshot_dir = None
    if manifest.is_file():
        snapshot_dir = folder
        folder = reject_links(folder / "scripts")
    paths, hashes, profile = _index(folder)
    if snapshot_dir:
        data = json.loads(_read(manifest).decode("utf-8"))
        if (not isinstance(data, dict) or data.get("kind") != "native-snapshot" or data.get("schema_version") != 1
                or data.get("files") != hashes or data.get("sha256") != profile["sha256"]):
            raise SafetyError("Snapshot contents changed")
        if data.get("settings_sha256"):
            before = reject_links(snapshot_dir / "mods.settings")
            if digest(_read(before)) != data["settings_sha256"]:
                raise SafetyError("Snapshot settings changed")
            return paths, hashes, profile, before
    return paths, hashes, profile, None


def _dest(path, roots):
    dest = reject_links(path)
    for root in roots:
        output_directory(dest, root)
    if dest.exists():
        raise SafetyError("Use a new private output directory")
    return dest


def snapshot(root, out, settings_path=None):
    root = reject_links(root)
    folder = reject_links(root / NATIVE)
    dest = _dest(out, (root,))
    paths, hashes, profile = _index(folder)
    settings = None
    if settings_path:
        settings_path = reject_links(settings_path)
        mod_settings(settings_path)
        settings = _read(settings_path)
    dest.mkdir(parents=True)
    for key, path in paths.items():
        copy = safe_relative(dest / "scripts", path.relative_to(folder).as_posix())
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_bytes(_read(path))
        if digest(copy.read_bytes()) != hashes[key]:
            raise SafetyError("Inconsistent snapshot")
    if settings is not None:
        (dest / "mods.settings").write_bytes(settings)
    if _index(folder)[1] != hashes:
        raise SafetyError("Source changed during snapshot")
    manifest = dict(schema_version=1, kind="native-snapshot", files=hashes, **profile,
                    settings_sha256=None if settings is None else digest(settings))
    (dest / "snapshot.json").write_bytes(json_bytes(manifest))
    _base(dest)
    return dict(snapshot=str(dest), **profile)


def _inputs(root, settings, before):
    owners, skipped = catalog(root, settings)
    raw, flags = catalog(root)
    if skipped or flags:
        raise SafetyError("Linked owners found. Inspect regular local copies instead")
    selected = {o["path"] for o in owners if o["active"]}
    changes, scripts, skipped_names = [], [], []
    seen = set()
    for owner in raw:
        if not owner["active"]:
            continue
        name = owner["name"].casefold()
        state = settings.get(name, {})
        activation = "selected"
        if owner["path"] not in selected:
            if state.get("ambiguous"):
                activation = "ambiguous"
            elif before is not None and before.get(name, {}).get("enabled", "1") == "1":
                activation = "newly_disabled"
            else:
                skipped_names.append(owner["path"])
                continue
            changes.append(dict(owner=owner["path"], activation=activation))
        elif before is not None and before.get(name, {}).get("enabled", "1") != "1":
            activation = "previously_disabled"
            changes.append(dict(owner=owner["path"], activation=activation))
        folder = safe_relative(root, owner["path"] + "/content/scripts")
        if not folder.exists():
            continue
        for p in _scripts(folder):
            rel = p.relative_to(root).as_posix()
            safe_relative(root, rel, writable=True)
            if rel.casefold() in seen:
                raise SafetyError("Case-insensitive script collision")
            seen.add(rel.casefold())
            scripts.append((rel, p.relative_to(folder).as_posix().casefold(), p, activation))
    return scripts, changes, skipped_names


def _errors(log, natives, groups, output, root):
    if log is None:
        return {}
    lines = decode(_read(reject_links(log)))[0].splitlines()
    messages = [l for l in lines if re.match(r"^\s*Error\b", l, re.I)]
    symbols = []
    for msg in messages:
        name = re.search(r"\bfunction\s+'(?:\w+::)?(\w+)'", msg, re.I)
        symbols.append(name[1].casefold() if name else None)
    wanted = {s for s in symbols if s}
    names = defaultdict(list)
    for key, file in natives.items():
        if not wanted:
            break
        raw = _read(file)
        text = decode(raw)[0]
        folded = text.casefold()
        if not any(s in folded for s in wanted):
            continue
        for symbol, sigs in declarations(text).items():
            if symbol not in wanted:
                continue
            candidates = []
            for row in groups.get(key, []):
                def match(path):
                    try:
                        return sigs <= declarations(decode(_read(path))[0]).get(symbol, set())
                    except ValueError:
                        return None
                current = match(root / row["path"])
                proposed = match(output / "candidate" / row["path"]) if row.get("candidate_sha256") else current
                candidates.append(dict(path=row["path"], before=current, preview=proposed, activation=row["activation"]))
            names[symbol].append(dict(script=key, overrides=candidates))
    return dict(error_count=len(messages), warning_count=sum(bool(re.match(r"^\s*Warning\b", l, re.I)) for l in lines),
                symbols=[dict(name=name, count=symbols.count(name), potential_providers=names[name]) for name in sorted(wanted)],
                unparsed_errors=symbols.count(None))


def _markdown(report):
    def cell(text):
        return str(text).replace("|", "\\|").replace("<", "&lt;").replace(">", "&gt;").replace("\n", " ").replace("\r", " ")

    source = report["base"] or {}
    summary = report["summary"]
    missing = summary["by_status"].get("no_base", 0)
    if source:
        scope = f"有 {summary['overrides_affected']} 份覆盖旧、新原版内容有差异的路径"
    else:
        scope = "缺少旧原版，无法判断哪些覆盖受更新影响"
    lines = ["# 模组脚本迁移预览", "",
             "本次预览未安装文件，也未编译或启动游戏。目录含本机脚本，请勿上传。安装时会重新计算并核对候选。", "",
             f"独立脚本可选 {summary['standalone_files']} 份，含可复核合并组共 {summary['eligible_files']} 份。",
             "同组检查不包含跨文件功能依赖。版本恢复模式仅能还原有对应指纹且本地内容充分的脚本。", "",
             f"旧原版 {source.get('version', '未提供')}（{source.get('scripts', 0)} 份），目标原版 {report['target']['version']}（{report['target']['scripts']} 份）。",
             f"检查 {summary['scripts']} 份脚本，{scope}，生成 {summary['candidates']} 份候选。",
             f"其中 {summary['blocked_by_peer']} 份候选与待人工处理的文件同组。禁止单独安装同组候选。",
             f"有 {missing} 份覆盖缺少对应的旧原版脚本。" + ("请按下方列出的相对路径寻找旧版备份。" if missing else ""),
             f"有 {summary['conflicts']} 份文件包含 {summary['conflict_blocks']} 处文本冲突，另有 {summary['by_status'].get('manual', 0)} 份因编码或校验问题需要复核。",
             f"原版无法对应的自定义脚本有 {summary['by_status'].get('custom_unchecked', 0)} 份，未进行兼容性判定。跳过 {len(report['skipped'])} 个已停用目录。",
             "通用合并执行反向文本检查。专用规则核对输入与输出指纹。跨文件依赖、编译和行为仍需另行验证。", "",
             "## 需要复核的原因", ""]
    reasons = {"base_missing": "未提供旧版原版脚本，只有诊断结果。",
               "unknown_base": "旧版脚本树未匹配已知指纹，可能是局部副本。",
               "unknown_target": "目标脚本树与已登记版本不符，请核实完整性和补丁版本。",
               "settings_missing": "未提供当前模组配置，仅按目录名筛选。",
               "settings_review": "启用状态有变化或存在歧义。下方涉及的模组只作预览，未改配置。",
               "script_review": "部分脚本需要人工检查，详见下表。",
               "merger_review": "合并来源、成员或启用状态需要核对。已修改的来源需要重新核验合并结果。",
               "compiler_errors": "输入日志包含编译错误，下表只提供关联线索。",
               "only_custom": "仅发现自定义脚本，无法通过比对原版路径判定兼容性。",
               "empty_selection": "未选中任何脚本，请确认来源目录和启用状态。"}
    lines.extend("- " + reasons[r] for r in report["review_reasons"])
    if not report["review_reasons"]:
        lines.append("未发现需阻止生成的情况。仍需用游戏验证。")
    status_names = {"ambiguous": "大小写重复或启用状态有歧义", "newly_disabled": "新增停用记录",
                    "previously_disabled": "之前已停用", "manual": "人工审查", "conflict": "冲突块数",
                    "no_base": "缺少旧原版", "removed": "目标原版已移除", "unknown_origin": "来源待确认"}
    for entry in report["settings_review"]:
        lines.append(f"- {cell(entry['owner'])} · {status_names[entry['activation']]}")
    if report["log"]:
        details = report["log"]
        lines.extend(["", "## 日志中的函数", "", f"Error {details['error_count']} 条，Warning {details['warning_count']} 条，未识别函数的错误 {details['unparsed_errors']} 条。",
                      "按函数名定位候选来源。包含重名函数的路径需要核对所属类。", "",
                  "| 函数 | 次数 | 目标中声明它的文件 | 需核对签名的来源 | 不符或未知（当前 → 预览） |", "|---|---:|---|---|---:|"])
        for item in details["symbols"]:
            for provider in item["potential_providers"] or [{"script": "未找到", "overrides": []}]:
                rows = provider["overrides"]
                mismatch = [sum(r[k] is not True for r in rows) for k in ("before", "preview")]
                owners = sorted({r["path"].split("/")[1] for r in rows if r["before"] is not True or r["preview"] is not True})
                names = "、".join(owners) or "—"
                lines.append(f"| {cell(item['name'])} | {item['count']} | {cell(provider['script'])} | {cell(names)} | "
                             f"{mismatch[0]} → {mismatch[1]} |")
    lines.extend(["", "## 脚本冲突与缺失的基线", "",
                  "冲突文本单独保存在 conflicts 下。不要将含冲突标记的文本放入游戏。", "",
                  "| 脚本 | 处理结果 | 说明 |", "|---|---|---|"])
    for row in report["files"]:
        if row["status"] in REVIEW:
            reason = row.get("reason", str(row.get("blocks", "")))
            lines.append(f"| {cell(row['path'])} | {status_names[row['status']]} | {cell(reason)} |")
    lines.extend(["", "## 合并来源", "", f"核对 {summary['matched_sources']} 条来源哈希。未改写 Script Merger 清单。",
                  "具体路径、启用状态、各组成员及判断结果见 migration.json，文本差异见 preview.diff。"])
    if report["merges"]:
        lines.extend(["", "| 脚本组 | 核对来源 | 因同组问题需一起复核的候选 | 待查项 |", "|---|---:|---:|---|"])
        labels = {"review_whole_group": "组内冲突或缺少基线", "config_review": "核对启用状态",
                  "membership_mismatch": "来源不一致", "source_hash_mismatch": "来源哈希不一致",
                  "no_inventory_entry": "未提供相应合并记录"}
        for group in report["merges"]:
            issues = [labels[v] for v in group["issues"]]
            if group["needs_refresh"]:
                issues.append("重验并刷新清单")
            if issues:
                lines.append(f"| {cell(group['script'])} | {group['matched_sources']}/{group['sources']} | "
                             f"{group['blocked_by_peer']} | {'、'.join(issues)} |")
    if report["settings_proposal"]:
        lines.extend(["", f"旧设置可解释 {report['settings_proposal']} 条新增停用记录。仅写出 proposed.mods.settings 供比较，请逐项确认。"])
    lines.extend(["", "每个候选的处理方法和可安装状态请查看英文报告 migration.md。"])
    return "\n".join(lines) + "\n"


def migrate(root, out, base_scripts=None, mods_root=None, settings_path=None,
            before_settings=None, inventory_path=None, log=None, from_version=None, verified=None):
    root = reject_links(root)
    source = game_root(mods_root or root)
    dest = _dest(out, (root, source))
    if base_scripts and from_version:
        raise SafetyError("Choose an old script folder or local version recovery, not both")
    old, old_hash, base, saved = _base(base_scripts)
    if base_scripts and (reject_links(base_scripts) in dest.parents):
        raise SafetyError("Output cannot be inside the baseline")
    new, new_hash, target = _index(reject_links(root / NATIVE))
    before = before_settings or saved
    if settings_path:
        settings_path = reject_links(settings_path)
    if before:
        before = reject_links(before)
    if inventory_path:
        inventory_path = reject_links(inventory_path)
    inputs = {p: digest(_read(p)) for p in (settings_path, before, inventory_path) if p}
    scripts, flags, skipped = _inputs(source, mod_settings(settings_path), mod_settings(before) if before else None)
    records = inventory(inventory_path)
    readable = scripts if verified is None else [job for job in scripts if job[2].stat().st_size <= MAX_SCRIPT_BYTES]
    state_peer = has_state_peer(readable, _read)
    recovered = {}
    if from_version:
        recovered = profile_data(from_version, target, readable, new, _read)
        old_hash = {k: digest(raw) for k, raw in recovered.items()}
        base = dict(version=from_version, scripts=len(recovered), mode="local_recovery",
                    sha256=digest(json_bytes(sorted(old_hash.items()))))
    git = git_executable()
    dest.mkdir(parents=True)
    changes = {k for k in old_hash.keys() & new.keys() if old_hash[k] != new_hash[k]}

    def preview(job):
        rel, key, path, activation = job
        row = dict(path=rel, script=key, activation=activation)
        try:
            if verified is not None and path.stat().st_size > MAX_SCRIPT_BYTES:
                from .recovery import hash_file
                row.update(status="manual", reason="oversized_script", sha256=hash_file(path))
                return row, None, None
            data = _read(path)
            row.update(sha256=digest(data))
            if key in records:
                row["xxh32"] = xxh32(data)
            if verified and verified.get(rel) == row["sha256"]:
                row.update(status="reviewed_keep", rule="verified_502")
                return row, None, None
            if digest(data) != new_hash.get(key) and target["version"] == "5.02" and base:
                choice = state_bridge(key, data, new_hash.get(key), state_peer)
                if not choice:
                    choice = historical(key, data, _read(new[key]) if key in new else None, new_hash)
                if choice:
                    details, candidate, conflict = choice
                    row.update(details)
                    return row, candidate, conflict
            if key not in old_hash:
                if key in new:
                    row["status"] = "matches_target" if digest(data) == new_hash[key] else "no_base"
                    if (from_version in ("5.00b", "5.00c", "5.01") and key not in profiles()["bases"][from_version]
                            and not (from_version == "5.00c" and key.endswith("/startupexperiencemenu.ws"))):
                        row["status"] = "unchanged_native"
                else:
                    row["status"] = "unknown_origin" if key.split("/")[0] in ("engine", "game", "core") else "custom_unchecked"
                    if base and row["status"] == "custom_unchecked" and (b"set" in data or b"map" in data or b"\0" in data):
                        converted, edits, warnings = analyze(data)
                        if warnings:
                            row.update(status="manual", reason="ambiguous_custom_identifiers")
                        elif edits:
                            row.update(status="candidate", rule="function_local_set_map", identifier_edits=len(edits))
                            return row, converted, None
                return row, None, None
            if key not in new:
                row["status"] = "removed"
                return row, None, None
            if key not in changes:
                row["status"] = "unchanged_native"
                return row, None, None
            a, b = recovered[key] if from_version else _read(old[key]), _read(new[key])
            if digest(a) != old_hash[key] or digest(b) != new_hash[key]:
                raise SafetyError("Native scripts changed while planning")
            details, candidate, conflict = plan_script(data, a, b, git)
            row.update(details)
            if candidate is not None:
                row["rule"] = "three_way"
            return row, candidate, conflict
        except (ScriptError, UnicodeError) as exc:
            row.update(status="manual", reason=type(exc).__name__ if isinstance(exc, UnicodeError) else str(exc))
            return row, None, None

    # Workers only share read-only inputs. One writer owns the output tree so
    # parallel merges cannot race on creating or checking a shared directory.
    rows = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        for start in range(0, len(scripts), 16):
            for row, candidate, conflict in pool.map(preview, scripts[start:start + 16]):
                rows.append(row)
                rel = row["path"]
                if conflict is not None:
                    path = safe_relative(dest / "conflicts", rel + ".txt")
                    path.parent.mkdir(parents=True, exist_ok=True)
                    with path.open("xb") as stream:
                        stream.write(conflict.encode())
                if candidate is not None:
                    path = safe_relative(dest / "candidate", rel)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    with path.open("xb") as stream:
                        stream.write(candidate)
                    row["candidate_sha256"] = digest(candidate)
                    if digest(path.read_bytes()) != row["candidate_sha256"]:
                        raise SafetyError("Candidate verification failed")
    groups = defaultdict(list)
    with (dest / "preview.diff").open("w", encoding="utf-8", newline="") as diff:
        for row in rows:
            groups[row["script"]].append(row)
            if "sha256" not in row or row.get("reason") == "oversized_script":
                continue
            rel = row["path"]
            original = _read(safe_relative(source, rel, writable=True))
            if digest(original) != row["sha256"]:
                raise SafetyError("Source changed while planning")
            if "candidate_sha256" in row:
                candidate = _read(safe_relative(dest / "candidate", rel))
                try:
                    before_text = decode(original)[0]
                except UnicodeDecodeError:
                    if row.get("rule") != "verified_local_splice":
                        raise
                    before_text = original.decode("cp1252")
                    row["encoding_change"] = "cp1252-to-utf8"
                diff.writelines(difflib.unified_diff(before_text.splitlines(True),
                                decode(candidate)[0].splitlines(True), "a/" + rel, "b/" + rel))
    merges = audit(groups, records)
    for group in merges:
        members = groups.get(group["script"], [])
        affected = "review_whole_group" in group["issues"]
        group["blocked_by_peer"] = sum(m["status"] == "candidate" and affected for m in members)
        for row in members:
            if row["status"] == "candidate":
                row["group_issues"] = group["issues"]
    diagnostics = _errors(log, new, groups, dest, source)
    counts = Counter(row["status"] for row in rows)
    checks = dict(empty_selection=not rows, base_missing=base is None, unknown_base=base is not None and base["version"] == "unknown",
                  unknown_target=target["version"] == "unknown", settings_missing=settings_path is None,
                  settings_review=bool(flags), script_review=any(counts[k] for k in REVIEW),
                  merger_review=any(m["issues"] or m["needs_refresh"] for m in merges),
                  only_custom=bool(rows) and counts["custom_unchecked"] == len(rows),
                  compiler_errors=bool(diagnostics.get("error_count")))
    reasons = [k for k, v in checks.items() if v]
    summary = dict(scripts=len(rows), native_changed=len(changes) if base and not from_version else None,
                   recovered_paths=len(recovered) if from_version else None,
                   conflict_blocks=sum(row.get("blocks", 0) for row in rows),
                   blocked_by_peer=sum(m["blocked_by_peer"] for m in merges),
                   overrides_affected=sum(row["script"] in changes or row.get("rule") in
                                          ("verified_local_splice", "superseded_override", "meditation_existing_speed", "meditation_502")
                                          for row in rows) if base else None,
                   candidates=counts["candidate"], conflicts=counts["conflict"], by_status=dict(counts),
                   matched_sources=sum(m["matched_sources"] for m in merges), review_required=bool(reasons))
    from .review import guide_matches, eligible, summary_english, propose_settings
    settings_hash = inputs.get(settings_path)
    inventory_hash = inputs.get(inventory_path)
    proposed = propose_settings(settings_path, before, dest) if settings_path and before else 0
    if any(digest(_read(p)) != h for p, h in inputs.items()):
        raise SafetyError("Settings or inventory changed during preview")
    report = dict(kind="migration-preview", schema_version=1, tool_version=__version__,
                  engine="git" if git else "portable",
                  settings_sha256=settings_hash, inventory_sha256=inventory_hash, hints=guide_matches(rows),
                  settings_proposal=proposed,
                  target=target, base=base, summary=summary, files=rows, settings_review=flags, skipped=skipped,
                  merges=merges, log=diagnostics, review_reasons=reasons, installed=False, runtime_tested=False)
    summary.update(eligible_files=len(eligible(report, True)), standalone_files=len(eligible(report, False)),
                   rules=dict(Counter(row["rule"] for row in rows if "rule" in row)))
    (dest / "migration.md").write_bytes(summary_english(report).encode())
    (dest / "migration.zh.md").write_bytes(_markdown(report).encode())
    (dest / "migration.json").write_bytes(json_bytes(report))
    return dict(report=str(dest / "migration.md"), **summary)
