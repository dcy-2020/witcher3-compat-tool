"""Synthetic installations only. No player or game files required."""
import contextlib
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch
import zlib

from w3compat import assets, automatic, recovery
from w3compat.cli import main
from w3compat.inventory import inventory, xxh32
from w3compat.localization import convert_strings, crypt, encode, parse
from w3compat.migration import _index, TREES
from w3compat.paths import SafetyError
from w3compat.profiles import index
from w3compat.transaction import rollback

OLD = b"function Color() { old(); }\n\nfunction Stub() { common(); }\n\nfunction Size() { original(); }\n"
NEW = OLD.replace(b"old()", b"fresh()")
MOD = OLD.replace(b"original()", b"custom()")
EXPECTED = MOD.replace(b"old()", b"fresh()")
KEY = "game/synthetic.ws"
BAD = b"<<<<<<<\nbroken\n=======\nother\n>>>>>>>\n"


def localization(text="Text \u96ea"):
    data = text.encode("utf-16-le")
    return (b"RTSW" + struct.pack("<IH", 163, 0) + encode(1) + struct.pack("<III", 32, 0, len(data) // 2)
            + encode(1) + struct.pack("<II", 3, 32) + encode(len(data) // 2) + data + b"\0\0")


def pack(text):
    name = b"test.xml"
    data = zlib.compress(text)
    raw = bytearray(352)
    raw[:8] = b"POTATO70"
    struct.pack_into("<IH", raw, 16, 320, 3)
    raw[32:32 + len(name)] = name
    struct.pack_into("<III", raw, 308, len(text), len(data), 352)
    struct.pack_into("<II", raw, 344, zlib.crc32(text), 1)
    names = b"\0test.xml\0demo.bundle\0"
    meta = (b"\x03VTM" + struct.pack("<III", 6, 0, 0) + encode(len(names)) + names +
            encode(2) + bytes(32) + struct.pack("<8I", 1, 0, len(data), len(text), 1, 1, 0, 0) +
            encode(2) + bytes(20) + struct.pack("<5I", 1, 1, 352, len(data), 0) +
            encode(2) + bytes(24) + struct.pack("<6I", 10, 0, 0, 0, 352, 0) + bytes(4))
    return bytes(raw) + data, meta


class AutoTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.root = self.work / "Game"
        self.native = self.put("content/content0/scripts/" + KEY, NEW)
        self.mod = self.script("modOne", MOD)
        self.cfg = self.work / "The Witcher 3/mods.settings"
        self.cfg.parent.mkdir()
        self.inv = self.root / "Tools/MergeInventory.xml"
        self.db = index()
        for guard in (patch.dict(TREES, {_index(self.root / automatic.NATIVE)[2]["sha256"]: "5.02"}),
                      patch("w3compat.automatic.documents", return_value=self.work),
                      patch("w3compat.automatic.require_game_closed"),
                      patch("w3compat.recovery.require_game_closed"),
                      patch("w3compat.migration.git_executable", return_value=None),
                      patch("w3compat.migration.profile_data", return_value={KEY: OLD})):
            guard.start()
            self.addCleanup(guard.stop)

    def put(self, rel, raw):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(raw)
        return p

    def script(self, mod, data, key=KEY):
        return self.put(f"Mods/{mod}/content/scripts/{key}", data)

    def run_auto(self, **options):
        return automatic.automatic(self.root, **options)

    def test_only_root_reversible_repeat(self):
        cache = self.put(recovery.CACHE, b"old")
        cooked = self.put("content/content0/cookedfinal.redscripts", b"keep")
        report = self.run_auto()
        self.assertEqual(self.mod.read_bytes(), EXPECTED)
        self.assertFalse(cache.exists())
        self.assertEqual(self.run_auto()["status"], "no_changes")
        cache.write_bytes(b"regenerated")
        tx = Path(report["transaction"])
        self.assertEqual(rollback(self.root, tx)["files"], 2)
        rollback(self.root, tx, True)
        self.assertEqual(self.mod.read_bytes(), MOD)
        self.assertEqual(cooked.read_bytes(), b"keep")
        self.assertEqual(cache.read_bytes(), b"old")
        self.assertEqual((tx / "replaced" / recovery.CACHE).read_bytes(), b"regenerated")
        self.assertEqual(rollback(self.root, tx)["files"], 0)

    def test_block_check_and_default(self):
        bad = self.script("modBroken", BAD, "local/book.ws")
        self.assertEqual(self.run_auto(check=True)["status"], "preview")
        self.assertEqual(self.run_auto(disable=False)["status"], "blocked")
        self.assertEqual(self.mod.read_bytes(), MOD)
        self.assertTrue(bad.exists())
        result = self.run_auto()
        self.assertEqual(result["counts"]["disable"], 1)
        self.assertIn("modBroken", Path(result["report"]).read_text("utf-8"))
        self.assertFalse(bad.exists())
        self.assertEqual(self.mod.read_bytes(), EXPECTED)
        rollback(self.root, Path(result["transaction"]), True)
        self.assertEqual(bad.read_bytes(), BAD)

    def test_cli_one_command(self):
        with contextlib.redirect_stdout(io.StringIO()) as stdout:
            code = main(["auto", "--game-root", str(self.root)])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(stdout.getvalue())["status"], "installed")
        self.assertEqual(self.mod.read_bytes(), EXPECTED)

    def test_no_touch_disabled_or_official(self):
        self.cfg.write_bytes(b"[modOne]\nEnabled=0\n")
        dlc = self.put("dlc/bob/content/scripts/" + KEY, BAD)
        other = self.put("Mods/~off/content/scripts/" + KEY, BAD)
        self.assertEqual(self.run_auto()["status"], "no_changes")
        self.assertEqual(dlc.read_bytes(), BAD)
        self.assertEqual(other.read_bytes(), BAD)
        self.assertEqual(self.mod.read_bytes(), MOD)

    def test_known_dependency_disabled_together(self):
        first = self.script("modMagicSpells", BAD, "local/main.ws")
        second = self.script("modMagicSpellsQuestRewards", b"// companion\n", "local/reward.ws")
        dlc = self.put("dlc/MagicSpellsRevamped/content/en.w3strings", localization())
        tx = Path(self.run_auto()["transaction"])
        for p in (first, second, dlc):
            self.assertFalse(p.exists())
        rollback(self.root, tx, True)
        self.assertEqual(dlc.read_bytes(), localization())

    def test_retired_import_and_comments(self):
        bad = self.script("modOld", b"import function GetMarketingProxy();\n", "local/test.ws")
        good = self.script("modNew", b"// GetMarketingProxy()\n", "local/good.ws")
        self.run_auto()
        self.assertFalse(bad.exists())
        self.assertTrue(good.exists())

    def pair(self):
        merged = self.script("mod0000_MergedFiles", MOD)
        self.inv.parent.mkdir()
        self.inv.write_bytes((f'<MergeInventory><Merge><RelativePath>{KEY}</RelativePath>'
                              f'<IncludedMod Hash="{xxh32(MOD)}">modOne</IncludedMod>'
                              '<MergedModName>mod0000_MergedFiles</MergedModName></Merge></MergeInventory>').encode())
        return merged

    def test_find_inventory_refresh_and_restore(self):
        merged = self.pair()
        before = self.inv.read_bytes()
        tx = Path(self.run_auto()["transaction"])
        self.assertEqual(merged.read_bytes(), EXPECTED)
        self.assertEqual(inventory(self.inv)[KEY][1]["modone"], xxh32(EXPECTED))
        rollback(self.root, tx, True)
        self.assertEqual(self.inv.read_bytes(), before)

    def test_infer_merge_without_xml(self):
        merged = self.script("mod0000_MergedFiles", MOD)
        self.run_auto()
        self.assertEqual(merged.read_bytes(), EXPECTED)
        self.assertEqual(self.mod.read_bytes(), EXPECTED)
        self.assertFalse(self.inv.exists())

    def test_stale_merge_detached(self):
        merged = self.pair()
        self.mod.write_bytes(BAD)
        report = self.run_auto()
        self.assertEqual(report["counts"]["disable"], 1)
        self.assertFalse(merged.exists())
        self.assertEqual(inventory(self.inv), {})
        rollback(self.root, Path(report["transaction"]), True)
        self.assertEqual(merged.read_bytes(), MOD)

    def test_unresolved_overlap_and_no_marker_install(self):
        other = self.script("modSecond", MOD)
        self.assertEqual(self.run_auto()["counts"]["disable"], 2)
        self.assertFalse(self.mod.exists())
        self.assertFalse(other.exists())

    def test_ambiguous_setting(self):
        self.cfg.write_bytes(b"[modOne]\nEnabled=1\n[modone]\nEnabled=false\n")
        result = self.run_auto()
        self.assertEqual(result["counts"]["disable"], 1)
        self.assertFalse(self.mod.exists())
        self.assertTrue(self.cfg.read_bytes().endswith(b"Enabled=false\n"))

    def test_invalid_target_and_running_game(self):
        self.native.write_bytes(NEW + b" ")
        with self.assertRaises(SafetyError):
            self.run_auto()
        self.native.write_bytes(NEW)
        with patch("w3compat.recovery.require_game_closed", side_effect=SafetyError("running")):
            with self.assertRaises(SafetyError):
                self.run_auto()
        self.assertEqual(self.mod.read_bytes(), MOD)

    def test_manual_edit_blocks_whole_restore(self):
        self.script("modBad", BAD, "local/test.ws")
        tx = Path(self.run_auto()["transaction"])
        self.mod.write_bytes(b"changed")
        with self.assertRaises(SafetyError):
            rollback(self.root, tx, True)
        self.assertFalse((self.root / "Mods/modBad").exists())
        self.assertEqual(self.mod.read_bytes(), b"changed")

    def test_fault_rolls_back_prior_moves(self):
        bad = self.script("modBad", BAD, "local/test.ws")
        with patch("w3compat.recovery._write", side_effect=OSError("test")):
            with self.assertRaises(OSError):
                self.run_auto()
        self.assertEqual(bad.read_bytes(), BAD)
        self.assertEqual(self.mod.read_bytes(), MOD)
        journal = next((self.root / recovery.RUNS).glob("*/" + recovery.MANIFEST))
        self.assertEqual(json.loads(journal.read_bytes())["status"], "reverted")

    def test_manifest_cannot_target_native_or_saves(self):
        for path, op in (("content/content0/cookedfinal.redscripts", "cache"),
                         ("dlc/ep1", "disable"), ("Mods/~off", "disable"), ("Mods/modABC.", "disable"),
                         ("Mods/modOne/../modTwo", "disable"), ("bin/launcher.exe", "park"),
                         ("profile/gamesaves/test.sav", "settings"), ("Mods/modOne/content/tool.exe", "write"),
                         ("bin/config/r4game/user_config_matrix/pc/gameplay.xml", "park")):
            with self.subTest(path=path), self.assertRaises(SafetyError):
                recovery.target(self.root, path, op)

    def test_known_bad_loose_ui_and_oversized_script(self):
        bad = self.put("Mods/modOldUI/content/menu.redswf", b"CR2W\xa3\0\0\0")
        large = self.script("modHuge", b" " * (8 * 1024 * 1024 + 1), "local/big.ws")
        result = self.run_auto()
        self.assertEqual(result["counts"]["disable"], 2)
        self.assertFalse(bad.exists())
        self.assertFalse(large.exists())

    def test_broken_inventory_is_left_alone(self):
        self.inv.parent.mkdir()
        self.inv.write_bytes(b"<invalid>")
        result = self.run_auto()
        self.assertEqual(self.inv.read_bytes(), b"<invalid>")
        self.assertTrue(any("Invalid MergeInventory" in msg for msg in result["warnings"]))

    def test_round_trip_assets_and_scripts(self):
        path = self.put("dlc/dlcTest/content/local.w3strings", localization())
        original = self.put("Mods/modOne/content/legacy.csv", "ABC".encode("utf-16"))
        self.mod.write_bytes(MOD.decode().encode("utf-16"))
        tx = Path(self.run_auto()["transaction"])
        self.assertEqual(self.mod.read_bytes(), EXPECTED)
        self.assertEqual(parse(path.read_bytes()), parse(localization()))
        self.assertEqual(original.read_bytes(), b"ABC")
        self.assertEqual(self.run_auto()["status"], "no_changes")
        rollback(self.root, tx, True)
        self.assertEqual(path.read_bytes(), localization())
        self.assertEqual(self.mod.read_bytes(), MOD.decode().encode("utf-16"))

    def test_invalid_resource_disables_its_owner(self):
        bad = self.put("dlc/dlcInvalid/content/test.w3strings", b"invalid")
        self.assertEqual(self.run_auto()["counts"]["disable"], 1)
        self.assertFalse(bad.exists())
        self.assertEqual(self.mod.read_bytes(), EXPECTED)

    def test_generated_menu_and_directories_revert(self):
        path = "Mods/modFriendlyHUD/content/scripts/game/gui/main_menu/ingamemenu/igmOptions.ws"
        self.script("modFriendlyHUD", b"// Example\n", "local/example.ws")
        plan = recovery.Plan(self.root, recovery.new_run(self.root))
        plan.add(path, "create", "test", b"// Menu\n")
        plan.commit()
        self.assertTrue((self.root / path).is_file())
        rollback(self.root, plan.folder, True)
        self.assertFalse((self.root / path).parent.exists())


class FormatTests(unittest.TestCase):
    def test_cipher_roundtrip(self):
        for width in (1, 2):
            data = bytes(range(240))
            key = 0x73946816
            self.assertEqual(crypt(crypt(data, key, width), key, width), data)
        self.assertEqual(parse(convert_strings(localization("雪" * 500))), parse(localization("雪" * 500)))

    def test_bundle_and_metadata(self):
        before, meta = pack('<?xml version="1.0" encoding="UTF-16"?><x/>'.encode("utf-16"))
        after, updated, count = assets.patch_bundle(before, meta, "demo.bundle")
        self.assertEqual(count, 0)
        self.assertNotEqual(updated, meta)
        self.assertEqual(before[352:], after[352:len(before)])
        self.assertIn(b"UTF-8", assets.payload(after, assets.entries(after)[2]["test.xml"]))
        self.assertEqual(assets.patch_bundle(after, updated, "demo.bundle"), (after, updated, 0))
        with self.assertRaises(ValueError):
            assets.patch_bundle(before, meta, "other.bundle")

    def test_no_external_xml_or_unsafe_lengths(self):
        with self.assertRaises(ValueError):
            assets.convert_text(b"<!DOCTYPE test><test/>", "test.xml")
        with self.assertRaises(ValueError):
            assets._lz4(b"\x00\x00\x00", 40)

    def test_index_has_no_script_text(self):
        table = index()["auto"]
        for _, _, item in table["ports"].values():
            for line in item[5]:
                for piece in line:
                    if isinstance(piece, str):
                        self.assertRegex(piece, r"^\w+$")
        self.assertTrue(all(len(h) == 64 for h in table["ready"]))
