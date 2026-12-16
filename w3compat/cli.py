import argparse
import json
from pathlib import Path
import sys

from . import __version__
from .paths import SafetyError, game_root, output_directory
from .scan import markdown, scan
from .transaction import apply, json_bytes, rollback, stage


def main(argv=None):
    parser = argparse.ArgumentParser(prog="w3compat", description="Witcher 3 offline mod migration and rollback")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("gui", help="Open the English desktop app")
    auto = commands.add_parser("auto", help="Migrate installed mods to 5.02 and disable incompatible components")
    auto.add_argument("--game-root", type=Path, required=True)
    auto.add_argument("--check", action="store_true", help="Generate a private plan without installing")
    auto.add_argument("--keep-incompatible", action="store_true", help="Stop before any changes if disabling is needed")
    auto.add_argument("--mod-settings", type=Path, help="Optional settings location, read only")
    snapshot = commands.add_parser("snapshot", help="Save a local copy of the current native scripts before a game update")
    migrate = commands.add_parser("migrate", help="Preview script migration without installing any changes")
    install = commands.add_parser("install", help="Recalculate and install reviewed script candidates, with rollback")
    install.add_argument("--preview", required=True, type=Path)
    install.add_argument("--backup-dir", required=True, type=Path)
    install.add_argument("--include-merges", action="store_true", help="Include reviewed whole groups and update source hashes")
    install.add_argument("--allow-partial", action="store_true", help="Acknowledge skipped files, conflicts and unresolved dependencies")
    install.add_argument("--trust-base", action="store_true", help="Confirm that the unrecognized local baseline is the correct source")
    install.add_argument("--apply", action="store_true", help="Actually install. Default only rechecks.")
    for command in (snapshot, migrate, install):
        command.add_argument("--game-root", required=True, type=Path, help="Target game folder containing content/content0/scripts")
        if command != install:
            command.add_argument("--out", required=True, type=Path, help="New private output directory outside game assets")
        command.add_argument("--mod-settings", type=Path, help="Current mods.settings")
    for command in (migrate, install):
        source = command.add_mutually_exclusive_group()
        source.add_argument("--base-scripts", type=Path, help="Old vanilla content/content0/scripts or a snapshot directory")
        source.add_argument("--from-version", choices=("4.04", "5.00b", "5.00c", "5.01"),
                            help="Recover known ancestors from your own local mod and 5.02 script lines")
        command.add_argument("--mods-root", type=Path, help="Separate folder containing Mods or dlc. Installation changes this folder.")
        command.add_argument("--before-settings", type=Path, help="Known prior mods.settings for comparison only")
        command.add_argument("--inventory", type=Path, help="Optional Script Merger MergeInventory.xml for source validation")
        command.add_argument("--log", type=Path, help="Optional compiler report (local text)")
    for name in ("scan", "stage", "apply", "rollback"):
        command = commands.add_parser(name)
        command.add_argument("--game-root", required=True, type=Path)
        if name in ("scan", "stage"):
            command.add_argument("--mod-settings", type=Path, help="Optional mods.settings; folder names alone do not prove activation")
            command.add_argument("--out", required=True, type=Path, help="New output directory outside engine-loaded folders")
        if name == "scan":
            command.add_argument("--expected-cr2w", type=int, default=164)
            command.add_argument("--expected-strings", type=int, default=164)
        if name == "apply":
            command.add_argument("--stage", required=True, type=Path)
            command.add_argument("--backup-dir", required=True, type=Path)
        if name == "rollback":
            command.add_argument("--transaction", required=True, type=Path)
            command.add_argument("--inventory", type=Path, help="Same MergeInventory.xml for group rollbacks")
            command.add_argument("--apply", action="store_true", help="Restore bytes; default validates and previews only")
    args = parser.parse_args(argv)
    try:
        if args.command == "auto":
            from .automatic import automatic
            result = automatic(args.game_root, check=args.check, disable=not args.keep_incompatible,
                               settings_path=args.mod_settings)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 3 if result["status"] == "blocked" else 0
        if args.command == "gui":
            from .gui import main as run
            return run()
        if args.command == "install":
            from .install import install as apply_preview
            result = apply_preview(args.game_root, args.preview, args.backup_dir, args.base_scripts, args.mods_root,
                                   args.mod_settings, args.before_settings, args.inventory, args.log,
                                   args.from_version, args.include_merges, args.allow_partial, args.trust_base, args.apply)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0 if result.get("applied_files") or result.get("eligible_files") else 3
        if args.command in ("snapshot", "migrate"):
            from .migration import migrate as preview, snapshot as capture
            if args.command == "snapshot":
                result = capture(args.game_root, args.out, args.mod_settings)
            else:
                result = preview(args.game_root, args.out, args.base_scripts, args.mods_root,
                                 args.mod_settings, args.before_settings, args.inventory, args.log, args.from_version)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 3 if result.get("review_required") else 0
        root = game_root(args.game_root)
        if args.command == "scan":
            destination = output_directory(args.out, root)
            if destination.exists():
                raise SafetyError("Output already exists; choose a new directory")
            report = scan(root, args.mod_settings, args.expected_cr2w, args.expected_strings)
            destination.mkdir(parents=True, exist_ok=False)
            (destination / "scan.json").write_bytes(json_bytes(report))
            (destination / "scan.md").write_text(markdown(report), encoding="utf-8", newline="\n")
            result = dict(report= str(destination / "scan.md"), **report["summary"])
        elif args.command == "stage":
            result = stage(root, args.out, args.mod_settings)
        elif args.command == "apply":
            result = apply(root, args.stage, args.backup_dir)
        else:
            result = rollback(root, args.transaction, args.apply, args.inventory)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print("w3compat: " + str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
