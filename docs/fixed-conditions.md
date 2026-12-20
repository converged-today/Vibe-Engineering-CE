# R05 前端盖双工况联调与验收

**结论**　同一件 SolidCraft R05 在本机 CalculiX 2.24 下完成八孔与四孔两种安装模态。四孔一阶低 1149.028 Hz，降幅 20.07%。四孔独立重提后六阶频率与全场振型复现。工作台已用隔离副本走通逐项采信、预算核对、批准、失效和合入。

**适用范围**　公开模板的软件联调。所有实算沿用标记为 `PYTEST-SIMULATION-ONLY` 的自动化模拟复核。演练主线与真实工程分离。未使用工程师身份签署，未作独立工程验收。所需的独立建模、计算前约定和差异核查见[四孔参照交接](four-reference.md)。

## 工作台入口

| 入口 | 建议先看 |
| --- | --- |
| [Flow 关系图](http://127.0.0.1:8772/?proposal=P0001) | 通过产品树在电驱总成、壳体组件、前端盖间切换。单击选择并联动右侧 Agent，双击或用箭头打开工作页。左栏「评审合并」显示阻断项。 |
| [四孔固定](http://127.0.0.1:8772/?proposal=P0001&view=four) | 核对固定和释放的孔壁，检查预检、材料、边界、网格、六阶振型、运行记录与输入摘要。 |
| [同版工况对照](http://127.0.0.1:8772/?proposal=P0001&view=conditions) | 同步视角，切换任一阶次、播放振型、检查输入与支承。下方分列同序差值与配对频差。 |
| [验证与评审](http://127.0.0.1:8772/?proposal=P0001&view=decision) | 初始八孔必验、四孔参考。先点运行号读原输入和振型，再按工况单独采信一阶频率。质量预算与变更历史在同页。操作会写入本机演练区。 |
| [已合入演练](http://127.0.0.1:8773/?proposal=P0001&view=decision) | 切换「变更历史」，检查第 6 条失败与第 8 条重新批准，再看第 9 条合入的历史快照。 |
| [断网只读工作台](../../outputs/Vibe-Engineering-CE/Fixed-Conditions/offline/Workbench.html) | 直接在浏览器打开单个 HTML。带两次运行的六阶场、配对表、质量预算与演练历史。 |

本轮的 8772 与 8773 分别读取 `Fixed-Conditions/work` 和 `Fixed-Conditions/merged`。上一轮 [8771 设计与复算](design-iteration.md) 仍使用独立数据目录。8772 初始为版本 16，未采信，主线为 R04。另存 `candidate` 作为同一版本的回归来源。8773 为版本 25，演练主线指向发布件 `r-1df58b9e2754bc67-2c90534a965213129f94f0b74b70069e`。

## 计算可比性

沿用前一轮发布的前端盖，筋厚 5 mm，单实体，示例铝，E 为 70000 MPa，泊松比 0.33，密度 2700 kg/m³。求解使用 mm、N、MPa、t 和 s，无外载。两工况使用相同 STEP、材料、10647 个节点和 5264 个 C3D10 单元。最小 SICN 为 0.17656，最小雅可比行列式为 3.81266，网格体积偏差为 +0.14186%。

与原型 F1、F3、F5、F7 对应的 H01、H03、H05、H07 位于半径 50 mm 的分布圆，自 +Y 向 +X 编号。四孔预设完整固定这四个孔壁的三个平移自由度。两份实交 INP 保留八个孔的节点集，逐字节比较仅相差 H02、H04、H06、H08 四行边界。四孔 704 个固定节点中含 506 个中间节点，八孔 1408 个中含 1012 个中间节点。所有固定节点在六阶上的位移均为零。[逐孔支承与实际输入核查](../../outputs/Vibe-Engineering-CE/Fixed-Conditions/support_report.json)

| 频率，Hz | 1 阶 | 2 阶 | 3 阶 | 4 阶 | 5 阶 | 6 阶 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 八孔 R01w3zf7t | 5723.870 | 10373.790 | 10383.070 | 16827.910 | 16834.200 | 19483.160 |
| 四孔 Rfukhnj88 | 4574.842 | 5198.598 | 5470.868 | 5472.393 | 5950.745 | 9256.640 |
| 四孔复跑 Rtqs14l5h | 4574.842 | 5198.598 | 5470.868 | 5472.393 | 5950.745 | 9256.640 |

- 按全体节点标签对齐三个方向位移，以等权 MAC 比较。第一阶与第一阶配对，MAC 为 0.960729。其余五阶未配对，不据同序频差推断同一振型的变化。色标为归一化相对振幅，显示变形倍数仅用于观察。
- 回归的最低匹配值为 0.90，最小区分度为 0.05，近频间隙为 0.005。近频簇按子空间比较。参数仅用于该样例的软件回归。[完整矩阵及配对](../../outputs/Vibe-Engineering-CE/Fixed-Conditions/pair.json)
- 两次四孔使用不同的尝试和运行。计算输入与 DAT 相同。FRD 只排除已识别的日期和时间行，VTU 逐个解码核实运行号后只排除该值，其余字节一致。票据编号在各自队列内分配，跨目录请同时使用运行号、复核摘要与提案定位。[复跑核对结果](../../outputs/Vibe-Engineering-CE/Fixed-Conditions/reproducibility.json)

## 采信、预算与合入

[初始候选快照](../../outputs/Vibe-Engineering-CE/Fixed-Conditions/candidates.json) 中正式值、余量均为空。只有对指定发布件、指定工况和指定运行执行采信，才写入该项一阶频率。退回指标需写理由，保留来源。本轮每个工况只提供一份完成的候选，退回后可在新提案重做。右侧助手只读。

质量以发布 CAD 的体积和指定材料为依据。前端盖 0.183631 kg，上限 1.50 kg，余量 1.316369 kg。其余位置采用 PRD §2.1 的样例合计 21.54 kg，未提供逐件 BOM。总成 21.723631 kg，上限 23.10 kg，余量 1.376369 kg。设计质量只记入一次，不随工况数累加。门槛与其余部件合计来自文档，频率及端盖质量来自本机样件。

[合入演练快照](../../outputs/Vibe-Engineering-CE/Fixed-Conditions/review.json) 保留以下 9 条操作。

| 历史 | 操作与验收点 |
| --- | --- |
| 1–3 | 采信八孔。把四孔由参考改为必验，八孔采信保留，缺少四孔证据阻止批准。退回提案并写明理由。 |
| 4–5 | 单独采信四孔，最不利项为四孔，批准提案。 |
| 6 | 测试时提高下限至 5000 Hz。八孔余量 +723.870 Hz，四孔差 425.158 Hz，原批准失效，直接合入被拒绝。 |
| 7–9 | 恢复 500 Hz 后仍须重新批准。先取消一次合入并核对 R04 未变化，再确认合入。重启后保留 9 条，重复合入被拒绝。 |

最终两项余量分别为 +5223.870 和 +4074.842 Hz。每条新记录保留操作来源、时间、判定和验证版本变化，采信项另列指标和单位。自动化用 Playwright 标识。本机账户仅表示服务的执行账户。旧历史缺少来源时显示「记录未附」。内容摘要用于检测意外变化，不承担签名认证。

## 本机复验

最终后端套件 963 项通过，8 项在当前沙箱跳过。其中 7 项用包含 NumPy、PyVista 的参考环境补测通过，另 1 项硬链接保护在本机补测通过。前端 Playwright 回归 18 项通过，工况、评审、支承和弹窗专项 4 项通过。另用隔离提案跑完真实接口联调及断网回读，覆盖 1480 × 924 与 1280 × 720。Ruff、mypy 与 TypeScript 构建通过。为导出单个 HTML 保留单包构建，Vite 对约 509 kB 的脚本给出大小提示。

在 `E:\VibeCAE\Vibe-Engineering-CE` 运行。前两条仅检查，服务停止后才需在两个终端执行相应的启动命令。默认仅监听本机。

```powershell
.\.venv\Scripts\python.exe -B -X utf8 scripts\start_iteration.py --conditions --check
.\.venv\Scripts\python.exe -B -X utf8 scripts\start_iteration.py --merged --check
.\.venv\Scripts\python.exe -B -X utf8 scripts\start_iteration.py --conditions
.\.venv\Scripts\python.exe -B -X utf8 scripts\start_iteration.py --merged
```

只读核对候选、合入和复跑。最后两个浏览器命令使用全新输出目录，名称已存在时需换一个未使用的编号。默认不提交新求解，评审写入由 candidate 复制的临时目录。

```powershell
$bundle = (Resolve-Path ..\outputs\Vibe-Engineering-CE\Fixed-Conditions).Path
$python = '.\.venv\Scripts\python.exe'
& $python -B -X utf8 scripts\m4_review_report.py --workspace "$bundle\candidate" --proposal P0001 --version 16
& $python -B -X utf8 scripts\m4_review_report.py --workspace "$bundle\merged" --proposal P0001 --version 25
& $python -B -X utf8 scripts\m4_repeat.py --first "$bundle\candidate" --second "$bundle\repeat" --versions 16 25
node tests/live/decision.mjs check90 delivery
node tests/live/conditions_offline.mjs "$bundle\offline\Workbench.html" ..\tmp\ce-m4\offline90
```

[产品关系图](../../outputs/Vibe-Engineering-CE/Fixed-Conditions/screenshots/Project.png) · [工况对照](../../outputs/Vibe-Engineering-CE/Fixed-Conditions/screenshots/Conditions.png) · [质量预算](../../outputs/Vibe-Engineering-CE/Fixed-Conditions/screenshots/Mass.png) · [判据变更](../../outputs/Vibe-Engineering-CE/Fixed-Conditions/screenshots/Threshold.png) · [操作历史](../../outputs/Vibe-Engineering-CE/Fixed-Conditions/screenshots/History.png) · [离线记录](../../outputs/Vibe-Engineering-CE/Fixed-Conditions/offline-check/browser-check.json)

## 开发依据与边界

- [产品需求文档 v2.7 §2、§3、§4](../../vibe-engineering-docs/docs/产品文档源文件/Vibe-Engineering-产品需求文档-v2.7.md) 定义样例、指标、质量和合入约束。
- [工程空间与工作页 v2.7 §4、§5、§7](../../vibe-engineering-docs/docs/产品文档源文件/Vibe-Engineering-工程空间与工作页-v2.7.md) 和[产品文档](../../vibe-engineering-docs/docs/Vibe-Engineering-产品文档-v2.7.html) 规定工作页和关系图交互。按[同版本地交互原型](../../vibe-engineering/docs/VibeWorks-交互原型-v2.7.html) 核对树、画布、工具栏、右侧 Agent 与居中评审入口。本轮实现公开端盖路径，未覆盖通用自由建图、其他零件与全部原型场景。
- [MVP 开发计划 §3、§4、§6.2](../../vibe-engineering-docs/docs/产品文档源文件/Vibe-Engineering-MVP开发计划-v2.7.md)、[第一版开工终审](../../vibe-engineering-docs/docs/产品文档源文件/Vibe-Engineering-第一版开工终审-v2.7.md) 与[两阶段开发路线](../../vibe-engineering-docs/docs/产品文档源文件/Vibe-Engineering-两阶段开发路线.md) 界定公开模板、单机演练和独立验收。本轮固定一件前端盖、两种支承和一条一阶频率需求。真实装配明细、异网格或跨软件对算、多方案评审待后续实现。
