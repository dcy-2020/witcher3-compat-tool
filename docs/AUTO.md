# Auto Migrate · 4.04 到 PC 5.02

## 运行一次

1. 让 Steam 完成游戏更新。保留旧模组和已有的合并结果。关闭游戏、Script Merger、模组管理器，给现有存档留一份独立备份。
2. 打开 [W3Compat.exe](https://github.com/dcy-2020/witcher3-compat-tool/releases/download/v0.4.0/W3Compat.exe)，在 **Auto Migrate** 选择含 `content`、`Mods` 的游戏根目录。无需指定旧版原版脚本、旧版本号、配置或清单。
3. 保留默认勾选的 **Disable incompatible mods and components to prioritize startup**，点 **Auto Migrate** 即开始备份和安装。若只想查看处理方案，点 **Check only**。取消勾选后遇到需要停用的组件会在安装前停止。
4. 先看结果中的停用项和警告。`installed` 表示已完成文件变更，`no_changes` 表示本次无需修改。`preview` 只是检查，`blocked` 表示保留不兼容组件的选项阻止了安装。工具不会启动游戏。
5. 自行启动游戏，等待脚本编译，检查主菜单、模组菜单、按键和最近的手动存档。先在新槽位测试战斗、技能、冥想、背包和地图，保留原存档。停用依赖项或自定义 DLC 后，原存档可能无法加载。

## 自动判断和默认停用

- 目标原版脚本树必须匹配已登记的 5.02 指纹。失配会停止，避免把损坏或新版原版误判成大量不兼容的模组。建议先核对安装位置和游戏版本，备份自己的内容后再验证游戏文件。
- 读取当前 Windows 文档目录下的 `The Witcher 3/mods.settings`。找不到时按文件夹选择。跳过原来明确停用的目录。启用状态互相矛盾的模组默认隔离。仅对一份已验证的编译失败配置，在整文件、目录和预期输出全部吻合时撤销 19 条额外停用节。其他配置不批量重置。指定自定义配置文件时只读。
- 以旧模组文件指纹投票选择 4.04、5.00b、5.00c、5.01 规则，逐份检查已适配脚本。无法区分版本时用 4.04 规则尝试。原版祖先从本机现有行重建，通用三方合并需要反向校验。确切历史组合另有输入、目标及结果校验。内置合并可离线工作，装有 Git 时也能使用其合并引擎。
- 无法重建的原版覆盖、未解决的冲突、损坏的脚本和已知失效导入会触发停用。独立自定义脚本可做语法和标识符检查。没有原版对应的自定义功能仍需实测。工具不能替代游戏编译器。
- 在游戏根目录及一层工具目录寻找唯一的 `MergeInventory.xml`。核对合并来源，更新变化后的哈希，移除退出的合并项。缺失、损坏或有多份时，保留原清单并按相对路径识别 `mod0000_MergedFiles`。游戏外的清单不会变动。后续用 Script Merger 重做合并前请检查来源。
- 先撤掉受污染的单份合并输出。仍有多份覆盖而没有可用合并结果时，停用涉及的模组，再检查依赖和其他合并组，直到不再出现新冲突。因此一项故障可能连带停用多项。已有大量手工合并时，可先看 **Check only** 的清单。
- 对应关系明确的扩展、菜单和自定义 DLC 会随主模组停用。已知旧 SSS 恢复原生技能树，部分 GodMode 开关会一起停用。旧版额外槽位和多突变不会迁入存档。具体规则见[特殊模组笔记](MOD_NOTES.md)。

## 资源覆盖范围

| 类型 | 自动处理范围 |
| --- | --- |
| 脚本 | 旧 UTF-16 转 UTF-8，保留可识别的自定义改动。已知 Friendly Stash 和 Friendly HUD 组合可从本机 5.02 文件创建两份菜单适配 |
| 本地化 | 将识别的 162、163 版 `.w3strings` 转到 164，逐项回读 ID、键映射和文本 |
| 数据 | 处理松散 XML、CSV、INI 及兼容的 v3 数据包与 v6 `metadata.store`。检查文本、压缩数据和元数据指向。原始资源保留在本地 |
| 界面 | 已知 SmoothGUI 包只迁移帧率到 42 份 5.02 界面。识别旧中繁字体配置后，按现有字库重建对应语言条目。旧排序、地图、饰品栏界面默认隔离，保留可用脚本。已知 Gwent Redux 的两份旧界面换回本机原版，玩法数据保留，专属 UI 功能可能缺失 |
| 启动缓存 | 仅在安装有变更时移走生成的 `content/content0/x64.final.redscripts`，下次启动重新编译。保留 `cookedfinal.redscripts` |

无法解析的受支持资源会导致对应模组被选中停用。超过 256 MiB 的包、超过 32 MiB 的松散数据、未识别的二进制资源、第三方原生插件、游戏外菜单和未知跨模组依赖仍需检查。不会更改原版脚本、官方 DLC、存档、个人按键或画质设置。未针对所有模组测试，无法保证所有组合一次启动成功。

## 报告与恢复

每次运行都在游戏根目录 `.w3compat/<run>/` 写入私人文件，`.w3compat.lock` 供并发保护。只检查也会生成报告和候选。`auto.md` 与 `auto.json` 是最终方案。`review/` 是自动裁决前的脚本分析，可能还列出后来已适配或停用的冲突。不要将其中的候选直接覆盖到游戏。

已安装的事务含 `auto-transaction.json`、`original/` 和 `next/`。停用项移入 `original/`，保留每个文件和原始相对路径。工具会在写入前检查备份和目标，发生错误时尝试撤销。发生断电或异常终止时，先在 **Restore** 中选择原游戏根目录和对应的运行目录，点 **Check recovery**，再点 **Restore originals**。按最新运行优先的顺序恢复。重新生成的缓存会另存。遇到外部编辑会停止，便于先保留玩家的新修改。

这些目录包含本地脚本、资源、路径或设置，不能提交或上传。删除运行目录会失去相应的恢复能力。

## CLI

```powershell
python -m w3compat auto --game-root "D:\Games\The Witcher 3"
python -m w3compat auto --game-root "D:\Games\The Witcher 3" --check
python -m w3compat auto --game-root "D:\Games\The Witcher 3" --keep-incompatible
python -m w3compat rollback --game-root "D:\Games\The Witcher 3" --transaction "D:\Games\The Witcher 3\.w3compat\RUN"
python -m w3compat rollback --game-root "D:\Games\The Witcher 3" --transaction "D:\Games\The Witcher 3\.w3compat\RUN" --apply
```

将 `RUN` 替换为报告里的实际目录名。`auto` 默认为安装。退出码 0 表示操作完成，2 表示输入、环境或文件操作出错，3 表示保留不兼容项的选项阻止安装。需要指定旧原版、独立模组目录或外部清单时，使用 [Advanced](MIGRATION.md)。
