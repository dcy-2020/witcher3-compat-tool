# 旧版模组迁移到 5.02 · Advanced

只提供更新后的游戏目录时，使用[一键自动迁移](AUTO.md)。以下步骤针对 Advanced 中手动选择基线、复核候选和安装脚本的流程。

## 先准备一份能恢复的副本

目标是 **PC 5.02 的松散 WitcherScript 文件**。先在游戏外复制自己的 `Mods`、自定义 `dlc` 和相应的 `MergeInventory.xml`。另外备份个人文档中的游戏资料。程序自身的事务仅保护本次实际修改的文件。关闭游戏、Script Merger 和其他编辑器，避免测试期间文件变化。不要把旧版 `content`、官方 DLC、启动程序或编译缓存整体覆盖到新版。

Windows 用户可以直接使用发布包中的 `W3Compat.exe`。桌面版采用英文标签。源代码运行需要 Python 3.10+，桌面入口还需要 Tk。下面按 PowerShell 演示，两种入口共用同一套处理逻辑。

### 选定输入

```powershell
$game = 'D:\Games\The Witcher 3'
$mods = 'E:\W3-test'
$private = 'E:\W3-private'
$cfg = Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'The Witcher 3\mods.settings'
$inputs = @('--game-root',$game,'--mods-root',$mods,'--mod-settings',$cfg)
```

| 桌面字段 | 命令行 | 内容 |
| --- | --- | --- |
| Target game folder | `--game-root` | 更新后的安装目录，要有 `content/content0/scripts` |
| Mod source root | `--mods-root` | **写入位置**，包含 Mods 或 dlc 的根目录。留空才直接处理目标游戏的模组 |
| Current mods.settings | `--mod-settings` | 当前模组配置，安装时必须提供。预览缺失时只按文件夹推断 |
| Private work folder | `--out`、`--backup-dir` | 预览用新目录。备份用独立父目录。桌面版自动区分 |
| Old mods.settings | `--before-settings` | 更新前保留的配置，用于比较停用记录 |
| MergeInventory.xml | `--inventory` | 与模组来源匹配的清单。使用副本时务必选副本的清单 |
| Compiler log | `--log` | UTF-8 或带 BOM 的 UTF-16 编译器文本，用来排查缺失函数和参数变化 |

可选参数需要在预览和安装时保持一致。只有存在相应文件时才添加。

```powershell
$inputs += @('--inventory',"$mods\tools\MergeInventory.xml")
$inputs += @('--before-settings',"$private\old\mods.settings")
$inputs += @('--log',"$private\errors.txt")
```

### 从以下三种情况中选一种

**没有旧版备份。** 在 Old game version 选旧模组原来适用的版本。索引支持 4.04、5.00b、5.00c、5.01。只使用玩家自己的新版原版和同路径来源脚本重建旧版。找到缺失行后还要通过整文件规范化 SHA-256。没有足够内容时保留 `no_base`。用户无须寻找他人的脚本。

```powershell
$inputs += @('--from-version','4.04')
```

**有旧版原版或快照。** 选择 Use old scripts below，使用下面这一条替代版本选项。工具按路径做三方合并，支持索引以外的脚本。4.04 尚无经验证的完整版本指纹，自己的完整 4.04 树也可能显示 unknown。确认来源后才可勾选信任旧基线。缺少的路径不会自动补成已验证。混合版本合集需先按来源分别试迁移，再统一重新核对合并组。

```powershell
$inputs += @('--base-scripts','F:\OldGame\content\content0\scripts')
```

**只排错。** 保持 Diagnose only，不添加上述两项。报错在 `[content0]` 时，先看提供该声明的原版路径及覆盖者。同名函数可能属于其他类。不要直接删除报错行。此模式没有安装候选。

## 预览和复核

```powershell
python -m w3compat migrate @inputs --out "$private\preview"
```

先看 `migration.md` 和 `migration.zh.md`。`migration.json` 含输入指纹和每个脚本的决策。`preview.diff` 供逐行检查。`candidate` 可能包含不能安装的同组候选。`conflicts` 里的 `.ws.txt` 文件按 MOD、OLD、TARGET 列出冲突。内置引擎若检测到相邻修改，可能将整份文件标为一个冲突。安装 Git for Windows 后重新生成预览可以获得更精细的分块。

| 处理结果 | 接下来做什么 |
| --- | --- |
| `three_way` | 核对目标的新增逻辑和模组功能是否都保留。通用规则会检查反向合并、逐行增量、部分函数签名和括号 |
| `verified_local_splice` / `custom_adapter` | 输入脚本命中专用指纹，结果由本地输入和适配逻辑生成，并与预期规范化哈希比较 |
| `native_import_provider` / `superseded_override` | 检查原版是否已提供类型或旧行为已由新版接管，这类规则会大幅减少旧逻辑 |
| `meditation_502` / `reviewed_keep` | 对已识别的冥想脚本接入新接口或保留已有实现 |
| `state_bridge` | 特定 5.00c 组合中的 GodMode 类和启用的 Magic Spells 扩展均匹配时，补回状态机声明 |
| `function_local_set_map` | 仅修改可可靠识别的局部变量和参数 |
| `conflict` / `manual` / `no_base` / `removed` | 查原版、接口、来源编码或作者的新版本，修正来源副本后重跑。不要改预览来绕过校验 |
| `unchanged_native` / `matches_target` | 同路径没有需要自动处理的原版文本变化，仍可能存在跨文件依赖 |
| `custom_unchecked` / `unknown_origin` | 未完成自定义脚本的语义检查，查看[修复笔记](MOD_NOTES.md)并在游戏中验证 |

**若已自动停用模组**，用更新前设置和当前设置比对。只有删除新增的仅含 `Enabled=false` 的节能恢复全部旧键值时，才会在输出中提供 `proposed.mods.settings`。用户自行确认每项意图，备份配置，再决定是否调整。不要把建议文件直接覆盖到其他玩家或不同合集。程序始终不写个人设置。调整后重新预览。

**若使用 Script Merger**，先检查每个成员的 XXH32、清单中的来源集合、启用状态、现有合并文件和对应候选。只在原有合并结果一起生成候选并且组内检查通过时，允许整组安装。它会沿用旧合并产物中的手工改动，不负责从零合并新来源。缺失、歧义、冲突、过期清单都会拦截该组。确认模组间行为后才能选 Include complete merge groups。工具仅替换已验证来源的哈希值，保留其他 XML 内容。未使用合并器时，不要选择整组选项。

## 检查、安装、撤销

```powershell
$plan = $inputs + @('--preview',"$private\preview",'--backup-dir',"$private\transactions")
# 如需处理已经复核的完整合并组，才执行下一行
$plan += '--include-merges'
python -m w3compat install @plan
# 复核通过后才写入
python -m w3compat install @plan --apply
```

初次安装默认拒绝部分结果。显式 `--allow-partial` 只允许写入通过检查的路径。未解决的脚本依然可能导致编译失败，优先在副本上使用该选项。`--trust-base` 只确认用户提供的未知旧基线。新原版必须精确匹配 5.02，不能覆盖这个限制。预览和安装必须使用相同工具版本、引擎和输入。安装重新生成报告，校验候选和所有来源，核对游戏进程，锁定来源目录，验证完整备份后再逐文件替换。

```powershell
$txn = "$private\transactions\替换为实际事务名"
$undo = @('--game-root',$mods,'--transaction',$txn)
# 如果事务改过清单，才执行下一行，路径必须与安装使用的一致
$undo += @('--inventory',"$mods\tools\MergeInventory.xml")
python -m w3compat rollback @undo
python -m w3compat rollback @undo --apply
```

恢复选择原来的模组根目录。没有指定独立模组来源时用游戏目录。事务按原始字节恢复，外部改动会阻止回写。单文件替换是原子的，多文件操作可能被断电或崩溃打断。保留事务目录，用同一事务执行检查和恢复。不要使用陌生人的清单或备份。

退出码 0 表示命令正常结束，2 表示输入或处理错误，3 表示预览需复核或安装检查没有可选文件。安装完成后需真实编译、读档、检查设置、菜单和功能。不要覆盖重要存档。

## 辅助命令

```powershell
python -m w3compat snapshot --game-root $game --mod-settings $cfg --out "$private\before-update"
python -m w3compat scan --game-root $mods --mod-settings $cfg --out "$private\scan"
python -m w3compat stage --game-root $mods --mod-settings $cfg --out "$private\names"
python -m w3compat apply --game-root $mods --stage "$private\names" --backup-dir "$private\transactions"
```

`snapshot` 在下次更新前保存原版脚本和可选的配置，直接传快照目录时会重验清单。`scan` 检查松散文件头，默认 164 仅是历史参考。`stage/apply` 是独立的旧版局部改名命令，最后一条会立即写入。跨版本迁移用 `migrate/install`，不必先运行旧规则。所有输出可能包含游戏或第三方源码，只留在本机。
