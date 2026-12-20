# Vibe Engineering CE

Vibe Engineering Community Edition 是面向个人工程师的本地 CAD 与 CAE 工作台。以电机前端盖改型为例，从设计修订追踪到仿真输入、模态结果、指标采信与评审记录。

**开发预览版** · [AGPL-3.0-only](LICENSE) · [产品与开发文档](https://github.com/converged-today/vibe-engineering-docs) · [测试说明](#检查)

## 从源码启动

在 Windows 上准备 Git、Python 3.12、uv、Node.js 24 和 npm。用 PowerShell 执行以下命令。

```powershell
git clone https://github.com/converged-today/Vibe-Engineering-CE.git
Set-Location Vibe-Engineering-CE
uv sync --locked
npm --prefix frontend ci
npm --prefix frontend run build
uv run --locked vibe-ce-api
```

打开 [本机工作台](http://127.0.0.1:8765/)，进入「验证」页，从[合成样例](#从候选到判定)体验采信、门限重评和按运行查证。首次启动会在本机创建独立工作区。

下文的 8769、8771、8772、8773 端口及 `E:\VibeCAE` 路径均指开发机的实算联调环境。复现实算需要另备 SolidCraft、Gmsh、CalculiX 和对应样件归档，详见[设计与复算](docs/design-iteration.md)和[双工况验收](docs/fixed-conditions.md)。仓库仅发布 CE 源码、文档和测试，不含本机工程、试算归档或第三方软件安装包。

<details>
<summary>展开开发机实算记录与历史工作台入口</summary>

## R05 双工况工作台

从 [Flow 关系图](http://127.0.0.1:8772/?proposal=P0001) 进入 [八孔与四孔对照](http://127.0.0.1:8772/?proposal=P0001&view=conditions)，或直接打开 [逐指标采信与质量预算](http://127.0.0.1:8772/?proposal=P0001&view=decision)。8772 初始保留 R04 主线和两项待采信结果。两次四孔实算分别为 `Rfukhnj88` 和 `Rtqs14l5h`，一阶均为 4574.842 Hz。

[8773 合入演练](http://127.0.0.1:8773/?proposal=P0001&view=decision) 使用独立副本，含提高频率下限、批准失效、重新批准及合入的历史。公开样件使用自动化模拟复核，未作正式工程签署。[验收记录与重启命令](docs/fixed-conditions.md) · [离线只读工作台](../outputs/Vibe-Engineering-CE/Fixed-Conditions/offline/Workbench.html) · [独立参照交接](docs/four-reference.md)

下载本机 [R05 双工况验收包](../outputs/Vibe-Engineering-CE/Fixed-Conditions-R05.zip) 和 [SHA-256 校验值](../outputs/Vibe-Engineering-CE/Fixed-Conditions-R05.zip.sha256)。解压后打开 `offline/Workbench.html`。候选、演练合入和复跑各自保留完整的输入、求解日志与振型场。

## 上一轮本机设计与联动复算

在 [8771 工作台](http://127.0.0.1:8771/) 打开「提案设计」，或直接进入 [P0002 参数页](http://127.0.0.1:8771/?proposal=P0002&view=CAD05)。选择 **5 mm**，保存草稿，核对几何和质量后发布。进入 CAE，选择「仅八孔采用 R05」，逐孔检查并预检。复核和提交各自确认。项目中心可新建独立提案。

查看 [P0001 本轮六阶结果](http://127.0.0.1:8771/?proposal=P0001&view=R05)、[本轮振型对比](http://127.0.0.1:8771/?proposal=P0001&view=comparison) 和 [本轮离线单文件](E:/VibeCAE/outputs/Vibe-Engineering-CE/Design-Iteration/offline/Workbench.html)。公开回归中使用自动化模拟复核，求解由本机 CalculiX 2.24 实际执行。未进行工程采信、合入或独立工程验收。详细数据、适用范围与复现方式见 [设计发布与复算验收](docs/design-iteration.md)。

仅在服务已停止时，在 CE 根目录执行以下命令重启交付构建。

```powershell
.\.venv\Scripts\python.exe -B -X utf8 scripts\start_iteration.py --check
.\.venv\Scripts\python.exe -B -X utf8 scripts\start_iteration.py
```

## 前一轮只读工作台

Windows 单机开发版。打开 [旧版 Flow 工作台](http://127.0.0.1:8769/) 或 [旧版单文件离线工作台](E:/VibeCAE/outputs/Vibe-Engineering-CE/Workbench-R04-R05/Workbench.html)，在关系图双击前端盖设计或安装模态。选择「版本对比」查看两版质量和频率，点阶号联动旋转两个振型。返回 Flow 会保留选中对象与已打开的工作页。

**实机回归**　主线 R04 和提案 R05 来自 SolidCraft 公开端盖、Gmsh 网格和 CalculiX 2.24 的两次指定运行。两版均为自动化测试模拟复核，未签署、未采信。CAD 概览显示重开参数及冻结网格外表面。证据只读，右侧助手只检索本机记录。详见 [两版联调与验收](docs/r05-validation.md) 和 [界面核对](docs/ui-alignment.md)。

**合成验证**　在线工作台左侧「验证」单独使用合成工程，支持候选采信、退回、修改下限和从历史判定回查原运行。八孔 A 的 512.4 Hz 与四孔 F 的 486.2 Hz 仅验证操作逻辑。离线版不含此入口。

## 启动只读工作台与合成验证

已运行的 8769 预览使用独立构建与隔离样本。下列命令用于从本机源码另启实例，适用于已安装依赖的 CE 目录。已启动的 8765–8768 旧预览可继续保留。仅查档可直接双击上方离线 HTML。

```powershell
$archive = 'E:\VibeCAE\outputs\Vibe-Engineering-CE\M0-20261219-Rztnykz9i-Rc5fj00ri-design'
$ws = 'E:\VibeCAE\tmp\ce-r05\reopen'
npm --prefix frontend run build
.\.venv\Scripts\python.exe -B scripts/start_workbench.py --workspace $ws --modal-archive $archive --check
.\.venv\Scripts\python.exe -B scripts/start_workbench.py --workspace $ws --modal-archive $archive --port 8770
```

以上实例位于 [本机 8770](http://127.0.0.1:8770/)。[归档读取与启动检查](docs/modal-api.md)说明了运行号与清单绑定。缺少实机归档时显示「记录未附」，不会使用合成值补齐。

</details>

## 使用合成工作区

仅运行默认工程与合成验证时，在项目根目录打开 PowerShell。已经安装依赖并构建过界面时可执行以下命令。

```powershell
.\.venv\Scripts\vibe-ce-api.exe
```

浏览器打开 [本机工作台](http://127.0.0.1:8765/)。前台服务可按 Ctrl+C 停止。默认工程保存在当前目录的 `workspace/flow.sqlite3`。重新打开同一工作区会保留历史，想从初始案例开始可指定新的空目录。

```powershell
.\.venv\Scripts\vibe-ce-api.exe --port 8766 --workspace ".\workspace\第二次 验证"
```

项目用 `uv.lock` 与 `frontend/package-lock.json` 固定依赖。首次安装需要包源或匹配的本地缓存。

开发界面时可另开终端运行 `npm --prefix frontend run dev`，Vite 将 `/api` 代理到本机 8765 端口。使用生产构建时先构建前端，再启动服务。

## 从候选到判定

以下步骤使用「验证」页和新建的空白合成工作区。8769 附带的回归样本中 A 已采信，B 重跑失败，适合检查从失败记录返回 A 的原始输入。

1. 保持默认八孔必验、四孔参考。运行 A 初始为候选，正式值与余量留空，通过数为 **0/1**。
2. 核对右侧输入摘要，点击「采信一阶频率」并确认。下限 500 Hz 时通过数为 **1/1**，余量 **+12.4 Hz**。
3. 点击「修改下限」，输入 520 后预览。取消不会写入。确认后通过数为 **0/1**，余量 **−7.6 Hz**。恢复到 500 后，三次判定均引用 A，运行数量不变。
4. 在 500 Hz 下给八孔「追加合成运行」，输入 B 和 498.6。原采信值保留，需求显示待复核。填写理由退回 B 可恢复使用 A，也可说明理由改采 B。
5. 切到四孔固定并设为必验。缺采信时待验证，采信 F 后差 13.8 Hz。设回参考时，四孔仍显示自己的判定。

同一需求只计一次。所有必验工况均达标且无未决冲突时才通过。仅有整项通过标记时仍缺逐指标证据。频率只接受 Hz，使用十进制数比较，恰好等于下限也达标。

## 按运行查证

在运行证据区或历史记录中打开指定运行，核对当时的设计修订、工况、输入摘要、结果发布版和频率表。切换查看的阶次不会修改一阶频率的采信记录。默认样例只提供一阶频率，未附振型场文件。

需要验证同一份输入重跑后的归属时，按[双运行样本说明](docs/run-evidence.md)创建独立工作区。A 和 B 的频率表、第四阶测试文件分别归档。若 A 的文件丢失，仍可读 A 的频率表，界面应提示缺失，不能改用 B 的文件。样本字节仅用来验证文件归属和完整性。

## 代码与数据边界

| 位置 | 职责 |
| --- | --- |
| `backend/vibe_engineering/flow/` | Pydantic 记录、合成样例、按输入匹配证据、工况汇总及判定历史 |
| `backend/vibe_engineering/evidence/` | 按运行保存和读取合成频率表及场文件，核对来源和完整性 |
| `backend/vibe_engineering/workspace/store.py` | 每个工作区一份 SQLite 数据库。写锁下核对预期版本，回读验证后提交 |
| `backend/vibe_engineering/tools/registry.py` | 本机 REST API 和 CLI 共用的命令、参数与错误返回 |
| `frontend/src/` | React、TypeScript 工作台，四孔和八孔示意图，采信与历史对话框 |
| `tests/`、`frontend/tests/` | 领域、事务、接口和浏览器回归 |

`GET /api/status` 与 `.\.venv\Scripts\vibe-ce.exe status` 返回同一份状态。写入使用 `POST /api/commands/{name}` 或 `vibe-ce <name> '<JSON 参数>'`。所有修改都需传当前 `data.revision` 作为 `expected_revision`。若另一窗口已写入，刷新并重新核对后再操作。

| 命令 | 除预期版本外的参数 |
| --- | --- |
| `accept` / `return` | `run_id`，退回或冲突改采时必须填写 `reason` |
| `preview_limit` / `set_limit` | `limit_hz`，预览仅返回拟议判定 |
| `set_role` | `condition_id` 与 `role`，取值为 `required` 或 `reference` |
| `record_run` | 合成 `run`，提供独立运行号及与工况一致的完整输入引用 |
| `change_input` | `condition_id`、完整 `source` 与 `reason`，按工况记录换版，保留旧输入和历史 |

`GET /api/run-evidence?run_id=A&mode=4` 只读查询运行 A 的指定阶次。当前范围限单机一条需求，操作人记作本机用户。[旧版记录与失败运行](docs/m1-compat.md)、[输入换版与迟到结果](docs/m1-versions.md)和[原输入快照](docs/m2a-preview.md)均有独立回归。只有已登记的旧输入可接受迟到记录，结果只归原输入。不要把本机服务开放为多人写入服务。

## 检查

```powershell
uv run --locked pytest -q
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy backend tests scripts
npm --prefix frontend run build
npm --prefix frontend test
```

浏览器测试使用独立临时工程和端口 14173、18765、14183、18783。新机器如缺少 Chromium，在 `frontend` 下运行 `npx playwright install chromium`。参考项目的复核、CalculiX 薄板与 Gmsh 支架实算另见 [M0 基线记录](docs/m0-baseline.md)。

## 依据与许可

开发文档采用本地 `E:\VibeCAE\vibe-engineering-docs` 当前工作目录中的原文。各章节的使用范围见[开发约定](AGENTS.md)。

| 当前模块 | 开发文档 | 已覆盖范围 |
| --- | --- | --- |
| M0 既有基线 | 《MVP 开发计划》§3 第 1 项和 §6.3 | 参考仓库复核、薄板模态、支架网格等基准复跑 |
| M1 逐指标采信与重评 | 《两阶段开发路线》§2、《产品需求文档》§4.1–4.2 和 T02、T05 | R04 合成频率、门限重评、工况角色、冲突与历史 |
| M1 / M2a 按运行查证 | 《第一版开工终审》§2、《产品需求文档》§3.2、《MVP 开发计划》§6.1 | 同输入 A、B 的频率表和第 4 阶测试文件归属、历史只读入口与缺场提示 |
| M0 实机联合回归 | 《MVP 开发计划》§3、§6 | [双修订与八孔模态](docs/m0-native.md)、[助手查询预览和取消](docs/m0-probe.md) |
| M0 两版结果查证 | 《MVP 开发计划》§6.2、《工程空间与工作页》 | [两版实算及验收](docs/r05-validation.md)、[振型配对](docs/m0-compare.md)、[原始频率核验](docs/m0-roundtrip.md)、[离线查看](docs/m0-view.md) |
| M1 CAD 质量 | 《产品需求文档》§4–5 和 T10 | [按装配位置去重、缺项判定与待发布件检查](docs/m1-cad-mass.md) |

以上只列已实现部分。项目沿用 `Vibe-CAE` 的分层、图标模块和 AGPL-3.0-only 许可，见 [LICENSE](LICENSE)。合成工作台可以独立构建运行，M0 实机工具的外部依赖见各项说明。
