"""Bounded, reversible operations for in-place automatic migration."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import uuid

from . import __version__
from .paths import OFFICIAL_DLC, SafetyError, game_root, is_link, reject_links, safe_relative
from .scan import digest
from .transaction import atomic_write, json_bytes, operation_lock, require_game_closed

CACHE = "content/content0/x64.final.redscripts"
PC = "bin/config/r4game/user_config_matrix/pc/"
RUNS = ".w3compat"
MANIFEST = "auto-transaction.json"
CONFIG = "profile/mods.settings"
BROKEN = "ee052f2cb71d4f054c04fa0b0acaea35efc0984614e01ba477c580546dcc3972"
RESTORED = "94ca4f4af952ea4ee746b979f891e283b3560cca392582e0b42a741df670d8e8"
REPLACE = ("write", "inventory", "settings")
ASSETS = {".ws", ".w3strings", ".bundle", ".xml", ".csv", ".ini"}
NEW = {"modfriendlystash": "game/gui/menus/glossarymainmenu.ws",
       "modfriendlyhud": "game/gui/main_menu/ingamemenu/igmoptions.ws"}


def new_run(root):
    name = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:10]
    path = reject_links(root / RUNS / name)
    path.mkdir(parents=True)
    return path


def hash_file(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def tree_hash(path):
    h = hashlib.sha256()
    if not path.is_dir():
        raise SafetyError("Missing mod directory")
    def failed(exc):
        raise exc
    for base, dirs, files in os.walk(path, onerror=failed):
        dirs.sort()
        file_names = set(files)
        for name in dirs + sorted(files):
            p = Path(base) / name
            if is_link(p):
                raise SafetyError("Linked file in mod directory")
            h.update(p.relative_to(path).as_posix().encode() + b"\0")
            if name in file_names:
                h.update(hash_file(p).encode())
    return h.hexdigest()


def valid_owner(kind, name):
    name = name.casefold()
    return ((kind == "Mods" and name.startswith("mod")) or
            (kind == "dlc" and name not in OFFICIAL_DLC and not name.startswith(("~", "."))))


def target(root, rel, action):
    if action == "settings" and rel == CONFIG:
        from .automatic import documents
        return reject_links(documents() / "The Witcher 3" / "mods.settings")
    path = safe_relative(root, rel)
    parts = rel.split("/")
    if any(p.endswith((" ", ".")) or any(ord(c) < 32 for c in p) for p in parts):
        raise SafetyError("Unsafe path component")
    if action == "cache" and rel == CACHE:
        return path
    if action == "inventory" and parts[-1] == "MergeInventory.xml" and len(parts) <= 2:
        if len(parts) == 1 or (parts[0].casefold() not in ("content", "bin", "dlc", "mods") and not parts[0].startswith(".")):
            return path
    if rel.startswith(PC) and "/" not in rel[len(PC):] and path.suffix.lower() == ".xml":
        from .profiles import index
        if action in ("write", "park") and path.name.lower() in index()["auto"]["menus"].values():
            return path
    if len(parts) >= 2 and valid_owner(*parts[:2]):
        if action == "disable" and len(parts) == 2:
            return path
        sub = "/".join(parts[2:]).lower()
        if (action == "create" and parts[0] == "Mods" and parts[1].lower() in NEW
                and sub == "content/scripts/" + NEW[parts[1].lower()]):
            return path
        if action in ("write", "park"):
            if sub.startswith("content/scripts/") and sub.endswith(".ws"):
                return safe_relative(root, rel, writable=True)
            if sub.startswith("content/") and (path.suffix.lower() in ASSETS - {".ws"} or path.name.lower() == "metadata.store"):
                return path
            if sub == PC + "modgodmodegui.xml":
                return path
    raise SafetyError("Target outside automatic migration scope: " + rel)


def _state(path, action):
    reject_links(path)
    if not path.exists():
        return None
    return tree_hash(path) if action == "disable" else hash_file(path)


def _copy(path, data, expected):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    if hash_file(path) != expected:
        raise SafetyError("Backup or candidate verification failed")


def _move(source, dest):
    reject_links(source)
    reject_links(dest)
    if dest.exists():
        raise SafetyError("Cannot overwrite a recovery file")
    dest.parent.mkdir(parents=True, exist_ok=True)
    source.rename(dest)


def _write(path, data, mode):
    if not mode & stat.S_IWUSR:
        path.chmod(mode | stat.S_IWUSR)
    try:
        atomic_write(path, data, mode)
    except Exception:
        if path.exists():
            path.chmod(mode)
        raise


class Plan:
    def __init__(self, root, folder):
        self.root, self.folder = root, folder
        self.rows = {}

    def add(self, rel, action, reason, data=None, expected=None):
        path = target(self.root, rel, action)
        before = _state(path, action)
        if (action == "create") != (before is None) or (expected and before != expected):
            raise SafetyError("File changed while planning: " + rel)
        after = digest(data) if data is not None else None
        if after == before:
            return
        if rel in self.rows or (after is not None) != (action in (*REPLACE, "create")):
            raise SafetyError("Conflicting actions: " + rel)
        if data is not None:
            _copy(safe_relative(self.folder / "next", rel), data, after)
        self.rows[rel] = dict(path=rel, action=action, reason=reason, before=before, after=after,
                              mode=stat.S_IMODE(path.stat().st_mode) & 0o777 if before else 0o644)

        if action == "create":
            self.rows[rel]["made_dirs"] = [d.relative_to(self.root).as_posix() for d in path.parents
                                           if d.is_relative_to(self.root) and not d.exists()]

    def commit(self):
        root, folder = self.root, self.folder
        rows = list(self.rows.values())
        _validate(root, rows)
        journal = dict(kind="auto", schema=1, version=__version__, root=str(root), files=rows, status="prepared")
        for row in rows:
            rel, op = row["path"], row["action"]
            path = target(root, rel, op)
            if _state(path, op) != row["before"]:
                raise SafetyError("Target changed: " + rel)
            if op in REPLACE:
                _copy(safe_relative(folder / "original", rel), path.read_bytes(), row["before"])
            if row["after"] and hash_file(safe_relative(folder / "next", rel)) != row["after"]:
                raise SafetyError("Candidate changed: " + rel)
        require_game_closed()
        atomic_write(folder / MANIFEST, json_bytes(journal))
        started = []
        try:
            for row in rows:
                rel, op = row["path"], row["action"]
                path = target(root, rel, op)
                if _state(path, op) != row["before"]:
                    raise SafetyError("Target changed during install: " + rel)
                started.append(row)
                if row["after"]:
                    raw = safe_relative(folder / "next", rel).read_bytes()
                    if digest(raw) != row["after"]:
                        raise SafetyError("Candidate changed")
                    if op == "create":
                        ready = safe_relative(folder / "create", rel)
                        _copy(ready, raw, row["after"])
                        _move(ready, path)
                    else:
                        _write(path, raw, row["mode"])
                else:
                    _move(path, safe_relative(folder / "original", rel))
                if _state(path, op) != row["after"]:
                    raise SafetyError("Installed file failed verification: " + rel)
            journal["status"] = "installed"
            atomic_write(folder / MANIFEST, json_bytes(journal))
        except BaseException:
            journal["status"] = "interrupted"
            try:
                _undo(root, folder, started, True)
                journal["status"] = "reverted"
            finally:
                atomic_write(folder / MANIFEST, json_bytes(journal))
            raise


def _validate(root, rows):
    if not isinstance(rows, list) or len(rows) > 30000:
        raise SafetyError("Invalid automatic transaction")
    seen = set()
    for row in rows:
        rel, op = row["path"], row["action"]
        target(root, rel, op)
        if op == "settings" and (row["before"], row["after"]) != (BROKEN, RESTORED):
            raise SafetyError("Unexpected profile change")
        if (rel.casefold() in seen or (op == "create") != (row["before"] is None)
                or (op in (*REPLACE, "create")) != (row["after"] is not None)
                or any(h is not None and not re.fullmatch("[a-f0-9]{64}", h) for h in (row["before"], row["after"]))
                or not 0 <= row["mode"] <= 0o777):
            raise SafetyError("Invalid or duplicate recovery entry")
        seen.add(rel.casefold())
    for name in seen:
        if len(name.split("/")) > 2 and "/".join(name.split("/")[:2]) in seen:
            raise SafetyError("Overlapping recovery entries")


def _undo(root, folder, rows, apply):
    pending = []
    for row in reversed(rows):
        rel, op = row["path"], row["action"]
        path = target(root, rel, op)
        current = _state(path, op)
        if current == row["before"]:
            if op == "disable" and safe_relative(folder / "original", rel).exists():
                raise SafetyError("A disabled directory was recreated: " + rel)
            continue
        if current != row["after"] and op != "cache":
            raise SafetyError("External edit blocks recovery: " + rel)
        backup = safe_relative(folder / "original", rel)
        if row["before"] and _state(backup, op) != row["before"]:
            raise SafetyError("Original missing or changed: " + rel)
        pending.append((row, path, current, backup))
    if apply:
        require_game_closed()
        for row, path, current, backup in pending:
            rel, op = row["path"], row["action"]
            if _state(path, op) != current or (row["before"] and _state(backup, op) != row["before"]):
                raise SafetyError("Concurrent change during recovery: " + rel)
            if op in REPLACE:
                raw = backup.read_bytes()
                if digest(raw) != row["before"]:
                    raise SafetyError("Original changed during rollback")
                _write(path, raw, row["mode"])
            else:
                if current is not None:
                    _move(path, safe_relative(folder / "replaced", rel))
                if row["before"]:
                    _move(backup, path)
            if op == "create":
                for parent in path.parents:
                    if parent.name.lower() == "scripts" or not parent.is_relative_to(root):
                        break
                    if parent.relative_to(root).as_posix() not in row.get("made_dirs", ()):
                        break
                    try:
                        parent.rmdir()
                    except OSError:
                        break
            if _state(path, op) != row["before"]:
                raise SafetyError("Recovery verification failed: " + rel)
    return len(pending)


def restore(root, folder, apply=False):
    root, folder = game_root(root), reject_links(folder)
    if folder.parent != root / RUNS:
        raise SafetyError("Select the original .w3compat run under this game")
    path = reject_links(folder / MANIFEST)
    if path.stat().st_size > 24 * 1024 * 1024:
        raise SafetyError("Oversized transaction")
    with operation_lock(root):
        journal = json.loads(path.read_bytes())
        if (journal.get("kind"), journal.get("schema"), journal.get("root")) != ("auto", 1, str(root)):
            raise SafetyError("Wrong game or automatic transaction")
        if journal.get("status") not in ("prepared", "interrupted", "installed", "restored", "reverted"):
            raise SafetyError("Unknown transaction state")
        _validate(root, journal["files"])
        count = _undo(root, folder, journal["files"], apply)
        if apply:
            journal["status"] = "restored"
            atomic_write(path, json_bytes(journal))
        return dict(status="restored" if apply else "dry_run", files=count, transaction=str(folder))
