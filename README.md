# Witcher 3 Compat Tool

**English** · [简体中文](README.zh-CN.md)

**Updated The Witcher 3 to PC 5.02 with older mods still installed?** Select your game folder and click **Auto Migrate**. The tool tries to adapt your mods and existing merges. By default, it moves incompatible components out of the game’s loading paths and tells you why.

[Download W3Compat.exe for Windows](https://github.com/dcy-2020/witcher3-compat-tool/releases/download/v0.4.0/W3Compat.exe) · [v0.4.0 release and checksums](https://github.com/dcy-2020/witcher3-compat-tool/releases/tag/v0.4.0)

The standalone Windows app is unsigned and runs offline. It includes Python, Tk and a merge engine. You can use it without Git, Script Merger or a copy of the old game.

## Quick start

1. Let Steam finish updating the game to **5.02**. Keep your mods and merged scripts in place. Close the game, Script Merger and mod managers. Back up your saves separately.
2. Open `W3Compat.exe`. On the **Auto Migrate** tab, set **Game folder** to the directory containing `content` and `Mods`, such as `D:\Games\The Witcher 3`.
3. Leave **Disable incompatible mods and components to prioritize startup** checked and click **Auto Migrate**. This backs up the affected files and **applies changes immediately**.
4. Read the list of disabled components and warnings. Launch the game yourself, let the scripts compile, then check the menus, controls and a recent manual save. Use a separate save slot until you have tested the features you rely on.

**To preview first**, click **Check only**. To stop the entire installation if a component needs to be disabled, clear the checkbox before clicking **Auto Migrate**.

> A save may fail to load if it requires a disabled mod or custom DLC. Keep your original save and recovery folder until you have verified the migration in game.

## Read the report and undo changes

Each run creates `.w3compat/<run>/` inside the game folder. Open `auto.md` for the final decisions, including the affected paths and reasons. For a machine-readable report, use `auto.json`. The `review/` folder contains intermediate findings, including conflicts the tool may already have resolved.

| Result | What happened |
| --- | --- |
| `installed` | The tool applied the changes. Launch the game to test them. |
| `no_changes` | The tool found no further changes to apply. |
| `preview` | The tool wrote a plan and left the active game files alone. |
| `blocked` | The plan required disabling a component and you opted out. The tool stopped before installation. |

To undo an automatic migration, close the game and open **Restore**. Set **Original mod root** to the game folder and **Transaction folder** to the run containing `auto-transaction.json`. Click **Check recovery**, then **Restore originals**. Restore the newest installation first. If files have changed since installation, recovery may stop to protect your edits.

Keep the run folder private. It contains backups under `original/`, including disabled mod directories. Deleting the folder removes the tool’s ability to restore that run.

## What the tool can migrate

| Area | Automatic behavior |
| --- | --- |
| Versions | Detects known **4.04, 5.00b, 5.00c and 5.01** script versions. If detection is inconclusive, it tries the 4.04 rules. An unrecognized target script tree stops installation. |
| Scripts and merges | Reconstructs supported original scripts from local files, checks three-way merges and repairs local identifiers that became reserved words. It checks a single `MergeInventory.xml` found in the game root or one directory below it. Without a usable inventory, it groups installed scripts by path. |
| Mod dependencies | Removes stale merged overrides and checks known dependencies. One unresolved conflict can disable several mods. Specific rules cover combinations involving GodMode, Magic Spells, Friendly Meditation, Friendly Stash and Friendly HUD. |
| Menus and gameplay | Known legacy Slots Slots SLOTS (SSS) conflicts fall back to the native skill tree. Extra slots and related GodMode mutation controls may be unavailable. Some older map, inventory, sorting and Gwent interfaces revert to stock menus. |
| Localization and assets | Converts supported `.w3strings` files from formats 162 and 163 to 164, checks the text and IDs, and updates supported XML, CSV, INI, bundles and metadata. Known SmoothGUI frame rates and Chinese font configurations can be carried forward. |
| Settings | Reads `The Witcher 3/mods.settings` from Windows Documents when available. Explicitly disabled mods stay off. Only an exact match for a known compiler failure allows removal of 19 erroneous disable records. A settings file supplied on the command line is read-only. |

The tool leaves saves, official DLC, original game scripts and game executables untouched. It reports bundles over 256 MiB and loose data over 32 MiB without converting them. Native plug-ins, custom interfaces and unknown dependencies still need separate testing.

## What was tested

The v0.4.0 tests used isolated copies of **one mod collection** at several stages of its upgrade. Each run used the built-in merge engine and a local 5.02 game script tree.

| Starting version | Active scripts before | Active scripts after | Whole mod folders disabled |
| --- | ---: | ---: | ---: |
| 4.04 | 512 | 497 | 2 |
| 5.00b | 512 | 497 | 2 |
| 5.00c | 497 | 497 | 0 |
| 5.01 | 497 | 497 | 0 |
| Previously repaired 5.02 | 497 | 497 | 0 |

The two disabled folders contained SSS and its settings menu. The folder counts exclude individual scripts and interface components that were also disabled. All five cases passed checks for 44 merged outputs and 147 source hashes. A second run made no further changes. Rollback restored the original paths and SHA-256 hashes in all four upgrade cases.

**These tests covered files and recovery.** The game was not launched on the test copies. Script compilation, save loading and gameplay still need to be checked on your installation.

## Advanced script workflow

Use **Advanced** if you have old game scripts, a separate mod copy or an external Script Merger inventory.

1. Choose the 5.02 game folder and a private work folder outside the game assets. If you set **Mod source root**, installation changes that copy. Leave it empty to work on the installed mods.
2. Select the old version, or choose **Use old scripts below** and supply the old `content/content0/scripts` folder or a snapshot. The built-in 4.04 index covers 123 historical paths. Your own baseline can cover more. **Diagnose only** inspects files without preparing a migration.
3. Supply current `mods.settings` for installation. You can also provide earlier settings, a compiler log and `MergeInventory.xml`. Review any proposed settings changes before re-enabling mods.
4. Click **Preview migration**. In **Review & install**, inspect the report, diff and skipped groups. Use **Recheck only** before **Install reviewed files**. Keep the same merge engine throughout. Include complete groups only after reviewing the inventory.
5. Save the transaction folder. For **Restore**, select the same mod root and, if the transaction updated an inventory, the original XML path.

## Command line

Use Python 3.10 or later. Run these commands from the repository, or replace `python -m w3compat` with `python witcher3-compat-tool-0.4.0.pyz`. Only the desktop interface requires Tk.

```powershell
$game = 'D:\Games\The Witcher 3'
python -m w3compat auto --game-root $game --check
python -m w3compat auto --game-root $game
```

`auto` installs by default. Use `--keep-incompatible` to stop if disabling is required. Exit code 0 means the requested operation completed, 2 indicates an input or environment error, and 3 means the automatic installation was blocked.

For automatic rollback, replace `RUN` with the directory name from your report. The first command checks recovery. The second restores the originals.

```powershell
$run = Join-Path $game '.w3compat\RUN'
python -m w3compat rollback --game-root $game --transaction $run
python -m w3compat rollback --game-root $game --transaction $run --apply
```

### Review a separate mod copy

```powershell
$game = 'D:\Games\The Witcher 3'
$mods = 'E:\ModCopy'
$cfg = Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'The Witcher 3\mods.settings'
$argsForReview = @('--game-root', $game, '--mods-root', $mods, '--mod-settings', $cfg, '--from-version', '4.04')
python -m w3compat migrate @argsForReview --out E:\Private\preview
python -m w3compat install @argsForReview --preview E:\Private\preview --backup-dir E:\Private\backups
```

Keep the same input arguments for both commands. To use your own baseline, replace `--from-version` with `--base-scripts PATH`. For Script Merger, add `--inventory PATH` to both commands and use `--include-merges` during installation after reviewing the groups. A `migrate` exit code of 3 means the preview needs review.

`install` performs a dry run by default. Add `--apply` to write. `--allow-partial` installs eligible files while leaving unresolved groups untouched. Use `--trust-base` only after verifying the old baseline. For rollback, use `--game-root $mods` with the returned transaction directory and include `--inventory PATH` if the inventory changed.

Before a future upgrade, `snapshot --game-root GAME --mod-settings FILE --out NEW_FOLDER` captures the original scripts and optional settings. You can also start the GUI or run the tests from source.

```powershell
python -m w3compat gui
python -m unittest discover -s tests -v
```

## Documentation and contributions

Detailed guides in Chinese cover [automatic migration](docs/AUTO.md), [advanced migration](docs/MIGRATION.md), [mod-specific fixes](docs/MOD_NOTES.md), [identifier rules](docs/RULES.md) and [validation](docs/VALIDATION.md).

See [Contributing](CONTRIBUTING.md) for how to share a minimal synthetic example. Keep game files, third-party mod sources, personal settings, saves and migration folders out of public reports.

The [MIT license](LICENSE) covers the original tooling. The game and third-party mods belong to their respective owners. This project is unaffiliated with CD PROJEKT RED.
