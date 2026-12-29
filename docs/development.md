# 开发指南

先按 [README](../README.md) 启动工作台。日常查[当前进度](progress.md)和[后续计划](roadmap.md)。开发约束见 [AGENTS.md](../AGENTS.md)。

## 产品基线和代码入口

产品规格固定到 `vibe-engineering-docs` 的 `personal-v1`，提交 `8660ff18ce56a11f8e9ebd0d5feab4fa1e3a838f`。在文档仓的 `docs/personal-v1/` 下先读 `README.md`、第 01、10 章和 `附表/产品验收矩阵.csv`。开发 CE 的默认路径无需文档仓或原型包。

| 要改什么 | 入口 | 产品章节 |
| --- | --- | --- |
| 桌面入口与工具检查 | [Tauri 窗口](../src-tauri/src/main.rs)、[本机服务](../scripts/tauri_service.py)、[工具检查](../scripts/desktop_launch.py)、[首启引导](../frontend/src/v1/setup.js) | 02、07、09、11 |
| 项目、系统与内置样例 | [shell.js](../frontend/src/v1/shell.js)、[catalog.js](../frontend/src/v1/catalog.js)、[parts.js](../frontend/src/v1/parts.js) | 01、02、11 |
| 图树表、工作页、方案与历史 | [flow.js](../frontend/src/v1/flow.js)、[directory.js](../frontend/src/v1/directory.js)、[work.js](../frontend/src/v1/work.js)、[trials.js](../frontend/src/v1/trials.js) | 02、03、08、11 |
| 模型、分析和作业 | [native.js](../frontend/src/v1/native.js)、[cae.js](../frontend/src/v1/cae.js)、[step.js](../frontend/src/v1/step.js)、[tickets.js](../frontend/src/v1/tickets.js)、[后端求解](../backend/vibe_engineering/solver) | 03–05、12 |
| 需求、资料、插件和助手 | [library.js](../frontend/src/v1/library.js)、[助手](../frontend/src/v1/assistant-panel.js)、[插件中心](../frontend/src/v1/plugin-center.js)、[本机宿主](../backend/vibe_engineering/agent/host.py) | 06、07 |
| 本机服务、保存与恢复 | [session.js](../frontend/src/v1/session.js)、[会话服务](../backend/vibe_engineering/application/session.py)、[API](../backend/vibe_engineering/api)、[工程存储](../backend/vibe_engineering/workspace) | 08、09 |

产品入口为 [index.html](../frontend/index.html) 和 [v1/index.js](../frontend/src/v1/index.js)。[旧验证页](../frontend/tests/verification)独立构建，其回归结果单列。不要把原型 HTML 嵌入产品。

- 工作区由服务的 `--workspace` 指定。当前一个工作区保存一套项目和系统清单，系统标识关联各自状态。入口为 `project.vibe`，索引在 `data/project.sqlite`，对象和 CAD 文件按摘要存储。首次增量写入扩展保存点表，升级前备份整个目录。旧版状态与预览只读，执行旧版写命令才会创建 `flow.sqlite3`。
- `GET /api/personal/capabilities` 返回版本 1 的能力和缺失依赖。首次保存用 PUT，后续 PATCH 只传变更。单请求 1 MiB，合并保存点 16 MiB，磁盘保存完整快照。
- 已配置 CalculiX 时，「本机作业 → 实算调度」管理同一服务的四类队列。默认并发 1 项（可设 1–8 项）、8 线程、16,384 MiB 内存，磁盘额外保留 0 MiB。每项申请 1 线程、2,048 MiB 内存，按类型预留 64–512 MiB 磁盘。力学和接触还检查系统临时盘。申请量仅用于派发，实际占用由外部程序决定。
- 排队项可上移、置顶或确认撤销。暂停和降限不打断已领取的作业。重启恢复默认设置，旧票据不重派。对 `/api/personal/scheduler` 执行 PATCH 或向其 `/priority` 子路径 POST 时，须带工作区头和 GET 返回的最新 `token`。演示队列单独运行。
- 在 `/api/personal/` 下，R05、自带 INP、力学与接触分别用 `job-summaries`、`model-job-summaries`、`{kind}/job-summaries` 查询执行状态。撤销排队时向原票据详情路径追加 `/cancel`，POST 提交 `ticket_id`、`request_id` 和 `input_sha256`。显示结果前复核详情和原始输出。
- 「本机作业 → 打开 INP」检查后可勾选报告项。静力位移和反力共用一次求解，模态可选频率。先向 `models/{model_id}/report-plan` 预览，用户确认后带计划摘要和请求号提交到 `report-jobs`。在作业行点「报告项」单独撤销，最后一项仅在未领取时可撤销。报告项只读，未采信。
- 求解正常退出且原件完整，但结果解析失败时，在「监控 → 重新提取」确认。只重读原运行，不重算或自动采信。已处理的失败号重送只查回执。原件缺失、身份不符或提取中断待核实时禁止重试。
- 点击顶部「＋」查看所有工作页和最近关闭的页面。右击标签或聚焦后按 Shift+F10，可批量关闭。取消批量关闭时保留尚未放弃的静力草稿。每个系统保留最近 20 个关闭目标，刷新后清空。
- 设计正式版 V、试验方案 T、设计记录、冻结输入与运行分开追踪。查看方案不改变装配采用。图树表共用对象标识。缺少原始场或身份不匹配时拒显。
- 示例队列只用于演练。真实作业由已配置的本机服务派发，须先预检、冻结并确认。重送复用请求号，主动重算换新号。按票据、运行和输入输出摘要查证。重开、恢复和只读回看不得触发计算。

### 工况与验证算例 · 第 04–06、10、12 章

- **STEP 静力结果**　在「打开结果云图 → 双视口」，选择同一工况、网格、冻结输入和求解器的另一次完成记录。两侧各自核对票据、FRD 摘要和节点值。相机可取消同步。两侧独立适配变形和图例，分别操作剖面、探针并导出原形节点 CSV。
- **外部网格**　自建分析在「核对结果 → 核验归档」复查网格、输入、票据和输出。正式版首份合格结果按工况采信，重试列为候选，更换须填写理由，重开须再核验。静力绑定时显式勾选应力输出，重新预检与冻结后，需求和文档可分别引用最大位移（mm）和全模型节点 Mises 峰值（MPa）。`{{分析结果:load#fixed#mises}}` 按 FRD 的节点平均分量计算，保留节点号、单元和摘要。模态可引用原始第 N 阶频率（Hz）。例如 `{{分析结果:modes#fixed#2}}` 取第二阶。省略阶次默认首阶，缺阶提示待核验。
- **STEP**　网格页复制工况或新增对算方案只带入当前网格和已应用条件，须分别复核。「工况运行记录」只列本工况、方案、网格与条件匹配的票据。旧票据在本机作业回看。重算须回原网格页。
- **验证算例**　八类分析可选第 10 或 12 章参数，冻结 SI 输入并计算解析参考。独立回读保留 JSON 的 `schema`、`kind`、`params`、`input_sha256`，用同结构的 `observed` 替换 `reference`。[算例接口](../backend/vibe_engineering/api/analysis_bench.py)用 `X-VE-Workspace` 和 `/api/personal/analysis-bench/{kind}`，支持取参、冻结和核对。
- **工况模拟**　自建系统打开谐响应、瞬态动力学、非线性力学、屈曲、疲劳、稳态传热、瞬态传热或热应力分析。选「工况模拟 → 预检查 → 冻结输入 → 确认模拟」。按原票据回读两次模拟，导出双记录 JSON、逐点 CSV 和 SVG 曲线。仅在采样、单位和物理量一致时求差，未配对振型只并列展示。改参须重新预检。模拟使用独立 SI 小模型，不派发工程作业，不参与采信。
- **算例实算**　七类力学与热学算例由服务端配置的 `--ccx` 运行，疲劳使用内置计算。自建系统须启用对应工具并在分析工况中选择「CalculiX」或「疲劳计算」。进入「算例实算 → 预检查 → 冻结输入」，核对 SI 参数及输入摘要后确认运行。服务只执行本机白名单重建的模型，不接受用户命令、可执行路径或任意文件。当前算例独立于 CAD 几何和工况模拟，不参与工程采信、报告或工况组派发。
- **温度场与载荷谱**　热应力先在同一零件、同一设计版本完成稳态传热实算，再从列表选取通过核验的源运行。源场按区域、截面、轴向、时刻和原始文件复核。疲劳可选双级载荷或导入 UTF-8 CSV，首行为 `time_s,stress_pa`，之后 2 至 1024 行，时间从非负值严格递增，应力为带符号的 Pa 值。必须提供带修订号的 S-N 曲线。按三点雨流法保留半循环，以 Miner 法累计损伤，不校正均值、不外推寿命。
- **实算回看**　在「刷新票据」查看进度，尚未领取时可撤销。完成后用「提取并核对」从原件读取。按原请求号重送复用票据，主动重算使用新号。重启后中断的作业显示待核实，不自动重发。可导出 JSON、逐点 CSV 和曲线 SVG。仅同来源、同工况且采样对应的两次结果可求差。屈曲振型尚未独立配对，只并列显示。
- **工况组**　预检后「保存工况参数」或「另存为新工况」。在关系图右键分析，选「按工况打组」，至少选两项。逐项核对参数、冻结和确认，未收到回执时重送原请求。组外工况保持原样。
- **装配与质量**　同一父装配可复用零件，按位置核对固定配合、平移和转角，再明确采用正式版。按各位置所选版本核对体积、密度和设计质量。附加质量按工况单列，登记值不写入求解输入。

[模拟接口](../backend/vibe_engineering/api/analysis_trials.py)向 `/api/personal/analysis-trials/{op}` 发送 POST，请求头含 `X-VE-Workspace` 和 `X-VE-Project-Id`。JSON 上限 128 KiB，必填保存点 `revision` 和工况 `scope`。组内调用另附 `group_id`，服务复查组成员和已存参数。操作为 `preflight`、`freeze`、`submit`、`history`、`extract`。票据独立存放在工作区的 `analysis-trials/archive.sqlite`。[接口示例](../tests/unit/test_trial_routes.py)

[实算接口](../backend/vibe_engineering/application/validation_runs.py)向 `/api/personal/validation-runs/{op}` 发送 POST，沿用上述请求头、保存点和大小限制。支持相同的五项操作，另有热应力的 `sources` 和撤销排队的 `cancel`，不接收 `group_id`。冻结记录和票据保存在 `validation-runs/runs.sqlite`，原件按 `validation-runs/job-*/run/` 分开。提取时复核票据、冻结输入、工具摘要、上游运行和逐文件摘要。查看旧票据无需再次运行求解器。[接口回归](../tests/unit/test_validation_runs.py)

### 资料与锁定报告 · 第 06 章

附件可保留旧版、重定位外链或收为副本。锁定前核对引用的修订与摘要。取值需选原文、确认单位和冲突。PDF 只读文字层，扫描件须人工核对。锁定正文可导出 Markdown、HTML 和纯文本排版的 PDF。

本机 POST `/api/personal/docs/text` 接收 `blob_sha256`，按页返回受管原件的文字。上限 16 MiB、200 页、50 万字符。`/api/personal/docs/pdf` 接收 `title` 和 `body`，最多 300 和 20 万字符。两者均使用 `X-VE-Workspace`。转换由 PyMuPDF 在独立短进程内完成。

### 批量实算与监控 · 第 05、09 章

在自建系统的 STEP 网格页选择「多分析准备」。预览静力与模态的配方，确认后同源同配方只准备一次。取消前先查看剩余使用者。失败只重试对应任务，重开按原计划回查。网格完成后仍须分别指派材料、选面、预检、冻结并确认运行。

1. 在自建系统为静力、模态工况分别绑定外部 INP 网格并冻结。回到可编辑 Flow，点「本机作业 → 批量实算」。选 1–8 个目标，复核网格、材料、支承、载荷和输入摘要后再确认。相同设计、原件和单位共用一次网格检查，各工况独立登记票据。单项与批次共用活动作业检查。同一设计与工况的相同输入重新冻结，仍须先核对排队、运行或状态不明的原票据。
2. 在同一浏览器标签页刷新后，先回查待核实批次。只有本机确认未登记、工程修订未变时，才可手动重送原请求。临时索引最多保存 20 条，存储不可用时仅在当前页面保留。重算使用新号。撤销本批排队前先查看影响，已启动作业逐项处理。
3. 「作业查询」按目录、系统、分析、工况和状态筛选。查询快照保留 5 分钟，失效后刷新。来源不能确认的作业单列。双击当前系统的外部网格作业，按提交时的原件与票据只读回看。
4. 停用 CalculiX 后不能登记新作业，原票据仍可回查和撤销。切换工程、系统或停用插件后需重新核对提交。
5. 浏览器无系统托盘。关闭标签页后保持本机服务运行。服务重启发现未结束或无法读取的票据时会暂停派发。手动恢复只处理本次服务新收到的作业，旧进程仍需核对。

在「本机作业 → 作业查询 → 作业时间线」按提交、启动、请求停止或终态筛选。每行分别显示发生过的事件和查询时的状态。排队撤销没有启动记录，请求停止也可能以正常完成结束。点「原票据」核对原运行。缺少提交时间或证据矛盾时拒绝生成时间线，其他未记录的阶段留空。

[批次接口](../backend/vibe_engineering/api/models.py)在 `/api/personal/model-batches/` 下，`plan` 预览，`submit` 登记，`history` 和 `read` 回查，`cancel` 撤销排队。POST 须带 `X-VE-Workspace` 和 `X-VE-Project-Id`。分页用 GET `/api/personal/job-browser`。仅 `mode=timeline` 接受 `stage=submitted|started|stop_requested|terminal`，按事件分页。`mode=events` 保留原终态查询。查询不写入工程。

服务声明 `job-stop` 且原作业详情返回 `can_stop: true` 时，在「监控 → 请求停止」核对工况、耗时和影响。确认后向详情路径追加 `/stop`，用 POST 提交 `X-VE-Workspace` 头和原 `ticket_id`、`request_id`、`run_id`、`input_sha256`。同一运行重送只查回执。

`stop_requested_at` 记录请求时间。等待退出时仍占用调度资源，确认停止后显示「已停止」。若求解正常结束，按原流程核验结果。共享报告、重启后失去进程句柄或 Windows 无控制台时，不提供整次运行停止。macOS 有序停止送达 10 秒后，若原进程仍受控，可继续等待或再次确认强制终止。原有运行时限保护独立生效。

日志按原运行、输入和输出核验。以下 GET 路径追加到对应作业详情路径。每页 50 行，支持级别筛选、本页查找和错误首末定位。行号从 1 开始，字节偏移从 0 开始。支持导出的归档可在「全部级别」输入关键词，按回车跨页查找。只匹配脱敏后的显示文本，按行循环定位，不下载文件。

| 监控入口 | 能力与路径 | 行为 |
| --- | --- | --- |
| 实时求解日志 | `job-live-logs` · `/log/live/{run_id}/latest` | 详情有 `can_read_live_log` 时可跟随末尾。暂停滚动仍采集，收起后停止轮询。仅显示已换行内容，索引每 500 行分段，原文件保持连续。 |
| 求解日志 | `job-logs` · `/log/pages/latest` | 退出后独立核验归档摘要。两种分页路径均可将 `latest` 换成页码。日志级别不决定求解终态。 |
| 导出脱敏日志 | `job-log-export` · `/log/export/{run_id}/{log_sha256}` | 导出本次归档全部页的显示文本，保留遮蔽及截断提示。超过 24 MiB 时拒绝导出。分享前仍需人工复核。 |

「本机作业 → 通知」可按票据打开原运行和首错，默认隐藏名称。系统通知需用户开启并授权，只在页面打开且位于后台时推送。静音保留查询记录。

实时错误按同次求解、同文首次采集时间起 60 秒合并，可切换本次累计。时间取自监控采集，断线后补读不推算发生时间。每个列表最多 32 组。原文件被替换、已读字节变化或运行身份不符时拒绝续读。

向原作业详情路径追加 `/extract`，用 POST 提交 `X-VE-Workspace` 头和原票据中的 `ticket_id`、`request_id`、`run_id`、`input_sha256`、`extraction_id`。下表路径均相对 `/api/personal/`。

| 作业 | 详情路径 | 额外字段 |
| --- | --- | --- |
| R05 八孔模态 | `jobs/{job_id}` | 无 |
| 自带 INP | `model-jobs/{job_id}` | `model_id`、`normalized_sha256` |
| 双体接触与八类力学 | `{kind}/jobs/{job_id}` | `model_id`、`mesh_id`、`candidate_sha256` |

若重提取已领取但没有完成记录，在「监控 → 核实中断」确认。向同一接口提交原失败号，另带 `interrupted_extraction_id`，值取自 `pending_extraction.extraction_id`。服务核对本机文件锁、领取凭据、冻结输入和归档输出。仍在提取或证据不全时保留原状。确认中断只补记一次未完成尝试，需另行确认「重新提取」才会按新失败号读取。

隔离回归可执行 `uv run --locked pytest -q tests/unit/test_{model,r05,contact,mechanics}_extraction.py`。

实时日志跨页断线后用「续读新增」按行号接续。归档可导出当前脱敏片段。片段按 500 行划分，核对字节范围、原文摘要与前段摘要，拒绝截断和同名替换。服务诊断日志独立轮换，不改写求解器原件。

## 增量保存与变更查询

「本地存储与恢复 → 工程变更 → 工程事件」按工程序号续读。查询 `GET /api/personal/project-events` 携带工作区、工程、`after` 和 `anchor`。点「登记执行记录」先校验当前修订，再用同一请求号登记票据、网格准备与结果提取。重连只读，缺失的阶段不补写。

大附件按摘要请求 `blobs/{sha256}/chunks`，按清单和 `X-VE-Blob-Snapshot` 读取编号块，每块最多 1 MiB。恢复预检按引用去重并逐块核对。打开完整原件时再组装与校验，过期或换件需重读清单。

`GET /api/personal/session` 同时读取快照、工程 UUID 与事件游标。后续请求用 `X-VE-Project-Id` 绑定工程。工作台在重新联网或窗口获得焦点时检查 `session.saved`，提示其他窗口的变更，保留本地草稿。旧工程从首次新保存开始记录事件。

「本地存储与恢复 → 工程变更」用独立游标查阅 `GET /api/personal/events`。每个 `session.saved` 的 `domain_changes` 按系统、对象和引用摘要记录设计升版、按位置采用、结果采信及报告锁定。旧事件不补记。采信事件仅记录当时的选择。

同一系统的单次 PATCH 只能选一种写法。已合并其他窗口的内容时，整系统写入前重新核对原件，冲突保留本地编辑。

| 变更 | 写入方式 |
| --- | --- |
| 单独编辑已有节点 | `object-patch` 用 `objects[系统 ID][节点 ID] = {base, node}` 提交节点基版和完整节点。不同节点可并发保存。 |
| 增删、移动、换输入或关联 | `object-transactions` 用 `transactions[系统 ID]` 一起提交 `base`、`upserts`、`remove`、可选 `order` 及系统字段 `fields`、`unset`。服务核对端口、版本、工况和下游失效。事件中的 `relation_changes`、`movements` 供回查。 |
| 新建系统、重置或旧服务 | `states` 按系统保存，校验系统基版。 |

「对象概览 → 对象变更」按系统与节点查询。事件的 `object_changes` 列出对象标识、变更类型和序号。对象序号、V/T 设计版本和保存点分别计数。只读接口 `GET /api/personal/objects` 可指定保存点 `revision`，`GET /api/personal/objects/history` 按对象序号翻页。

```sh
uv run --locked vibe-ce --workspace ./workspace/preview session.events '{"after":0,"limit":20}'
uv run --locked vibe-ce --workspace ./workspace/preview session.objects '{"system_id":"替换为系统 ID"}'
uv run --locked vibe-ce --workspace ./workspace/preview session.history '{"system_id":"替换为系统 ID","object_id":"替换为节点 ID"}'
uv run --locked vibe-ce --workspace ./workspace/preview session.receipt '{"request_id":"替换为事件中的请求号"}'
```

CLI 查询只读。翻页用返回的 `cursor` 作为下次的 `after`，可带上 `project_id`。回执丢失时，工作台用原方法、请求号和载荷核验回执，确认未登记才重送。遇到工程切换或版本冲突，先导出副本再重开。

## 工程助手与插件

第 07、09 章，AC-018、063–069。按项目保存启用版本、默认项、最近活动和工程记忆。会话跟随系统。插件快照与配置保存在工作区外，默认目录为 `~/.vibe-engineering/assistants/<工作区摘要>`。更换服务目录不会导入旧授权。

1. 启动时可用 `--agent-home` 指定独立目录。点「插件与集成 → 添加插件」，上传含 `manifest.json` 的目录或 ZIP，也可填写该目录下 `imports/` 内的相对路径。本地 Git 来源需完整的 40 位提交号。插件最多 64 个文件，每个 512 KiB，共 2 MiB。
2. 核对摘要与权限差异后安装，分别测试和连接。服务重启后重新测试。断开撤销待执行授权，已经提交的求解作业独立运行。
3. [离线示例](../examples/agent)中，`skill` 只显示方法，`support-coverage` 读取 `complete.json` 或 `missing-h04.json`。检查不会更改支承。MCP 仅支持 stdio 2025-06-18、单页只读查询、单个 `query` 参数，返回值和单位须匹配声明。
4. 自定义 CLI 与 MCP 程序须在服务启动前写入独立目录的 `commands.json`。示例见下，替换为本机绝对路径。只配置可信程序，禁止在参数中放密钥。宿主使用临时目录与精简环境，无法隔离第三方程序的系统和网络权限。

```json
{
  "example.cli": ["/path/to/python", "-I", "/path/to/examples/agent/cli/main.py"],
  "example.mcp": ["/path/to/python", "-I", "/path/to/examples/agent/mcp/main.py"]
}
```

在「自由模态分析 → 工程助手 → CLI」选择已连接的示例，输入“改为 8 阶”。外发确认只允许这次咨询。谐响应仅支持在已选单频的工况建议修改激励频率。两种设置都须另行授权，5 分钟内可逐步应用或暂停、撤回连续操作。调整后原运行保留，须独立预检并确认计算。第三方 CLI 需实现[示例协议](../examples/agent/cli/main.py)，每个进程以一行 JSON 处理一次 `probe` 或 `ask`。模型只能提出建议。

有已登记的映射歧义时，在 CLI 点「解释映射歧义」，确认外发范围。换网格或来源变化后需重新咨询。映射由用户复核，助手只给建议。

助手写入超时先查 `GET /api/personal/agent/receipt`。请求绑定工作区、工程、目录项目、系统与原请求号。已应用时读回原对象、工况、来源消息和版本。只有明确未登记且原授权有效时才能手动重送。未知状态只允许查询。当前标签页刷新后仅保留核对字段，不能恢复写权限。

构建后运行 `node tests/live/v1-assistant.cjs`。脚本自动创建临时服务、插件目录和合成输入，使用已安装的 Playwright Chromium 或 Chrome，无需修改个人配置。后端专项运行 `.venv/bin/python -B -m pytest -q tests/unit/test_agent*.py`。

### Codex 支架项目 · 第 03–07、09 章

按[快速开始](quickstart.md)打开空白自建系统，连接本机已登录的 Codex。服务端从启动环境识别 CLI，`codex-status` 只检测版本、登录和项目连接，`codex-connect` 在用户确认后复核指纹、测试并设为本项目默认。使用 SolidCraft 即可完成第 1–2 步，求解另需 Windows 端的 Gmsh 与 CalculiX。

<details>
<summary>兼容手动指定 Codex 程序的旧服务</summary>

将下列项合并到独立助手目录的 `commands.json`，替换为本机的程序和登录目录。保留原有设置，避免复制凭据或把该目录打包。

```json
{
  "ce.codex.bracket": [
    "D:/work/code/.venv/Scripts/python.exe", "-I", "-B", "-X", "utf8",
    "D:/work/code/scripts/codex_bracket.py", "C:/path/to/codex.exe", "D:/path/to/.codex"
  ]
}
```

手动配置时安装 [Codex 清单](../examples/agent/codex/manifest.json)，测试连接并为项目启用，点「设为默认」。

</details>

1. 打开工程助手，确认 CLI 已连接。重启服务后须重新测试。[适配器](../backend/vibe_engineering/agent/codex_bracket.py)按次确认联网，只将本次问题和固定指令交给 CLI，不自动读取工程上下文。请先检查问题中的资料是否可外发。
2. 试问“建立四孔双筋安装支架。底板长 200、宽 120、厚 10 mm，四角通孔直径 12 mm，孔中心距相邻边 18 mm。顶面两条对称 X 向加强筋，长 150、宽 8、高 20 mm，中心距 50 mm。”点「核对尺寸并建模 → 创建原生草稿」。[本地建模](../frontend/src/v1/bracket.js)检查单一封闭实体、七个特征、四个孔和解析体积。核对完再保存设计、使用此 STEP。
3. 用 12 mm 二阶四面体剖分，加入 Flow。试算取 E = 70,000 MPa、ν = 0.33，固定四孔壁，两个筋顶面合计 Z 向 −1,000 N。按几何重新核对选面和总力，冻结输入，单独确认派发。
4. 打开原场，查看位移、节点平均等效应力及反力。可导出 CSV、计算报告，关联本次运行到 Flow，或准备解读后确认咨询。关联按原 STEP、网格、拓扑、输入和结果标识核对。已有计算保持未采信。
5. 试问“将两条筋宽由 8 mm 改为 10 mm，其余不变”。核对原值后带入试改值，试改并另存新版。重新划分、选面和复算，保留原版。当前只支持上述几何模板和双筋同步改宽。不同网格的峰值应分开核对，不能据此确认网格收敛。

重新查看原生模型时，点工作页右侧「＋ → 打开本地 STEP → 打开原生模型」。默认加载当前草稿。点击 R01、R02 可只读检查已保存版本。工程 ZIP 可恢复模型、网格、说明与导入的 PDF。实机作业、对话及授权留在原环境。异机核对计算需另存原始输入与输出。

从实现仓根目录运行下列检查，分别覆盖适配器、联网声明、几何约束、改宽前提和结果关联。单元测试不发起真实咨询，实机流程按上文单独复验。

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/unit/test_codex_bracket.py
node --test frontend/tests/bracket.mjs
```

## Tauri 2 桌面构建

第 02、05、07、09–11 章，AC-007、018、040、042、061–069、070、074。使用 Node.js 24+、npm、uv、Rust stable。Mac 需要 Xcode 命令行工具。Windows x64 需要 MSVC C++ 构建工具、Windows SDK、WebView2 和 Visual C++ v14 x64 运行库。在源码根目录运行。

```sh
uv run --locked python -I -B scripts/build_tauri.py --install
cargo test --release --locked --features custom-protocol --manifest-path src-tauri/Cargo.toml
node --test src-tauri/tests/exit.mjs
uv run --locked pytest -q tests/unit/test_tauri_service.py tests/unit/test_tauri_runtime.py tests/unit/test_tauri_updates.py
```

[构建脚本](../scripts/build_tauri.py)独立构建前端、核对 CPython 3.12.16 和锁定的生产依赖，生成 `src-tauri/target/release/bundle/` 下的 `macos/*.app`、`dmg/*.dmg` 或 `nsis/*-setup.exe`。首次构建需要联网。后续可省略 `--install`。只准备资源用 `--prepare`，Mac 只产出应用用 `--app-only`。Mac 交叉打 Windows x64 包另需 Rust 的 `x86_64-pc-windows-msvc` 目标、cargo-xwin、LLVM、LLD 和 NSIS，将这些工具加入 PATH 后追加 `--target windows-x86_64`，输出在对应目标子目录。交叉构建跳过实机自检。

本机构建自动运行 `--self-test`。验收使用临时工程、独立助手目录和随机端口，验证首启、表单保护、收起唤回、PDF 导出与保存退出。设置 `VE_TAURI_TEST_KIT` 为已核验的 V1 解压目录可加测真实支架和 STEP 回读。正常启动默认绑定 `127.0.0.1:18766`。传 `--port` 可指定其他端口，`--workspace`、`--agent-home`、`--tools` 可分别指定目录，切换前完全退出。安装包不含用户工作区、Codex 登录信息、CAD 编辑器或求解器。

**签名与更新**　开发包默认关闭在线更新。Mac 本地签名只用于本机验证。正式发布前配置系统分发签名、公证和受保护的 Tauri 签名环境，按 [Tauri 更新指南](https://v2.tauri.app/plugin/updater/) 保存私钥。仅在发布机设置 `TAURI_SIGNING_PRIVATE_KEY`、`TAURI_SIGNING_PRIVATE_KEY_PASSWORD`，构建时加 `--update-key /path/to/release.key.pub`。对同版本的 `.app.tar.gz` 和 `-setup.exe` 使用 [tauri_updates.py](../scripts/tauri_updates.py) 生成清单，文件名与发布附件保持一致，旁边必须有同名 `.sig`。

```sh
uv run --locked python -I -B scripts/tauri_updates.py --version 0.1.0 --base-url https://github.com/converged-today/Vibe-Engineering-CE/releases/download/v0.1.0 --asset darwin-aarch64 Vibe-CE.app.tar.gz --asset windows-x86_64 Vibe-CE-setup.exe --output latest.json
```

构建命令不会发布文件。完成授权和安装复验后将更新附件与 `latest.json` 放到对应 GitHub Release。内置公钥的版本启动时或从托盘查询更新，下载和重启安装分别确认，校验签名与版本后复用退出保护。私钥、测试签名和真实工程不得入库。

## 制作 Windows x64 离线整包

对应第 09、10 章 AC-070、074。先按上节构建并自检 Windows Tauri，再在构建机准备一次 `offline/sources/`。打包程序只读本地介质，按 [PINS](../scripts/build_windows_offline.py) 与 [SYSTEM](../scripts/offline_windows.py) 中的 SHA-256 核验。前端、后台和第三方库沿用 Tauri 的装配清单。构建机上的工程、助手、登录目录、工具链和全局 Python 环境不参与复制。

| 介质 | 构建机来源 |
| --- | --- |
| `Vibe-Engineering-Personal-V1.zip` | 有权限的构建机从 [personal-v1 发布附件](https://github.com/converged-today/vibe-engineering-docs/releases/tag/personal-v1) 只取编辑器及随附声明，公开包使用 [客户使用说明](../scripts/offline_help.html) |
| `calculix_2.24_4win.zip`、`ccx_2.24.src.tar.bz2` | [CalculiX 2.24](https://www.dhondt.de/)，只使用 i4 静态程序，保留说明和对应源码 |
| `python.3.12.10.nupkg`、`gmsh-4.15.2-py2.py3-none-win_amd64.whl` | [NuGet Python](https://www.nuget.org/packages/python/3.12.10)、[Gmsh wheel](https://pypi.org/project/gmsh/4.15.2/#files)，用于独立网格进程 |
| `openai-codex-0.180.0-win32-x64.tgz`、`codex-LICENSE.txt` | 在介质目录运行 `npm pack @openai/codex@0.180.0-win32-x64 --ignore-scripts`，保留 [Codex 许可证](https://github.com/openai/codex/blob/main/LICENSE) |
| `MicrosoftEdgeWebView2RuntimeInstallerX64.exe`、`vc_redist.x64.exe` | [WebView2 Evergreen 独立安装器 x64](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution#offline-deployment)、[VC++ v14 x64](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist)。使用完整离线安装器。微软链接内容会更新，需先核验数字签名、发布者及版本，复验后再更新锁定摘要。 |

```powershell
uv run --locked python -I -B scripts/build_windows_offline.py
& '.\offline\windows-x64\一键启动.cmd' --check
& '.\offline\windows-x64\一键启动.cmd' --prepare-only
& '.\offline\windows-x64\一键启动.cmd' --self-test
uv run --locked pytest -q tests/unit/test_offline_windows.py tests/unit/test_tauri_runtime.py
```

默认输出为 `offline/windows-x64/`、同名 ZIP 和 `.zip.sha256`。再次制作时可用 `--output offline/windows-x64-v2` 指定新目录。大文件只保存在构建机，Git 不跟踪 `offline/`。测试交付时只用 ZIP 和独立提供的摘要。受理工程路径时可沿用桌面参数。优先检查显式工具路径、`--tools`、当前用户工具目录、工程相邻的工具目录，再使用按版本隔离的离线缓存。不会重写全局 PATH，也不会替换已有 Abaqus 配置。

离线包沿用 Windows Tauri 应用，入口跳过 NSIS 联网引导。客户预览版通过 [GitHub Releases](https://github.com/converged-today/Vibe-Engineering-CE/releases/tag/v0.1.0-preview.1) 发布，仅上传核验后的 `windows-x64.zip` 及同名 `.sha256` 文件。请使用新输出目录，切勿误传早期的本地验收包或构建介质。发布前检查嵌套的 `packages/SolidCraft.zip` 只含 `SolidCraft/` 与 `offline-help.html`，在独立用户目录复验首启和真实建模。旧版帮助链接在客户版中打开使用说明。内部开发手册、个人账号、Abaqus 安装介质、授权和业务工程均不进入客户版。

预览版尚未做发行签名。正式发行前仍需完成组件分发条件、对应源码与声明复核，以及干净 Windows 实机断网验收。

## macOS 日常开发

[Tauri 窗口入口](../VibeEngineering-Tauri.command)依次查找用户应用目录、系统应用目录和本仓的 macOS 构建，按应用标识和运行文件排除旧 Swift 版。没有可用应用且构建工具已就绪时，首次启动会执行 `scripts/build_tauri.py --app-only`。已有应用时直接唤回，修改源码后需重新构建并打开对应产物。快捷方式仅保存在本机，遇到同名文件不会覆盖。

```sh
./VibeEngineering-Tauri.command --check  # 只显示匹配的应用路径，不构建、不启动
./VibeEngineering-Tauri.command
uv run --locked pytest -q tests/unit/test_mac_launcher.py tests/unit/test_release_audit.py
```

源码兼容入口默认读取仓库的 `kit/` 和同级 `../ve-tools/`。可传入 `--tools` 指定另一个工具目录，或逐项传入 `--personal-kit`、`--gmsh-env`、`--ccx`。首次解压只取编辑器和手册，重启会复核文件内容。手动升级发布附件时需同步核对启动器的归档和文件集摘要。测试自建项目时使用仓外临时目录。

```sh
./Vibe\ Engineering.command --check
uv run --locked pytest -q tests/unit/test_mac_launcher.py tests/unit/test_desktop_tools.py tests/unit/test_codex_connection.py
(cd frontend && V1_CHROME=1 npm test -- desktop-setup.spec.mjs assistant-codex.spec.mjs --workers=1)
work=$(mktemp -d /private/tmp/ve-desktop.XXXXXXXX)
./Vibe\ Engineering.command --workspace "$work/project" --agent-home "$work/agent" --port 8877
```

`--check` 仅检查环境，不打开工作区或派发任务。首启、关闭后唤回、退出保存和重复启动可按上面的隔离启动命令复验。关闭测试应用时从菜单栏 VE 退出。真实咨询和 CAD 回读按[支架流程](quickstart.md#6-用支架验证完整流程)单独核对。

**Swift 兼容入口**　按 [README](../README.md#本地启动) 的源码说明启动。Swift 宿主使用系统 WebKit。再次运行原命令按工作区、工具、服务和构建身份重连。先从菜单栏退出，再换版本或改启动参数。若窗口异常关闭后已换版，在原启动命令后加 `--quit-idle`，仅可退出同工作区、同端口、无窗口且无写入或作业的服务。失败提醒默认关闭，启用时由系统授权。服务诊断日志每 1 MiB 轮换，保留 3 份归档。

同一用户的桌面服务共用调度预算，按活动任务和新请求中较低的上限领取。浏览器单独启动的服务只协调本工作区。调度页区分申请量、受管主进程常驻内存、线程数与采样峰值。持续超过内存上限时仅暂停新派发。工作进程失联后不凭 PID 回收，服务异常退出的占位在本次系统启动期间保守保留。

「本机作业 → 断点演练」使用独立振子。确认中断，重开后选第 100 或 250 步，复核原尝试、输入、运行环境与校验值，再确认派生新尝试。真实 CalculiX 尚无受支持的检查点。状态未知时禁止重算。

在仓库根目录执行。前端热更新可在本机服务运行时另开终端执行 `npm --prefix frontend run dev`。以下测试使用隔离工作区。先停止同一环境中正在运行的服务，避免更新依赖时影响它。

```sh
(
set -e
# 只在测试子进程中清除本机工具、样件和证据目录的配置
for name in $(printenv | sed -n 's/^\(VE_[A-Z0-9_]*\)=.*/\1/p'); do unset "$name"; done
uv sync --locked
npm --prefix frontend ci
npm --prefix frontend run build
node --test frontend/tests/bundle/production-assets.mjs
node --test $(find frontend/tests -maxdepth 1 -name '*.mjs' ! -name '*.spec.mjs' \
  ! -name support-check.mjs ! -name condition-page.mjs ! -name decision-page.mjs ! -name flow-review.mjs)
work=$(mktemp -d /private/tmp/ve-tests.XXXXXXXX)
uv run --locked pytest -q -rs --basetemp="$work/isolated-physical-power-and-workspace-regression-fixture-for-multibyte-paths-and-database-limits-on-macos-hosts-over-260-characters"
cd frontend
npx playwright install chromium
node --test tests/{support-check,condition-page,decision-page,flow-review}.mjs
# 使用本机 Chrome 可改用 V1_CHROME=1 npm test -- --workers=1
npm test -- --workers=1
cd ..
node tests/live/v1-assistant.cjs
# 批次演练使用内存生成的单元和合成进程。使用已安装的 Chrome 时在命令前加 V1_CHROME=1
.venv/bin/python -B tests/live/v1_model_batches.py
.venv/bin/python -B tests/live/v1_mesh_plans.py
.venv/bin/python -I -B scripts/start_macos.py --self-test
VE_PERSONAL_KIT="$work/no-kit" uv run --locked python tests/live/v1-suite.py v1-handbook v1-assembly-positions v1-solver-review v1-flow v1-trials v1-session v1-project-activity v1-panes v1-recovery v1-job-paths v1-analysis-external-mock
)
```

测试用独立的 ASCII 临时路径，避免多字节目录名让长路径用例超过 macOS SQLite 的路径限制。最后一条命令用不存在的目录关闭工具包检测。`v1-analysis-external-mock` 在浏览器模拟模型、票据和调度，保存与重启走隔离服务。仅有 Markdown、PDF 和预览图的文档仓不能作为 `--personal-kit`。项目中心用例见 [personal.spec.mjs](../frontend/tests/personal.spec.mjs)，构建产物回归见 [v1-suite.py](../tests/live/v1-suite.py)。

可选的三屏比对读取本地产品仓预览图，校验基线摘要并按原尺寸截图。输出目录须为仓外新目录，截图与差异留在本机。

```sh
out=$(mktemp -d /private/tmp/ve-preview.XXXXXXXX)
V1_SHOTS="$out" VE_PERSONAL_KIT="$out/no-kit" \
  VE_PREVIEW_DIR="$HOME/code/vibe-engineering-docs/docs/personal-v1/预览" \
  .venv/bin/python -B tests/live/v1-suite.py v1-preview-check
```

完整比对用 [personal-v1 发布附件](https://github.com/converged-today/vibe-engineering-docs/releases/tag/personal-v1)，ZIP 的 SHA-256 为 `2f6b5d0e6d7f47ff6486dd7e61c54279c6e4667708295ce097c9900d09356616`。解压到仓外，保留同级 SolidCraft 与原型源码。会话用例对同一浏览器内的四屏逐像素核对。下例用已安装的 Chrome 整帧软件渲染。去掉 `V1_RASTER=software` 可复核默认渲染，门槛相同。其余截图仅报告测量值，CAD 分屏分别记录主编辑器和历史视图就绪的状态。

```sh
(
export V1_CHROME=1 V1_RASTER=software
export VE_PERSONAL_KIT="/path/to/Vibe-Engineering-开源个人版V1文档"
for scene in v1-interface v1-portable v1-session; do
  V1_SHOTS="$(mktemp -d /private/tmp/ve-ui.XXXXXXXX)" .venv/bin/python -B tests/live/v1-suite.py "$scene" || exit 1
done
)
```

## 迁移与开源检查

第 08–10 章，AC-070–074。

- 在「本地存储与恢复 → 预览清理」复核候选。确认时服务再次扫描所有保存点和传递引用。每次最多 256 个孤立对象。原始 CAD、运行、归档和暂存文件不在清理范围。
- 资料附件缺失时，从启动保护页或「恢复为副本」核对原保存点。目录离线先接回原介质。选择原件补回时核对版本、字节数和摘要。已损坏文件保留，不会被替换。范围包括受管资料、历史修订和固定报告附件。
- 关闭旧服务，给升级命令指定两个不存在的目标目录。支持 `personal.sqlite3`、`flow.sqlite3` 版本 1 及登记的 `evidence/` 合成档案。原件、备份与新工程分开保留。旧 Flow 判定与场只读，核验用 `--inspect`。搬迁时保留完整工程目录，单系统便携包不带独立旧档案。

```sh
.venv/bin/python -I -B scripts/upgrade_personal.py --source ./legacy --backup ./backup --workspace ./upgraded
.venv/bin/python -I -B scripts/upgrade_personal.py --inspect --workspace ./upgraded
```

发布工具读取 **Git 暂存区**。先安装锁定依赖，在同一 `CARGO_HOME` 下核对各平台 Rust 归档与许可。跨平台缺包时给审计与打包命令附加 `--wheels 目录`，只接受与 `uv.lock` 同名同摘要的 wheel。完整仓严格检查遇到待授权素材会失败。精简源码包会逐项移除这些原件，保留来源、许可、依赖清单及重建说明。不要公开未核权的原件或 Git 历史。

```sh
uv sync --locked --group release
cargo fetch --locked --manifest-path src-tauri/Cargo.toml
.venv/bin/python -I -B scripts/release_audit.py --installed --history --summary --strict
```

单独构建精简包。校验时使用可信渠道另行取得的整包摘要。解压后按 README 启动，已缓存全部依赖时可给 `uv sync` 和 `npm ci` 加 `--offline`。依赖剔除样件的单测会注明缺件。精简包的手册演练核对缺件提示，外部网格模拟和批次演练共用自建单元。手册正文和原型图在完整仓核对。

```sh
.venv/bin/python -I -B scripts/export_source.py build ../CE-source.zip
.venv/bin/python -I -B scripts/export_source.py verify ../CE-source.zip --sha256 "$CE_SOURCE_SHA256"
```

## Windows 开发机

下文样件名对应完整仓的 `examples/personal-v1/`。精简包只保留[来源和摘要](../scripts/release-samples.json)。

使用独立测试目录。完整离线包解压后，确认同一目录下有 `SolidCraft/embed.js` 和 `02-开发文档.html`。在仓库根目录用 Python 3.12、Node 24 和锁文件安装。下面以相邻的 `.tools` 为工具目录，按实际路径设置。

```powershell
$tools = (Resolve-Path '..\.tools').Path
$env:VE_PERSONAL_KIT = Join-Path $tools 'personal-v1'
$env:V1_SHOTS = (New-Item -ItemType Directory -Path (Join-Path $env:TEMP ([guid]::NewGuid().ToString()))).FullName
uv sync --locked
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
Push-Location frontend
try { npx.cmd playwright install chromium --only-shell } finally { Pop-Location }
$env:VE_V1_DIST = (Resolve-Path 'frontend/dist').Path
uv run --locked python -m pytest -q tests/unit/test_document_pdf.py tests/unit/test_acceptance_kit.py
uv run --locked python -X utf8 tests/live/v1-suite.py v1-interface v1-portable
uv run --locked vibe-ce-api --workspace ./workspace/win-test --web-dist $env:VE_V1_DIST --personal-kit $env:VE_PERSONAL_KIT
```

| 服务启动参数 | 测试环境变量 | 用途 |
| --- | --- | --- |
| `--modal-archive` | `VE_CE_MODAL_ARCHIVE` | 只读 R04 / R05 归档，独立于工作区 |
| `--ccx` | `VE_V1_CCX` | CalculiX 2.24 可执行文件。用悬臂模态 `cantilever.inp`或轴向拉伸 `axial.inp`检查自包含输入 |
| `--gmsh-env` | `VE_V1_GMSH` | 已核验的 Gmsh 环境。用带孔板 `plate-hole.step`验网格与选面，配合求解器验静力梁 `statics-beam.step` |
| `--modal-deck` | `VE_V1_DECK` | 配合求解器核对固定八孔输入 |

### 独立网格环境与 CAD 联调 · AC-002–004、024、025

沿用已核验的 `gmsh-local` 环境，或把 Windows x64 CPython 3.12.10 的原版 NuGet 包解压至 `$tools\python-nuget`。新建环境时使用 uv 0.14.0。保留相邻的 `python-nuget\tools` 和 `gmsh` 目录。服务核对完整配置、解释器、启动器、Gmsh 模块和动态库的摘要。移动目录后须按新位置重建环境。前两条命令仅在首次创建时执行。

```powershell
uv venv --python "$tools\python-nuget\tools\python.exe" "$tools\gmsh"
uv pip install --python "$tools\gmsh\Scripts\python.exe" --link-mode copy gmsh==4.15.2
$env:VE_V1_GMSH = Join-Path $tools 'gmsh'
$env:VE_STEP_GMSH = $env:VE_V1_GMSH
$env:VE_V1_CCX = Join-Path $tools 'CalculiX\2.24\ccx.exe'
$env:VE_V1_EVIDENCE = Join-Path $env:V1_SHOTS 'evidence'
uv run --locked python -X utf8 tests/live/v1-suite.py v1-geometry-revision v1-parametric v1-step-replay
uv run --locked python -X utf8 tests/live/v1-suite.py v1-step v1-surfaces v1-statics v1-contact
uv run --locked python -X utf8 tests/live/v1-suite.py v1-assembly v1-connectors v1-joint v1-clamp v1-friction
```

用 `scripts/m0_solidcraft.mjs` 生成并重开两版原生端盖，再用 `scripts/m0_native_check.py` 核对 STEP。将 `VE_V1_A_STEP` 指向校验后的 R05 STEP，运行 `uv run --locked python -X utf8 tests/live/v1-suite.py v1-topology-mapping v1-cover-replay v1-support-mapping`。最后一项会对拆孔正例提交本机测试作业。正常件按 `scripts/m0_modal.py prepare` 生成复核资料。正式基准需在求解前独立约定容差和振型配对，保留人工复核记录。

设置 `VE_V1_CCX` 后，可单跑 `uv run --locked python -X utf8 tests/live/v1-suite.py v1-analysis-external` 验证自建静力分析、真实票据和重启回看。使用可信测试输入，保留原始归档。专用流程见[单系统恢复](v1-device-restore.md)和[独立见证的保存中断试验](v1-physical-power.md)。

### 离线包内的 PDF · AC-061、062、071

用 `scripts/build_acceptance_kit.py build` 指定原版 Windows CPython 3.12.16 归档、已核验的测试工程和新输出路径。构建器检查锁定的 PyMuPDF 1.28.2 Windows wheel 所含运行文件、`mupdfcpp64.dll`、`METADATA` 和 `COPYING`，保留原始双许可声明。仅供用户内部验收时可通过 `--personal-kit` 携带指定的编辑器与手册。运行 `check --archive <包> --sha256 <构建端摘要> --extract <新目录> --smoke` 核验文件，并用包内 Python 复验 API 导入、中文 PDF 往返和命令行帮助。外部求解器及独立网格环境仍需另配。

### Windows 实算复验 · AC-006、037、044–052

使用具备测试依赖的独立环境，先构建前端。设置 `VE_V1_CCX` 指向核验过的 CalculiX 2.24，设置 `V1_SHOTS` 和 `VE_V1_EVIDENCE` 指向两个仓外测试目录。以下三组场景无需加载原生 CAD。要核对界面，另设 `VE_PREVIEW_DIR` 指向产品文档的「预览」目录，再运行 `v1-preview-check`。

```powershell
$env:VE_V1_DIST = (Resolve-Path frontend/dist).Path
uv run --locked python -m pytest -q tests/unit/test_validation_runs.py tests/unit/test_ccx_dynamics.py tests/unit/test_ccx_structural.py tests/unit/test_ccx_thermal.py
node --test frontend/tests/validation-runs.mjs
uv run --locked python -X utf8 tests/live/v1-suite.py v1-validation-runs v1-models v1-analysis-external
```

浏览器复验用新建系统逐类提交，并为谐响应变更质量后再运行一次。服务重启后先回读较早的运行再比较两条曲线。检查证据目录内的 `validation-receipts.json`、`validation-pair.json` 和各次运行原件。独立解析算例、模拟、实算分开记录，不能用这些结果替代前端盖的独立基准。

### Windows 样例入口

- 「＋ → 打开本地 STEP → 打开原生端盖」可核对 R04、R05 的筋厚和回读。选择「打开原生模型」可导入原生拉杆 `parametric-bar.native.json`，修改 `span` 后另存设计。用「使用此 STEP」进入网格页，复用网格时工况和结果保持独立。
- 带孔板 `plate-hole.step`可在「直接编辑」中依次偏移顶面 +3、−1 mm，核对厚度 6 → 9 → 8 mm 后另存副本。装配换版后逐实例复核支承映射，旧确认失效。
- 为已保存版本的零件新建 CalculiX 静力或模态分析。在网格页导入外部拉杆网格 `external-bar.inp`，静力示例选择 mm 后手动绑定 BODY、FIXED 和 TIP。混合网格 `external-dual-mixed.inp`为 LEFT、RIGHT 分别指定材料。「复制工况」保留已应用的设置与原件摘要。重新绑定、冻结并确认后才能派发。用「实算记录」核验原工况和方案的票据，备份不携带本机请求。

## 验收记录

按第 10 章在仓库外按构建、环境、AC 编号和执行序号留存样件版本、命令、原始输入输出、预期与实测、阈值、差异、复测和复核记录。公开进度只写可复现范围和缺口。旧文档可从 Git 历史查阅，例如 `git show 99332dc:docs/v1-audit.md`。
