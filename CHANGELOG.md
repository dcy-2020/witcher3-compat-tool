# Changelog

## 0.4.0 · Auto Migrate to 5.02

Download **W3Compat.exe** for the standalone English app. Close the game and mod editors, choose the updated game folder and click **Auto Migrate**. Incompatible mods and components are disabled by default, with reasons and reversible backups. Use **Check only** to inspect the plan first.

- Detect old script profiles locally. No old vanilla installation or manual inventory selection required.
- Resolve known legacy merges, handle specific SSS and GodMode conflicts, and keep independent mod features where possible.
- Convert supported localization, data and menus. Carry SmoothGUI frame rates to local 5.02 movies and preserve supported font pairs. Some incompatible UI components fall back to stock.
- Save a private report and restore journal under `.w3compat`. Use Restore to undo a run. CLI users can run `auto --game-root PATH` or add `--check`.
- Tested migration, repeat runs and rollback on local historical copies. The tool does not compile or launch the game. Back up saves and test before saving progress. Disabling a required mod or DLC may block a save.

[English guide](https://github.com/dcy-2020/witcher3-compat-tool/blob/v0.4.0/README.en.md) · [中文使用说明](https://github.com/dcy-2020/witcher3-compat-tool/blob/v0.4.0/docs/AUTO.md)

## 0.3.1 · Also check cross-mod state declarations

Download `W3Compat.exe` for the standalone English desktop app. The Python CLI is `witcher3-compat-tool-0.3.1.pyz`. See the [migration guide](https://github.com/dcy-2020/witcher3-compat-tool/blob/v0.3.1/docs/MIGRATION.md) and [mod field notes](https://github.com/dcy-2020/witcher3-compat-tool/blob/v0.3.1/docs/MOD_NOTES.md).

- Catch a GodMode and Magic Spells interaction seen on the 5.00c upgrade path even when the vanilla declaration has not changed. Check the class, target, active peer and resulting bytes.
- Preserve rollback support for 0.3.0 transactions. Generate a new preview when upgrading the tool.
- 修复 5.00c 历史组合中 GodMode 与 Magic Spells 的状态机声明漏检。请使用本版重新预览，旧版备份仍可回滚。

## 0.3.0 · Migrate old script mods to PC 5.02

**Windows users** can download `W3Compat.exe` for the English desktop app. Python users can run `python witcher3-compat-tool-0.3.0.pyz gui` or use the CLI. Check `SHA256SUMS.txt` before running. The Windows binary is unsigned.

- Recover known 4.04, 5.00b, 5.00c and 5.01 ancestors from local files or supply your own vanilla scripts. No game files are bundled.
- Preview changes, check compiler clues and compare settings. Use the built-in merge engine or Git for Windows.
- Apply supported changes with source revalidation, optional whole-group Script Merger updates, verified backups and rollback.
- Reuse fingerprint-checked script fixes and review the [special mod guide](https://github.com/dcy-2020/witcher3-compat-tool/blob/v0.3.0/docs/MOD_NOTES.md).

**Back up first and start with a copy.** The 4.04 index covers 123 historical paths. Legacy SSS conflicts, other mod combinations, assets and gameplay still need separate review. No automatic save, settings or binary resource conversion.

**中文说明** Windows 用户下载 `W3Compat.exe`。先在副本上预览，确认来源、合并组和旧版设置，再考虑安装。旧 SSS 技能树未自动适配。[操作指南](https://github.com/dcy-2020/witcher3-compat-tool/blob/v0.3.0/docs/MIGRATION.md)

## 0.2 development work included here

- Add local native snapshots, offline diagnostic mode and three-way script previews with Git.
- Track likely compiler symbol providers, Script Merger groups and source hashes, and activation changes.
- Recognize Boolean `Enabled` settings. Block ambiguous settings during staging.
- Keep 0.1.0 transactions recoverable. Reject migration previews in `apply`.
- Limit local packages to listed source files and propagate CLI exit codes from the zipapp.

This earlier internal preview was never released separately.

## 0.1.0

Initial experimental release:

- Read-only loose-script/header scan with explicit coverage limits.
- Conservative function parameter/local `set` / `map` renaming.
- Candidate previews, source/candidate revalidation, verified backups and guarded rollback.
- Windows/Linux process guards and cooperative operation locks.
- Chinese/English documentation and synthetic regression tests.
- Four CI configurations gate GitHub prereleases with source ZIP, Python zipapp and SHA-256 checksums.

No complete game migration, packaged-asset conversion or automatic gameplay verification is included.
