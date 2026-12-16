# Witcher 3 Compat Tool

Offline mod migration for old Witcher 3 mods targeting PC 5.02. [中文](README.md) · [Download W3Compat.exe](https://github.com/dcy-2020/witcher3-compat-tool/releases/download/v0.4.0/W3Compat.exe) · [Release files and checksums](https://github.com/dcy-2020/witcher3-compat-tool/releases/tag/v0.4.0)

## Auto Migrate

Update the PC game to 5.02 through Steam, keeping your old mods and existing merges. Close the game and mod managers. Back up your saves separately. Run **W3Compat.exe**, select the game folder containing `content` and `Mods` and click **Auto Migrate**. The default **Disable incompatible mods and components** option prioritizes startup. No old vanilla folder, manual version choice or external merge tool is required.

**Auto Migrate applies changes immediately.** Choose **Check only** for a plan. Uncheck the default option to block installation if disabling is required. Read the disabled list and warnings before loading a separate save. Some saves depend on a disabled mod or custom DLC. The tool never launches the game.

- Automatic detection uses known 4.04, 5.00b, 5.00c and 5.01 fingerprints and defaults to the 4.04 profile for unidentified files. An exact 5.02 native script tree is required. The tool tries local ancestor recovery, verified three-way merges and specific adapters.
- A single MergeInventory.xml in the game root or a direct tool subdirectory is checked and refreshed. With no usable inventory, installed overrides are grouped by path. Unresolved overlaps can disable multiple dependent mods. Existing disabled mods stay off. The only profile repair is for an exact known compiler-failure file and a verified replacement. Custom settings supplied on the CLI are read only.
- Supported data includes 162/163 localization, UTF-8 conversions, selected bundle data and metadata, specific SmoothGUI and font configurations. Old SSS features are disabled. Some legacy menus fall back to stock. The generated script cache is retired on change.
- Each run creates `.w3compat/<run>` under the game. Read `auto.md` or `auto.json` for final decisions. The `review` folder is an intermediate analysis. Originals, including entire disabled directories, stay under `original`. Keep the run private.
- To undo, choose **Restore**, the original game and the run directory. Use **Check recovery**, then **Restore originals**. Start with the latest installation. Changes made after migration can block recovery. For automatic runs no inventory picker is needed.

```powershell
python -m w3compat auto --game-root "D:\Games\The Witcher 3" --check
python -m w3compat auto --game-root "D:\Games\The Witcher 3"
```

`auto` installs by default. Use `--keep-incompatible` to stop before installation if disabling is required (exit 3). Input or environment failures return 2. A completed file operation returns 0. The program does not verify compilation, game startup or saves.

## Advanced script workflow

The unsigned Windows executable includes Python, Tk and a conservative merge engine. Git for Windows is optional and recommended for complex merges. Keep the same engine for preview and installation. The app works offline.

1. Back up your mods, inventory and player profile. Close the game and all mod editors. Work on a copy first.
2. In **Advanced**, select the target game folder containing `content/content0/scripts`. If your old mods are elsewhere, select their parent folder containing `Mods` or `dlc`. **Installation always modifies that source folder**, defaulting to the target game if left blank. Use a private output folder outside game assets.
3. Choose the actual old version (4.04, 5.00b, 5.00c or 5.01) for local ancestor recovery, or select **Use old scripts below** and supply your old vanilla scripts or snapshot. A local baseline gives broader coverage. **Diagnose only** does not generate a migration.
4. Supply current `mods.settings` for installation. If available, include old settings, a compiler log and the matching Script Merger `MergeInventory.xml`. A settings comparison may produce a proposal in the preview folder. Never blindly re-enable old mods.
5. Select **Preview migration**. Inspect the report, the diff and skipped groups. Never copy the candidate folder over the game. Use **Recheck only** before **Install reviewed files**. Leave partial installation off unless you accept the unresolved dependencies. Group updates require explicit selection and a reviewed inventory.
6. Keep the returned transaction directory. **Restore** needs the same mod root and, for inventory updates, the original XML path. Check recovery before restoring. External edits block recovery to avoid data loss.

## CLI

Python 3.10+ with the standard library. Tk is only required for the GUI. Run from the checkout or replace `python -m w3compat` with `python witcher3-compat-tool-0.4.0.pyz`.

```powershell
$game = 'D:\Games\The Witcher 3'
$mods = 'E:\ModCopy'
$cfg = Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'The Witcher 3\mods.settings'
$argsForReview = @('--game-root',$game,'--mods-root',$mods,'--mod-settings',$cfg,'--from-version','4.04')
python -m w3compat migrate @argsForReview --out E:\Private\preview
python -m w3compat install @argsForReview --preview E:\Private\preview --backup-dir E:\Private\backups
```

Keep the same input arguments. `--base-scripts` replaces `--from-version`. Add `--inventory` to both commands for Script Merger. Add `--include-merges` to install only after reviewing complete groups. `install` defaults to a dry run. Add `--apply` to write. `--allow-partial` permits eligible files alongside unresolved paths, never skipped groups. `--trust-base` confirms an unidentified old baseline you have verified. No override exists for an unknown target.

```powershell
python -m w3compat rollback --game-root $mods --transaction E:\Private\backups\TRANSACTION
python -m w3compat rollback --game-root $mods --transaction E:\Private\backups\TRANSACTION --apply
```

For a group transaction, add `--inventory PATH` to both rollback commands. Preview exit 3 means review required. Input errors exit 2. A successful command does not certify gameplay. Run `snapshot --game-root GAME --mod-settings FILE --out NEW_FOLDER` before a future upgrade. It captures vanilla scripts and optional settings only.

## Limits

The 4.04 recovery index covers 123 historical paths. Missing input lines stay unresolved. We only write to an identified 5.02 target setup, with matching local input hashes. Per-file rules use fingerprints and original integration logic. We do not distribute vanilla scripts, third-party mods or saves. Legacy talent-tree functionality, arbitrary binary mods, native plug-ins and cross-mod dependencies need separate testing. Bundles above 256 MiB and loose data above 32 MiB are reported without conversion. Saves are never edited. After a migration, verify compilation, menus, a disposable copy of a recent save, controls and actual mod behavior before saving progress.

[Field notes](docs/MOD_NOTES.md) document prior fixes and outstanding manual work. See [validation](docs/VALIDATION.md), [legacy identifier rules](docs/RULES.md) and [contributing](CONTRIBUTING.md). MIT applies to the original tooling. Unaffiliated with CD PROJEKT RED.
