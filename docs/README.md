# 文档索引

项目根目录的文档入口为 `README.md`（使用说明）与 `AGENT.md`（执行与发布契约）；构建产物 `气象数智协作系统.exe` 为客户端启动器（不随 Git 源码仓库提供）。程序、数据、运行环境与文档分别归档在根目录下的 `backend/`、`data/`、`.venv/`、`runtime/`、`docs/` 等子文件夹中。本文档位于 `docs/`。

| 目录 / 文件 | 内容 |
| --- | --- |
| `DEVELOPER.md` | 开发者文档：设计约束、模块边界、关键生命周期、判定语义与阈值、数据格式、扩展与调试 |
| `气象数智协作系统技术文档-v1.1.docx` | 系统技术文档（Word，含界面截图、算法公式与源码索引） |
| `路径引用与迁移.md` | 备份/恢复、路径引用与迁移、缺失资产修复 |
| `design/` | 需求与方案文档：`方案-气象大数据多智能体协作系统-v0.1.md`、`方案-气象大数据多智能体系统-v0.2.md`、`方案-气象大数据多智能体系统-v0.3.md`；全量设计清单 `气象数智协作系统-全量设计清单-v1.md` / `.xlsx` |
| `protocol/` | 工具与智能体接口协议：`接口协议-工具与智能体-v0.2.md`、`接口协议-工具与智能体-v0.3.md` |
| `research/` | 文献调研：`预测模型调研.md`、`检索与参考文献能力.md`；`model_catalog.json` 同时被后端 `backend/app/prediction/catalog_store.py` 作为内置模型目录读取，请勿移动 |
| `screenshots/` | 悬浮助手等界面截图 |
| `assets/branding/` | 徽标设计素材：原始透明稿、白/黑/棋盘格预览图，以及 `explorations/` 下的历次 logo 生成/筛选稿（仅供留档，不参与运行） |

相关入口：

- 使用说明：[项目根目录 README](../README.md)
- 执行与发布契约：[项目根目录 AGENT.md](../AGENT.md)
- 启动器构建脚本：[../scripts/build-launcher.ps1](../scripts/build-launcher.ps1)
