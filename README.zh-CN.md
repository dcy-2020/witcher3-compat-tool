# Witcher 3 Compat Tool

[English](README.md) · **简体中文**

**把带着旧模组的《巫师 3》更新到 PC 5.02 后，选一次游戏目录，点 Auto Migrate。** 工具会尝试适配脚本、合并结果、菜单和本地化。无法解决的冲突默认停用并列明原因，优先让游戏能启动。

[下载 Windows 桌面版](https://github.com/dcy-2020/witcher3-compat-tool/releases/download/v0.4.0/W3Compat.exe) · [校验值与其他发布文件](https://github.com/dcy-2020/witcher3-compat-tool/releases/tag/v0.4.0)

## 第一次使用

1. 让 Steam 完成更新，保留旧模组和已合并脚本。关闭游戏与模组管理器，另存一份存档备份。
2. 打开 `W3Compat.exe`，在 **Auto Migrate** 选含 `content` 和 `Mods` 的游戏根目录。保留默认停用选项，点击 **Auto Migrate**。不需要安装 Python、Git 或提供旧版游戏。
3. 查看报告中停用的模组、功能和原因。程序不启动游戏。请自行检查编译、菜单和最近的手动存档，先使用独立存档槽。

只想先看看会改什么，点 **Check only**。取消勾选默认停用项后，如有需要停用的组件，工具会在安装前停止。默认操作会直接修改安装目录，原件和报告保留在该目录下的 `.w3compat` 中。

**恢复时**进入 **Restore**，选择游戏目录和对应运行目录，先点 **Check recovery** 再点 **Restore originals**。停用可能影响依赖相关模组的存档。不要在确认兼容前覆盖唯一存档或清理回滚目录。

## 能处理什么

- 自动识别有指纹的 4.04、5.00b、5.00c、5.01 脚本，以本机 5.02 文件为目标。无明确版本时优先尝试 4.04。目标原版脚本树未知时停止。
- 通用三方合并、局部保留字修复、UTF-8 转换、依赖和合并来源检查。为已知 SSS、GodMode、Magic Spells、Friendly Meditation、Friendly Stash 等组合提供单独规则。
- 兼容格式的 `.w3strings`、打包 XML/CSV、菜单和部分界面资源。已知 SmoothGUI 帧率及中文字体可适配。特定旧版界面会回退到 5.02 原版。
- 原本已停用的模组保持停用。只对完整指纹吻合的已知编译故障配置纠正异常停用记录。不会改动存档、原版脚本或游戏程序。
- 有旧版原版、外部清单或独立模组副本时，可使用 **Advanced** 和 **Review & install** 逐组预览及安装脚本。

同一套历史合集的四个旧版本副本完成了文件迁移、重复运行与回滚测试。验证范围是静态文件和程序行为。未知模组、原生插件、复杂界面、跨模组依赖和存档兼容仍需实测，无法保证所有组合一次启动成功。

[自动迁移与恢复](docs/AUTO.md) · [高级操作指南](docs/MIGRATION.md) · [特殊模组修复笔记](docs/MOD_NOTES.md) · [验证记录](docs/VALIDATION.md)

## 源码与命令行

Python 3.10+，桌面源码入口使用 Tk。`.pyz` 可直接用 Python 运行。

```powershell
python -m w3compat gui
python -m w3compat auto --game-root "D:\Games\The Witcher 3" --check
python -m w3compat auto --game-root "D:\Games\The Witcher 3"
python -m unittest discover -s tests -v
```

`auto` 默认执行安装。`migrate` 和 `install` 用于高级脚本流程。原有 `scan`、`stage`、`apply`、`rollback` 继续可用。

公开包只含工具、指纹规则、说明和合成测试。不要上传游戏文件、私人路径、配置、存档或运行目录。工具采用 MIT 许可，游戏与第三方模组归各自权利人所有。本项目与 CD PROJEKT RED 无隶属关系。欢迎按[贡献说明](CONTRIBUTING.md)提交最小合成复现。
