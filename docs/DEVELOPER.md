# DEVELOPER.md — 气象数智协作系统开发者文档

面向需要修改本仓库代码、排查行为或评估技术取舍的开发者与智能体。安装与使用步骤见 [README.md](../README.md)，执行与发布契约见 [AGENT.md](../AGENT.md)；本文件写「为什么这样设计、模块边界在哪、判定语义与阈值是什么」。完整内部说明与截图见 [技术文档](气象数智协作系统技术文档-v1.1.docx)。

## 1. 设计约束与理由

| 约束 | 理由 | 带来的代价 |
|---|---|---|
| 数值由确定性代码计算，LLM 只做意图理解、摘要、问答与受限裁决 | 避免数值幻觉；结论可复算、可追溯 | 自由问答能力受限，复杂问题需要用户用表单显式选数 |
| 单进程 FastAPI + 线程池任务（2 个 worker）+ SQLite | 部署简单、离线可运行、不需外部中间件 | 吞吐受单进程限制；SQLite 写并发有限；无跨进程协调 |
| 数据可见性（public/private）与模型边界（本地/云端）双轨 | 私有资源只能走本地模型，公开资源才可以走云端 | 判定链路复杂；关键词规则可能被改写绕过 |
| 先出方案、用户确认后才训练/推理 | 训练耗时、占 CPU 与磁盘，方案需用户确认数据、模型与区间 | 多一次交互；确认后重新解析参数，需再次校验 |
| 证据链（任务/步骤/事件/产物/审校）与产物哈希 | 报告数字可回查、产物可校验 | 存储与写放大；清理与备份需要成套处理 |
| 降级不中断：无本地模型时用抽取式/规则；弱硬件时类比预测 | 核心分析与预测不依赖模型可用性 | 降级结果质量不同，必须在结果中写明原因 |
| 本地大模型仅由用户显式加载/卸载 | 外部本地模型进程由用户掌控，系统不得擅自重启或抢占 | 无法自动独占 GPU；跨进程抢卡需用户协调 |
| 审校与生成分离 | 审校独立复算，不覆盖原始产物，失败保留记录 | 审校只校验一致性，不判断业务正确性 |
| 默认不联网、仅监听 127.0.0.1、无登录鉴权 | 本地单用户使用、最小依赖 | 不能直接对外提供服务；多用户需另加鉴权与隔离 |

## 2. 模块图

| 路径 | 负责 | 不负责 |
|---|---|---|
| `backend/app/main.py`、`api.py` | FastAPI 入口、路由、健康检查、任务线程池 | 算法与判定规则本身 |
| `backend/app/ingest.py`、`catalog.py`、`query.py`、`grid_io.py` | 多格式接入与解析、目录索引、DuckDB/xarray 查询、网格诊断 | 报告写作与审校 |
| `backend/app/governance.py`、`tags.py`、`deletion.py`、`assets.py` | 质量评分与治理、标签、数据集删除保护、资产登记与找回 | 任务调度 |
| `backend/app/workflow.py`、`analysis.py`、`reports.py`、`charts.py` | 六角色分析流水线、选数/统计、报告与图表 | 预测与模型调用 |
| `backend/app/prediction/`（`service`、`data`、`engine`、`hardware`、`catalog_store`、`remote`） | 预测方案与执行、DLinear/NLinear、类比预测、硬件评估、记录与模型存储 | 云端训练（当前未启用） |
| `backend/app/local_llm.py`、`privacy.py`、`gpu_arbiter.py` | 本地/云端模型路由、隐私守卫与掩码、进程内 GPU 租约与规划 | 外部模型进程管理（只发请求/查询状态） |
| `backend/app/kb.py` | 知识文档、分块、词面检索、问答/摘要、报告归档 | 向量检索 |
| `backend/app/backup.py`、`maintenance.py`、`paths.py`、`config.py`、`db.py` | 备份/维护、路径解析、配置、SQLite 建表 | 业务逻辑 |
| `backend/launcher.py`、`desktop.py`、`integrity.py` | 桌面启动器、窗口壳、完整性校验 | Web 页面逻辑 |
| `frontend/` | 六个页面 + 全局悬浮助手 + 图表渲染（原生 JS） | 数据与规则 |
| `scripts/` | 安装/启动/构建/样例生成脚本；`requirements.txt` | 运行时代码 |
| `installer/` | Inno Setup 安装与卸载脚本 | 应用逻辑 |

## 3. 关键生命周期

- **启动**：`scripts/start.ps1` 在项目根创建 `.venv`、按 `requirements.txt` 安装缺失依赖（需联网），再以 `uvicorn backend.app.main:app --host 127.0.0.1 --port 8765` 启动（脚本内固定端口，不读 `MET_PORT`）。桌面启动器读取环境变量 `MET_HOST`/`MET_PORT`（默认 `127.0.0.1`/`8765`），通过 `/api/health` 探测服务。`api.py` 启动时调用 `db.init_db()` 幂等建表。
- **数据接入**：扫描 `data/` 或上传 → `ingest.py` 解析、去重、清洗、质量评分 → 写入 `datasets` 与 `quality_issues`；上传原件进 `runtime/uploads/`，受管原件进 `data/`；网格元数据保存在 `meta_json`。
- **分析任务**：自然语言问题 → 规则/助手解析为选数方案 → 入队（`queued`）→ 六角色顺序执行（`running`）→ 每步写 `steps`/`events`/`artifacts`，产物算 SHA-256 → 报告与审校 → `completed` 或 `failed`（记录 `error`）。任务失败不自动重试，界面无取消运行中任务的入口。
- **预测**：`POST /api/predictions/plan` 生成方案且**不写库**；用户确认后 `POST /api/predictions` 入队，服务端重新解析问题与参数并再次校验（没有 plan_id 令牌）；训练/推理完成后写入 `predictions` 与 `prediction_steps`，模型文件写入 `runtime/predictions/models/<model_key>/`。
- **知识库**：手动新增或上传文本文档（默认私有）→ 分块入库 → 问答/摘要/历史任务相似检索 → 分析/预测报告自动归档，敏感级继承来源数据集（缺失则私有）。
- **删除数据集**：检查被排队/运行中的任务或预测引用（有则 409）→ 删除目录记录、标签、受管原件与派生文件；保留公开样例原件、历史分析与报告归档、知识库归档。
- **升级/卸载**：安装程序检测旧版后先静默卸载（卸载只删程序文件与快捷方式，保留 `data/` 与 `runtime/`）再安装；备份需把 `data/` 与 `runtime/` 一起处理。

## 4. 判定语义与阈值

### 4.1 隐私守卫（`privacy.py`）

- 资源类型：`dataset`、`kb_doc`、`knowledge`、`task`。数据集 `sensitivity != "public"` 视为私有；`kb_doc` 默认 `private`；`task` 始终私有。
- 判定顺序：资源不存在 → 拒绝（不可授权访问）；公开 → 允许；判定为资源所有者 → 允许；请求带云意图 → 拒绝；持有显式 `full` 授权 → 允许；否则走本地 LLM 掩码判定，不可用时走规则（敏感关键词命中 → 拒绝，否则掩码）。
- `mask` 授权仍会掩码；只有 `full` 授权跳过。`allow_cloud=True` 计为上云意图（`to_cloud`）。所有者分支在上云拒绝之前——所有者自己的云上云请求可通过，这是已知实现边界。
- 脱敏标识 `RID = SHA1("resource_type:resource_id").hexdigest()[:4].upper()`；脱敏展示名 `私有数据集/私有知识文档/私有任务#RID`。审计写入 `privacy_audits`。
- 本地 LLM 掩码判定失败或不可用时回退规则；规则无法识别改写绕过，且不是网络层 DLP。

### 4.2 本地/云端模型路由（`local_llm.py`）

- 本地模型为 OpenAI 兼容接口，默认 `http://127.0.0.1:18923/v1`（管理地址 `127.0.0.1:18923`）。策略：Spark 1.7B Q4_K_M、adaptive（Spark 1.7B）、4B Q5_K_M、4B IQ4_XS。
- `chat()`：私有资源 → 只走本地，失败返回 `sensitive_blocked` 类错误，**不得**改走云端；公开资源 → 云端优先，失败回退本地，再失败返回不可达。云端未配置时直接回退本地。
- 不自动加载/卸载外部本地模型；只有用户在界面显式执行「按策略加载本地基座」或释放操作时才生效。

### 4.3 预测（`prediction/`）

- 模式判定：问题含 quick/fast/analog/经验 → 类比；含 train/model/训练 → 训练；默认训练。训练窗口 < 12 个点自动改类比；回看下限逐时 24、逐日 20。
- 窗口上限：逐日 30 天、逐时 168 小时；未指定默认 3 天/24 小时。若数据截止早于当前或预测区间超限 → 以数据截止对齐并写明实际区间（训练最多 30 天、逐时 168h）。
- 硬件不足：用户未显式选「模型训练」时自动改用类比；显式选择时保留但提示可能变慢。
- 类比预测：本地 LLM 只在季节候选（±90 天）中选权重，最终值由加权和计算；失败/无 LLM 时退回基于距离与日期的规则权重。云端预测 `enabled=False`，与硬件和权限无关。
- 七项审校：覆盖度、完整序列与连续性、数值完整、物理范围、摘要复算、报告结构、纠错记录。报告 7 个章节；验证指标（MAE 等）是历史回溯结果，不代表未来精度；无置信区间或概率校准。
- 模型文件：`runtime/predictions/models/<model_key>/{weights.npz,meta.json}`；DLinear/NLinear 纯 NumPy，CPU 训练。

### 4.4 GPU 仲裁（`gpu_arbiter.py`）

- 评分 `base = priority*10 + 紧急度加分`（immediate +30、normal +15、background 0）；切换成本：LLM 已加载 0、LLM 未加载 `load_s`、预测且 LLM 已加载 `unload_s+load_s`、预测且 LLM 未加载 0；价值 `value = base - switch*0.5`。加载默认 20s（最低 3s 实测值），卸载 3s。
- `llm_lease` 可重入，等待上限 30s；`prediction_lease` 等待默认 1800s。预测租约**不会**自动卸载/重载外部 LLM，只在 LLM 已加载时提示 `predict_llm_loaded_external`。调度规划假定切换耗时 23s（3+20），与实际租约行为存在不完全一致；租约只在进程内有效，跨进程需用户协调。

### 4.5 知识库（`kb.py`）

- 文档字段：`title`、`content`、`visibility`（默认 `private`）、`tags`、`source`（`manual`/`upload`/`report`）、`dataset_id`。
- 分块约 700 字符、重叠 80；检索为字符二元组 + 英文词项的词面匹配，非向量检索。
- 上传白名单 `.txt .md .markdown .csv .tsv .json .jsonl .log .yaml .yml .xml .html .htm`，≤ 8MB，UTF-8 优先、GB18030 回退，HTML 未转义文本被剥离，不执行上传脚本。
- 问答路由：命中私有文档或带对话历史 → 只走本地，失败退抽取式；全部命中公开文档且无历史 → 云端优先 → 本地 → 抽取式。摘要策略同理。`kb_audit` 记录创建/修改/可见性/删除，不记录正文。

### 4.6 上下文压缩（`local_llm.py`）

- `hardware_adaptive`：`budget = max(512, floor(context_tokens*0.8))`，`target = max(384, floor(budget*0.9))`，`system = max(128, floor(target/4))`，`summary = max(160, floor(target/3))`，`current = max(128, target - system - summary - 128)`。

### 4.7 分析流水线与质量

- 六角色顺序流水线：指挥调度、数据管家、气象分析、图表、报告、审校；共享黑板、步骤、事件、产物哈希与审校记录；审校只做一致性复核（数值复算、产物完整、结构齐全），不判断业务正确性。界面上的 10 个智能体含预测规划、本地模型、隐私守卫、GPU 调度等登记角色，它们不是自主决策的 LLM 智能体。
- 质量评分与问题单由 `governance.py` 按数据集计算；具体维度与权重以代码为准（本文档不复制易漂移的评分表，见 `governance.py`）。

## 5. 数据格式

- 目录：`data/`（公开样例、受管数据）、`data/external/`（可选外部目录）、`runtime/uploads/`（上传原件）、`runtime/artifacts/`（图表等产物）、`runtime/reports/`（报告）、`runtime/predictions/`（预测记录与模型）、`runtime/backups/`（备份）、`backend/.env`（可选配置，不要提交）。
- 数据库表（`runtime/meta.sqlite`，`db.py` 创建）：`datasets`、`quality_issues`、`governance_runs`、`tasks`、`agents`、`steps`、`artifacts`、`reports`、`events`、`tickets`、`predictions`、`prediction_steps`、`tags`、`dataset_tags`、`kb_docs`、`kb_chunks`、`kb_audit`、`privacy_audits`、`llm_calls`、`gpu_events`、`privacy_grants`、`missing_assets`、`model_registry`。
- 环境变量（`backend/.env` 或环境）：`MET_HOST`（默认 `127.0.0.1`）、`MET_PORT`（默认 `8765`）、`MET_DATA_DIR`、`MET_RUNTIME_DIR`、`MET_AI_BASE_URL`、`MET_AI_API_KEY`、`MET_AI_MODEL`。
- 配置落盘：`runtime/ai_config.json`（云端模型配置，Key 只写不读，文件未加密）、`runtime/assistant_config.json`、本地模型配置；接口对 Key 只返回是否已配置与末位信息。
- 报告与产物：Markdown 报告、图表文件与 CSV/JSON 产物写磁盘并登记哈希；审校记录与降级原因随任务保存。
- 数据集删除与 409 规则见 §3；备份/恢复与缺失资产见 [路径引用与迁移](路径引用与迁移.md)。

## 6. 扩展点与回归

| 扩展 | 需要改哪里 | 必须回归 |
|---|---|---|
| 新数据格式 | `ingest.py` + `grid_io.py`/`query.py` + 前端字段展示 | `backend/tests` 接入/加载相关用例；大文件与编码场景 |
| 新预测模型/模式 | `prediction/engine.py`、`service.py`、`hardware.py` | 单元测试；方案→确认→执行链路；审校与报告字段 |
| 新检索方式 | `kb.py` | 私有/公开路由、引用、摘要、审计 |
| 新隐私规则或资源类型 | `privacy.py` | 守卫顺序、掩码、授权与审计；上云阻断 |
| 新分析指标 | `analysis.py`、`reports.py` | 统计复算与审校；产物与报告结构 |
| 模型/GPU 调度调整 | `local_llm.py`、`gpu_arbiter.py` | 租约等待、超时、外部 LLM 不自动卸载 |
| 文档变更 | 本文件、README、AGENT；同步 `_upload/` | 相对链接可达；技术文档版本标注 |

测试：`backend/tests`（`pytest.ini` 设 `testpaths=tests`，`-q`），命令 `.venv\Scripts\python.exe -m pytest backend\tests -q`。测试为单元/接口级，不覆盖端到端、压力、安全渗透与预测准确率；发布前至少跑完整套件。

## 7. 调试

- 依赖导入检查：`.venv\Scripts\python.exe -c "import backend.app.main"`（在项目根执行）。
- 健康检查：`GET /api/health` 返回 `ok`、`version`（当前 `0.8.1`）、`service` 等摘要。
- 日志：`runtime/server.log`（服务）、`runtime/launcher.log`/`runtime/window.log`（启动器/窗口）；服务端口默认 `127.0.0.1:8765`。
- 常见问题：端口占用（改 `--port` 或 `MET_PORT`）；依赖缺失（重跑安装，需联网）；`runtime/` 不可写（权限）；本地模型不可达（检查 `127.0.0.1:18923` 与模型加载状态）；删除返回 409（任务/预测仍在引用）。
- 数据与 SQLite 排查：先停服务再直接查看 `runtime/meta.sqlite`；不要手工改正在写入的库。数据库备份与 `runtime/artifacts`、`runtime/reports`、`runtime/predictions` 成套处理。

## 8. 已知取舍与设计债

- **「多智能体」是确定性流水线**，不是 LLM 自主协商、函数调用或自动重试的群体智能；界面 10 个角色包含登记型角色，分析实际运行 6 个。
- **预测是统计外推**，不是数值天气预报：DLinear/NLinear 是单变量线性趋势，类比预测是历史相似曲线加权；没有环流、物理约束、置信区间、概率校准或集合预报；验证指标是历史回溯。
- **分析选数依赖规则与关键词**：复杂表述需在表单显式选数；审核只校验一致性，不判断环流形势、数据代表性与业务影响。
- **网格数据按全格点空间平均**；降水过程与高低温阈值是演示级规则，未做区域气候态校准；缺测不插补。
- **知识库是词面检索**，不是向量语义检索；文档量增大时性能需评估。
- **隐私守卫是产品级本地守卫**：不替代合规审查；关键词/规则可被改写绕过；所有者分支导致所有者自己的云上云请求可通过；没有网络层 DLP、登录、角色权限、多租户、磁盘加密。
- **单进程与持久化**：SQLite 与 2 个 worker 限制吞吐；任务失败不自动重试，界面无取消运行中任务的入口；任务提交后没有并发写锁保护，多进程同时写库未定义。
- **GPU/外部模型**：租约是进程内行为，调度规划（假设 23s 切换）与实际租约（不自动卸载外部 LLM）不一致；跨进程抢卡需用户协调。
- **未启用/未实现**：云端训练与推理（`enabled=False`）；不随包下载大型深度学习权重；自动联网检索新数据并入库；任务取消；自动重试。
- **测试与文档债**：测试为单元/接口级，无端到端/压力/安全/精度测试；技术文档 v1.1 描述的是 v0.7.0 代码口径，而程序与安装程序版本号为 `0.8.1`（README 旧稿曾含 v0.8.2 变更说明），两者存在版本漂移；扩展时请以代码与实际行为为准并同步本文档。
- **单用户、本地监听**：默认只监听 `127.0.0.1`，无鉴权；如改为对外监听，部署者必须自行增加反向代理与访问控制。
