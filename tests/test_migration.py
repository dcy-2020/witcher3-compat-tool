"""Synthetic fixtures only. No game or third-party mod code."""
from contextlib import redirect_stdout, redirect_stderr
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from w3compat.cli import main
from w3compat.inventory import inventory, xxh32
from w3compat.migration import migrate, snapshot
from w3compat.paths import SafetyError
from w3compat.rebase import git_executable, plan_script
from w3compat.scan import scan
from w3compat.transaction import apply, stage

OLD = b"function Hue() { old(); }\n\nfunction Marker() { common(); }\n\nfunction Size() { original(); }\n"
MOD = OLD.replace(b"original()", b"custom()")
NEW = OLD.replace(b"old()", b"fresh()") + b"\n"
EXPECTED = MOD.replace(b"old()", b"fresh()")
GIT = git_executable()


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.work = Path(self.tmp.name)
        self.game = self.work / "Game"
        self.base = self.work / "baseline"
        self.out = self.work / "preview"
        self.native = self.game / "content/content0/scripts/game/palette.ws"
        self.mod = self.game / "Mods/modTint/content/scripts/game/palette.ws"
        self.config = self.work / "mods.settings"
        self.config.write_text("[modTint]\nEnabled=1\n", encoding="utf-8")
        for p, data in [(self.base / "game/Palette.ws", OLD), (self.native, NEW), (self.mod, MOD)]:
            p.parent.mkdir(parents=True)
            p.write_bytes(data)

    def run_preview(self, **kwargs):
        return migrate(self.game, self.out, self.base, settings_path=self.config, **kwargs)

    def report(self):
        return json.loads((self.out / "migration.json").read_text("utf-8"))

    def test_false_and_zero_are_inactive(self):
        for value in ("false", "FALSE", "False", "0"):
            self.config.write_text(f"[MODTINT]\nEnabled={value}\n")
            self.assertEqual(scan(self.game, self.config)["summary"]["active_mods"], 0)

    def test_duplicate_sections_cannot_stage(self):
        for second in ("MODTINT", "modTint"):
            self.config.write_text(f"[modTint]\nEnabled=1\n[{second}]\nEnabled=false\n")
            report = scan(self.game, self.config)
            self.assertEqual(report["findings"][0]["code"], "ambiguous_mod_settings")
            with self.assertRaises(SafetyError):
                stage(self.game, self.out, self.config)

    def test_previously_disabled_mod_is_not_reenabled(self):
        prior = self.work / "previous.settings"
        orig = b"[modTint]\nEnabled=false\n"
        prior.write_bytes(orig)
        self.config.write_bytes(orig)
        result = self.run_preview(before_settings=prior)
        self.assertEqual(result["scripts"], 0)
        self.assertEqual(self.config.read_bytes(), orig)

    def test_snapshot_drift_rejected(self):
        dest = self.work / "snapshot"
        snapshot(self.game, dest, self.config)
        self.assertEqual((dest / "scripts/game/palette.ws").read_bytes(), NEW)
        (dest / "scripts/game/palette.ws").write_bytes(b"edited")
        with self.assertRaises(SafetyError):
            migrate(self.game, self.out, dest)
        self.assertFalse(self.out.exists())

    def test_snapshot_settings_change_and_output_guards(self):
        dest = self.work / "snapshot"
        snapshot(self.game, dest, self.config)
        (dest / "mods.settings").write_bytes(b"edited")
        with self.assertRaises(SafetyError):
            migrate(self.game, self.out, dest)
        with self.assertRaises(SafetyError):
            snapshot(self.game, self.game / "content/other")
        with self.assertRaises(SafetyError):
            snapshot(self.game, dest)
        with self.assertRaises(SafetyError):
            migrate(self.game, self.game / "Mods/modTint/preview", self.base)
        with self.assertRaises(SafetyError):
            migrate(self.game, self.base / "report", self.base)

    def test_no_baseline_diagnostic_does_not_echo_log(self):
        log = self.work / "errors.txt"
        log.write_text("Error [sample]a.ws(2): Could not find function 'Mix'\n"
                       "Error example-secret\nWarning example-secret\n")
        self.native.write_bytes(b"// function Mix() {}\nfunction Mix(hue : int) {}")
        self.mod.write_bytes(b"function Mix() {}")
        result = migrate(self.game, self.out, log=log)
        report = self.report()
        self.assertEqual(result["by_status"]["no_base"], 1)
        self.assertIsNone(result["overrides_affected"])
        self.assertIn("无法判断哪些覆盖受更新影响", (self.out / "migration.zh.md").read_text("utf-8"))
        self.assertEqual(report["log"]["error_count"], 2)
        self.assertEqual(report["log"]["unparsed_errors"], 1)
        self.assertEqual(report["log"]["warning_count"], 1)
        self.assertFalse(report["log"]["symbols"][0]["potential_providers"][0]["overrides"][0]["before"])
        self.assertNotIn("example-secret", json.dumps(report))
        self.assertNotIn(str(self.work), str(report))
        self.assertFalse((self.out / "candidate").exists())

    def test_custom_only_is_not_a_success_claim(self):
        local = self.mod.parent.parent / "local/custom.ws"
        local.parent.mkdir()
        self.mod.rename(local)
        self.run_preview()
        self.assertIn("only_custom", self.report()["review_reasons"])

    def test_inventory_cannot_claim_mismatched_input(self):
        inv = self.work / "inventory.xml"
        inv.write_text("<MergeInventory><Merge><RelativePath>game/palette.ws</RelativePath>"
                       "<MergedModName>modMerged</MergedModName>"
                       '<IncludedMod Hash="DEADBEEF">modTint</IncludedMod></Merge></MergeInventory>')
        before = inv.read_bytes()
        self.run_preview(inventory_path=inv)
        group = self.report()["merges"][0]
        self.assertEqual(group["matched_sources"], 0)
        self.assertIn("membership_mismatch", group["issues"])
        self.assertIn("source_hash_mismatch", group["issues"])
        self.assertEqual(inv.read_bytes(), before)

    def test_module_removed_and_unknown_custom(self):
        self.native.rename(self.native.with_name("other.ws"))
        self.mod.with_name("newfile.ws").write_bytes(MOD)
        result = self.run_preview()
        self.assertEqual(result["by_status"], {"removed": 1, "unknown_origin": 1})

    def test_same_tree_and_mixed_case_paths(self):
        self.native.write_bytes(OLD)
        result = self.run_preview()
        self.assertEqual(result["by_status"], {"unchanged_native": 1})
        self.assertEqual(result["candidates"], 0)

    def test_bad_encoding_is_review_only(self):
        self.mod.write_bytes(b"\xa9 \x86")
        result = self.run_preview()
        self.assertEqual(result["by_status"], {"manual": 1})
        self.assertFalse((self.out / "candidate").exists())

    def test_parallel_previews_use_a_single_writer(self):
        for i in range(18):
            name = f"color{i}.ws"
            self.native.with_name(name).write_bytes(NEW)
            self.mod.with_name(name).write_bytes(MOD)
            (self.base / "game" / name).write_bytes(OLD)
        writer = threading.get_ident()
        writes = []
        original_open = Path.open

        def checked_open(path, mode="r", *args, **kwargs):
            if "candidate" in path.parts and ("x" in mode or "w" in mode):
                writes.append(threading.get_ident())
            return original_open(path, mode, *args, **kwargs)

        with patch("w3compat.migration.plan_script", return_value=({"status": "candidate"}, EXPECTED, None)), \
                patch.object(Path, "open", checked_open):
            self.assertEqual(self.run_preview()["candidates"], 19)
        self.assertEqual(writes, [writer] * 19)

    def test_portable_fallback_requires_separated_edits(self):
        self.assertEqual(plan_script(MOD, OLD, NEW, None)[1], EXPECTED)
        overlapping = OLD.replace(b"old()", b"replacement()")
        self.assertEqual(plan_script(overlapping, OLD, NEW, None)[0]["status"], "conflict")

    def test_merger_hash_vectors_and_invalid_xml(self):
        self.assertEqual(xxh32(b""), "2CC5D05")
        self.assertEqual(xxh32(b"a"), "550D7456")
        self.assertEqual(xxh32(b"abcdefghijklmnopqrstuvwxyz"), "63A14D5F")
        path = self.work / "inventory.xml"
        for text in ("<truncated", "<!DOCTYPE x><MergeInventory/>", "<other/>"):
            path.write_text(text)
            with self.assertRaises(SafetyError):
                inventory(path)

    def test_cli_review_exit_is_three(self):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            result = main(["migrate", "--game-root", str(self.game), "--out", str(self.out)])
        self.assertEqual(result, 3)
        self.assertTrue((self.out / "migration.md").is_file())

    @unittest.skipUnless(GIT, "Git merge-file unavailable")
    def test_verified_candidate_and_isolation(self):
        report = self.run_preview()
        proposed = self.out / "candidate" / self.mod.relative_to(self.game)
        self.assertEqual(report["candidates"], 1)
        self.assertEqual(proposed.read_bytes(), EXPECTED)
        self.assertTrue(self.report()["files"][0]["reverse_verified"])
        self.assertEqual(self.mod.read_bytes(), MOD)
        self.assertEqual(self.native.read_bytes(), NEW)
        self.assertFalse((self.out / "plan.json").exists())
        with self.assertRaisesRegex(SafetyError, "cannot be installed"):
            apply(self.game, self.out, self.work / "transactions")
        self.assertEqual(self.mod.read_bytes(), MOD)

    @unittest.skipUnless(GIT, "Git merge-file unavailable")
    def test_keep_encoding_and_mixed_line_endings(self):
        raw = MOD.replace(b"\n", b"\r\n").replace(b"common(); }\r\n", b"common(); }  \n")
        utf16 = b"\xff\xfe" + raw.decode().encode("utf-16-le")
        out = plan_script(utf16, OLD, NEW, GIT)[1]
        self.assertEqual(out, utf16.replace("old()".encode("utf-16-le"), "fresh()".encode("utf-16-le")))

    @unittest.skipUnless(GIT, "Git merge-file unavailable")
    def test_conflicting_group_never_looks_ready(self):
        other = self.game / "Mods/modMerged/content/scripts/game/palette.ws"
        other.parent.mkdir(parents=True)
        other.write_bytes(OLD.replace(b"old()", b"another()"))
        inv = self.work / "inventory.xml"
        inv.write_text("<MergeInventory><Merge><RelativePath>game\\palette.ws</RelativePath>"
                       "<MergedModName>modMerged</MergedModName>"
                       f'<IncludedMod Hash="{xxh32(MOD)}">modTint</IncludedMod></Merge></MergeInventory>')
        result = self.run_preview(inventory_path=inv)
        self.assertEqual(result["conflicts"], 1)
        self.assertEqual(result["blocked_by_peer"], 1)
        self.assertEqual(result["matched_sources"], 1)
        self.assertIn("review_whole_group", self.report()["merges"][0]["issues"])
        self.assertEqual(len(list((self.out / "conflicts").rglob("*.txt"))), 1)
        self.assertFalse((self.out / "candidate" / other.relative_to(self.game)).exists())

    @unittest.skipUnless(GIT, "Git merge-file unavailable")
    def test_snapshot_and_separate_mod_directory(self):
        old_game = self.work / "old"
        old_file = old_game / self.native.relative_to(self.game)
        old_file.parent.mkdir(parents=True)
        old_file.write_bytes(OLD)
        snapshot(old_game, self.out, self.config)
        self.config.write_text("[modTint]\nEnabled=false\n")
        self.mod.rename(self.mod.with_suffix(".orig"))
        source = old_game / self.mod.relative_to(self.game)
        source.parent.mkdir(parents=True)
        source.write_bytes(MOD)
        preview = self.work / "other"
        result = migrate(self.game, preview, self.out, old_game, self.config)
        self.assertEqual(result["candidates"], 1)
        doc = json.loads((preview / "migration.json").read_text("utf-8"))
        self.assertEqual(doc["settings_review"][0]["activation"], "newly_disabled")
        self.assertEqual(source.read_bytes(), MOD)
        self.assertIn("false", self.config.read_text())

    @unittest.skipUnless(GIT, "Git merge-file unavailable")
    def test_unrelated_source_and_repeat_merge_are_not_candidates(self):
        for source in [EXPECTED, b"function CompletelyDifferent() { unrelated(); }"]:
            self.assertEqual(plan_script(source, OLD, NEW, GIT)[0]["status"], "manual")
