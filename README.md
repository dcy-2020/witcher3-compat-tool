# Witcher 3 Compat Tool

**把《巫师 3》4.04、5.00b、5.00c、5.01 的旧脚本模组迁移到 PC 5.02。** 支持没有旧游戏备份的本地恢复模式、三方合并、冲突报告、可选安装和回滚。英文桌面界面，附中英文报告。工具离线运行。

[下载 Windows 桌面版](https://github.com/dcy-2020/witcher3-compat-tool/releases/download/v0.3.1/W3Compat.exe) · [全部发布文件](https://github.com/dcy-2020/witcher3-compat-tool/releases/tag/v0.3.1) · [English guide](README.en.md) · [完整使用说明](docs/MIGRATION.md) · [特殊模组修复笔记](docs/MOD_NOTES.md)

## 第一次使用

1. 先备份模组、合并清单和个人资料。建议把整套 `Mods` 和自定义 `dlc` 放在一个独立目录里试迁移。关闭游戏、Script Merger 和其他编辑器。
2. 打开 `W3Compat.exe`。在 **Setup** 中选择 5.02 游戏根目录、当前 `mods.settings` 和游戏目录外的私人工作目录。有独立副本时，`Mod source root` 选包含 `Mods` 的那层，否则工具针对游戏里的模组。
3. 把 **Old game version** 选为模组原来使用的版本。没有旧版原版脚本可以直接选 **4.04** 等版本。有原版备份时优先选 **Use old scripts below** 并指定 `content/content0/scripts` 或本工具的快照目录。
4. 已经用 Script Merger 合并过的玩家应提供相应的 `MergeInventory.xml`。如有更新前配置和编译错误，可一起选择。点 **Preview migration**，看报告和 **View diff**。
5. 先解决启用状态和冲突，再用 **Recheck only** 检查。点击 **Install reviewed files** 并确认才写入。若填写了独立来源目录，写入位置就是该副本。恢复时在 **Restore** 中先检查，再执行恢复。

**不要把整个 candidate 文件夹复制进游戏。** 已生成的候选可能与冲突文件在同一合并组。工具拒绝安装这些组。未解决的跨文件依赖、旧 UI 或资源仍可能让游戏无法启动。不要在验证前覆盖重要存档。

## 支持范围

| 能力 | 0.3.1 的边界 |
| --- | --- |
| 通用迁移 | 读取本机旧原版、模组及新原版，按脚本路径做三方合并和反向文本校验。可处理未收录的模组 |
| 没有旧原版 | 用本机脚本中的行和公开的哈希索引还原已知祖先。4.04 索引覆盖 123 个历史路径，其他路径需提供基线 |
| 特殊规则 | 对内容匹配的已知版本复用历史修复。输入不同的文件走通用流程或待复核，名称匹配只用于提示 |
| 合并与恢复 | 检查来源、清单哈希和合并结果。整组写入需单独选择。备份原始字节并记录事务，拒绝覆盖后续的外部修改 |
| 资源和设置 | `scan` 识别松散资源文件头。可比较模组启用状态。不会自动改存档、个人配置、原版脚本、字体、打包资源或游戏程序 |

安装要求目标原版脚本树匹配登记的 5.02 指纹。其他安装可以用原版目录进行预览。工具不下载游戏文件。Windows 单文件版自带 Python 和基础合并引擎，安装 Git for Windows 后可使用更成熟的三方合并。两种引擎的保守程度有区别。

## 实际验证过什么

在隔离副本上用 Git 引擎测试了一套历史合集。在 4.04 样本中，512 份脚本得到 299 份候选，285 份通过文件级安装检查，6 份旧 SSS 相关冲突使同组 14 份候选一起跳过。5.01 样本的 109 份候选逐字节匹配历史修复结果。两套样本的安装、合并来源校验和回滚均已测试。

数字按文件计，不能据此推断其他模组的成功率。未验证所有脚本依赖、打包内容或实际玩法。旧 SSS 技能扩展需要单独处理。详细结果见[验证记录](docs/VALIDATION.md)。

## 源码与命令行

使用 Python 3.10+。运行桌面版源码需要 Tk。`.pyz` 可以直接用 Python 运行。无需为运行程序安装其他 Python 包。

```powershell
python -m w3compat gui
python -m w3compat migrate --help
python -m w3compat install --help
python -m unittest discover -s tests -v
```

旧版 `scan`、`stage`、`apply` 和 `rollback` 保留。`stage` 和 `apply` 只处理局部保留字改名，跨版本迁移请用 `migrate` 和 `install`。详细示例见[操作指南](docs/MIGRATION.md)。

工具代码、文档及合成测试使用 MIT 许可。游戏与第三方模组归原权利人所有。请勿上传含游戏脚本、个人路径、配置或存档的工作目录。欢迎提交最小合成复现，见[贡献指南](CONTRIBUTING.md)。本项目与 CD PROJEKT RED 无隶属关系。
