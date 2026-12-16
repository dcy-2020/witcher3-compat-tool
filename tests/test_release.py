"""Synthetic end-to-end tests. Do not add proprietary input files here."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from w3compat.install import install, refreshed
from w3compat.inventory import inventory, xxh32
from w3compat.migration import _index, migrate, TREES
from w3compat.paths import SafetyError
from w3compat.profiles import historical, index, reconstruct
from w3compat import profiles
from w3compat.review import propose_settings
from w3compat.scan import digest
from w3compat.transaction import rollback

BASE = b"function Tone() { old(); }\n\nfunction Stub() { common(); }\n\nfunction Size() { original(); }\n"
MOD = BASE.replace(b"original()", b"custom()")
NEW = BASE.replace(b"old()", b"fresh()")
RESULT = MOD.replace(b"old()", b"fresh()")


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.target = self.work / "Target"
        self.source = self.work / "Source"
        self.base = self.work / "Old"
        self.out = self.work / "review"
        self.backup = self.work / "transactions"
        self.cfg = self.work / "mods.settings"
        self.cfg.write_bytes(b"[modOne]\nEnabled=1\n[modMergedFiles]\nEnabled=1\n")
        self.inventory = self.work / "MergeInventory.xml"
        self.natives = self.target / "content/content0/scripts"
        self.rel = Path("Mods/modOne/content/scripts/game/tint.ws")
        self.file = self.source / self.rel
        self.merged = self.source / "Mods/modMergedFiles/content/scripts/game/tint.ws"
        for p, data in ((self.base / "game/tint.ws", BASE), (self.natives / "game/tint.ws", NEW), (self.file, MOD)):
            p.parent.mkdir(parents=True)
            p.write_bytes(data)
        self.args = dict(base_scripts=self.base, mods_root=self.source, settings_path=self.cfg)
        mapping = {_index(self.natives)[2]["sha256"]: "5.02", _index(self.base)[2]["sha256"]: "4.04"}
        for guard in (patch.dict(TREES, mapping), patch("w3compat.transaction.require_game_closed"),
                      patch("w3compat.install.require_game_closed"), patch("w3compat.migration.git_executable", return_value=None)):
            guard.start()
            self.addCleanup(guard.stop)

    def preview(self):
        return migrate(self.target, self.out, **self.args)

    def deploy(self, **kw):
        return install(self.target, self.out, self.backup, **self.args, **kw)

    def group(self, conflict=False):
        self.merged.parent.mkdir(parents=True)
        self.merged.write_bytes(BASE.replace(b"old()", b"collision()") if conflict else MOD)
        self.inventory.write_bytes((
            "<MergeInventory>\r\n<!-- retain -->\r\n<Merge><RelativePath>game\\tint.ws</RelativePath>"
            f"<IncludedMod Hash='{xxh32(MOD)}'>modOne</IncludedMod>"
            "<MergedModName>modMergedFiles</MergedModName></Merge>\r\n</MergeInventory>\r\n").encode())
        self.args["inventory_path"] = self.inventory

    def test_standalone_install_and_rollback(self):
        self.assertEqual(self.preview()["eligible_files"], 1)
        self.assertEqual(self.deploy()["status"], "dry_run")
        self.assertFalse(self.backup.exists())
        self.assertEqual(self.file.read_bytes(), MOD)
        report = self.deploy(apply=True)
        self.assertEqual(self.file.read_bytes(), RESULT)
        self.assertEqual((self.natives / "game/tint.ws").read_bytes(), NEW)
        rollback(self.source, Path(report["transaction"]), True)
        self.assertEqual(self.file.read_bytes(), MOD)

    def test_missing_settings_or_changed_input_blocks_install(self):
        self.preview()
        self.cfg.write_bytes(b"[modOne]\nEnabled=false\n")
        with self.assertRaises(SafetyError):
            self.deploy(apply=True)
        self.args["settings_path"] = None
        with self.assertRaises(SafetyError):
            self.deploy(apply=True)
        self.assertEqual(self.file.read_bytes(), MOD)

    def test_tampering_cannot_approve_a_candidate(self):
        self.preview()
        f = self.out / "candidate" / self.rel
        f.write_bytes(b"forged")
        with self.assertRaises(SafetyError):
            self.deploy(apply=True)
        path = self.out / "migration.json"
        doc = json.loads(path.read_bytes())
        doc["files"][0]["candidate_sha256"] = digest(b"forged")
        path.write_text(json.dumps(doc), encoding="utf-8")
        with self.assertRaises(SafetyError):
            self.deploy(apply=True)
        self.assertEqual(self.file.read_bytes(), MOD)

    def test_ambiguous_inventory_cannot_rewrite_other_elements(self):
        self.group()
        raw = self.inventory.read_bytes().replace(b"retain", b"<IncludedMod Hash='0'>")
        with self.assertRaises(SafetyError):
            refreshed(raw, {("game/tint.ws", "modone"): (xxh32(MOD), xxh32(RESULT))})

    def test_group_is_opt_in_and_rolls_back_metadata(self):
        self.group()
        original = self.inventory.read_bytes()
        report = self.preview()
        self.assertEqual((report["standalone_files"], report["eligible_files"]), (0, 2))
        self.assertEqual(self.deploy()["eligible_files"], 0)
        applied = self.deploy(include_merges=True, apply=True)
        self.assertEqual(applied["applied_files"], 3)
        self.assertEqual(inventory(self.inventory)["game/tint.ws"][1]["modone"], xxh32(RESULT))
        self.assertEqual(self.inventory.read_bytes(), original.replace(xxh32(MOD).encode(), xxh32(RESULT).encode()))
        txn = Path(applied["transaction"])
        with self.assertRaises(SafetyError):
            rollback(self.source, txn, True)
        self.assertEqual(self.file.read_bytes(), RESULT)
        rollback(self.source, txn, True, self.inventory)
        self.assertEqual(self.inventory.read_bytes(), original)
        self.assertEqual(self.file.read_bytes(), MOD)
        self.assertEqual(self.merged.read_bytes(), MOD)

    def test_dirty_group_excluded_even_in_partial_mode(self):
        self.group(True)
        report = self.preview()
        self.assertEqual((report["blocked_by_peer"], report["eligible_files"]), (1, 0))
        with self.assertRaises(SafetyError):
            self.deploy(include_merges=True, allow_partial=True, apply=True)
        self.assertEqual(self.file.read_bytes(), MOD)

    def test_unknown_base_requires_confirmation(self):
        (self.base / "extra.ws").write_bytes(BASE)
        self.assertEqual(self.preview()["eligible_files"], 0)
        with self.assertRaises(SafetyError):
            self.deploy(apply=True)
        self.assertEqual(self.deploy(trust_base=True)["eligible_files"], 1)

    def test_unknown_target_never_installed(self):
        (self.natives / "extra.ws").write_bytes(NEW)
        self.preview()
        with self.assertRaises(SafetyError):
            self.deploy(trust_base=True, allow_partial=True, apply=True)
        self.assertFalse(self.backup.exists())

    def test_partial_explicit_and_conflicted_file_unchanged(self):
        extra = self.file.parent / "external.ws"
        extra.write_bytes(BASE)
        self.preview()
        with self.assertRaises(SafetyError):
            self.deploy(apply=True)
        self.assertEqual(self.deploy(apply=True, allow_partial=True)["applied_files"], 1)
        self.assertEqual(extra.read_bytes(), BASE)

    def test_hash_only_ancestor_recovery(self):
        item = [digest(NEW), digest(BASE), [[0, 1, [digest(BASE.splitlines()[0])]]]]
        self.assertEqual(reconstruct(item, NEW, [MOD]), BASE)
        self.assertIsNone(reconstruct(item, NEW, [RESULT]))
        self.assertIsNone(reconstruct([item[0], digest(MOD), item[2]], NEW, [MOD]))
        self.args.pop("base_scripts")
        self.args["from_version"] = "4.04"
        with patch.dict(index()["bases"]["4.04"], {"game/tint.ws": item}):
            self.assertEqual(self.preview()["candidates"], 1)
            self.assertEqual(self.deploy()["eligible_files"], 1)

    def test_cross_mod_state_bridge_requires_a_unique_active_peer(self):
        peer = ("Mods/modPeer/.../peer.ws", profiles.STATE_PEER, self.file, "selected")
        with patch.object(profiles, "PEER_HASH", digest(MOD)):
            self.assertTrue(profiles.has_state_peer([peer], Path.read_bytes))
            self.assertFalse(profiles.has_state_peer([peer, peer], Path.read_bytes))
            self.assertFalse(profiles.has_state_peer([(*peer[:3], "newly_disabled")], Path.read_bytes))
            self.assertFalse(profiles.has_state_peer([peer], lambda _: NEW))
        raw = b"class W3BoltProjectile extends W3ArrowProjectile {}"
        result = b"statemachine " + raw
        with patch.multiple(profiles, CLASS_HASH=digest(raw), PATCHED_HASH=digest(result)):
            args = (profiles.BOLT, raw, profiles.VANILLA_HASH)
            self.assertEqual(profiles.state_bridge(*args, True)[1], result)
            self.assertIsNone(profiles.state_bridge(*args, False))
            self.assertIsNone(profiles.state_bridge(profiles.BOLT, raw, "changed", True))
            self.assertIsNone(profiles.state_bridge(profiles.BOLT, result, profiles.VANILLA_HASH, True))

    def test_profile_and_local_inputs_mutually_exclusive(self):
        self.args.update(from_version="4.04")
        with self.assertRaises(SafetyError):
            self.preview()

    def test_exact_adapter_rejects_drift_and_wrong_path(self):
        recipes = {digest(MOD): ["game/tint.ws", digest(NEW), digest(RESULT), "utf", [[0, 0, 4], [1, 4, 1]]]}
        with patch.dict(index()["recipes"], recipes):
            self.assertEqual(historical("game/tint.ws", MOD, NEW, {})[1], RESULT)
            self.assertIsNone(historical("game/other.ws", MOD, NEW, {}))
            self.assertIsNone(historical("game/tint.ws", MOD + b" ", NEW, {}))
            self.assertIsNone(historical("game/tint.ws", MOD, BASE, {}))

    def test_settings_copy_only_on_exact_equivalence(self):
        before = self.work / "before"
        old = self.cfg.read_bytes()
        before.write_bytes(old)
        new = old + b"[modone]\nEnabled=false\n"
        self.cfg.write_bytes(new)
        self.assertEqual(propose_settings(self.cfg, before, self.work), 1)
        self.assertEqual((self.work / "proposed.mods.settings").read_bytes(), old)
        self.assertEqual(self.cfg.read_bytes(), new)
        self.cfg.write_bytes(new.replace(b"Enabled=1", b"Enabled=0"))
        self.assertEqual(propose_settings(self.cfg, before, self.work), 0)

    def test_distributed_index_has_no_absolute_or_parent_paths(self):
        db = index()
        self.assertEqual(set(db["bases"]), {"4.04", "5.00b", "5.00c", "5.01"})
        self.assertEqual(len(db["bases"]["4.04"]), 123)
        for path in [p for table in db["bases"].values() for p in table] + [
                row[0] for cat in ("recipes", "custom", "imports") for row in db[cat].values()]:
            self.assertNotRegex(path, r"(^/|:|\\|\.\.)")
            self.assertTrue(path.endswith(".ws"))
