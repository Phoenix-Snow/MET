# 文档索引

项目根目录的**文件**只保留 `气象数智协作系统.exe` 与 `README.md`；程序、数据、运行环境和文档分别归档在根目录下的 `backend/`、`data/`、`.venv/`、`runtime/`、`docs/` 等子文件夹中。本文档位于项目根目录的 `docs/`。

| 目录 / 文件 | 内容 |
| --- | --- |
| `design/` | 需求与方案文档：`方案-气象大数据多智能体协作系统-v0.1.md`、`方案-气象大数据多智能体系统-v0.2.md`、`方案-气象大数据多智能体系统-v0.3.md` |
| `protocol/` | 工具与智能体接口协议：`接口协议-工具与智能体-v0.2.md`、`接口协议-工具与智能体-v0.3.md` |
| `research/` | 文献调研：`预测模型调研.md`、`检索与参考文献能力.md`；`model_catalog.json` 同时被后端 `backend/app/prediction/catalog_store.py` 作为内置模型目录读取，请勿移动 |
| `screenshots/` | 悬浮助手等界面截图 |
| `assets/branding/` | 徽标设计素材：原始透明稿、白/黑/棋盘格预览图，以及 `explorations/` 下的历次 logo 生成/筛选稿（仅供留档，不参与运行） |
| `气象数智协作系统技术文档-v1.0.docx / .pdf` | 系统技术文档（Word / PDF） |

相关入口：

- 项目总说明：[项目根目录 README](../README.md)
- 运行说明见项目根目录 README 的「快速启动」章节
- 启动器构建脚本：[../scripts/build-launcher.ps1](../scripts/build-launcher.ps1)
