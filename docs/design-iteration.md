# 前端盖设计发布与 CAE 复算验收

本机联调已完成一次完整操作和一次独立重算。两次使用公开模板、真实几何内核与真实求解器。复核以 `PYTEST-SIMULATION-ONLY` 标识自动化模拟，结果未采信。未代替工程师签署，未做独立工程参照验收，未合入主线。

## 从工作台开始

| 入口 | 用途 |
| --- | --- |
| [Flow](http://127.0.0.1:8771/) | 查看主线、提案和变更记录。在项目中心切换或创建提案 |
| [P0002 设计参数](http://127.0.0.1:8771/?proposal=P0002&view=CAD05) | 从 R04 的 4 mm 端盖开始。改成 5 mm 后点「保存草稿」 |
| [P0001 已发布的 CAD](http://127.0.0.1:8771/?proposal=P0001&view=CAD05) | 查看已发布几何、材料版本、原生件与 STEP 摘要 |
| [P0001 复算结果](http://127.0.0.1:8771/?proposal=P0001&view=R05) | 点阶次查看本次振型，点「运行记录」核对日志、发布编号、票据及文件摘要 |
| [P0001 版本对比](http://127.0.0.1:8771/?proposal=P0001&view=comparison) | 点「振型配对」查看可对应的单阶频差。点「振型对照」查看双视口，也可从「配对依据」的矩阵单元进入 |
| [离线查阅](E:/VibeCAE/outputs/Vibe-Engineering-CE/Design-Iteration/offline/Workbench.html) | 下载或双击同一份 HTML 即可只读查阅 P0001 的两次运行。无本机服务时也可使用 |

1. 提案 CAD 里的 5 mm 按钮只改变待保存参数。保存后 SolidCraft Web 重开指定原始件并改动 `ribThickness`，再独立重开、导出、回读。草稿可以刷新后恢复。放弃草稿或取消发布都不会修改主线。关闭有未保存参数的设计页时会提示。
2. 核对体积、设计质量、材料和摘要，点「发布 R05」后再次确认。发布后 CAD 已是 R05，八孔算例仍引用 R04。单独选「仅八孔采用 R05」才会解除旧输入与当前算例的关联。
3. 定位并逐项复查 H01–H08。本轮实测漏选 H04 时显示 7/8，不能进行预检。补齐后生成网格并预检。设计页用 STEP 显示面，预检后 CAE 改用本次 C3D10 外表面。按孔号可以定位支承节点。
4. 预检、记录复核清单与提交求解相互独立。本机用户应核对实际输入及适用性。确认提交前可以取消，签署本身不会入队。计算时切回 Flow 后仍可回看该运行。服务异常中断时不自动重提。
5. 右栏 Agent 根据本机对象和实际提案记录响应，支持跨页继续询问、查看本页会话历史、定位加强筋、安装孔、支承、网格与振型。旧版本答复不能继续操作新版本。咨询没有写入权限，未连接外部模型。切换提案或刷新页面会清空本页对话。

## 验收结果

| 项目 | 主线 R04 | P0001 发布 R05 |
| --- | ---: | ---: |
| 运行号 | `Rztnykz9i` | `R01w3zf7t` |
| 加强筋厚度 | 4 mm | 5 mm |
| 实体体积 | 66955.3221 mm³ | 68011.3221 mm³ |
| 设计质量 | 180.77937 g | 183.63057 g |
| 网格折算质量 | 181.03987 g | 183.89107 g |
| 节点 / C3D10 单元 | 10650 / 5258 | 10647 / 5264 |
| 第 1 阶 | 5778.733 Hz | 5723.870 Hz |
| 第 2、3 阶 | 10408.070 / 10409.340 Hz | 10373.790 / 10383.070 Hz |
| 第 4、5 阶 | 16889.870 / 16892.490 Hz | 16827.910 / 16834.200 Hz |
| 第 6 阶 | 19494.900 Hz | 19483.160 Hz |

设计增重 **2.8512 g**。第 1 阶 MAC 为 0.999987，频差 −54.863 Hz（−0.9494%）。第 6 阶 MAC 为 0.944364，频差 −11.740 Hz。第 2–3 和 4–5 阶分别仅确认子空间对应，不做组内单阶归因。采样使用同一底面、2 mm 间距、2264 个点。振型归一化后只用于比较形态。

R05 使用示例铝 `sample-aluminum-v1`，E = 70000 MPa、ν = 0.33、密度 2700 kg/m³，输入换算 2.70×10⁻⁹ t/mm³。无外部载荷，八个孔整孔壁固定平移 1–3，约束 1408 个节点，含 1012 个中间节点。网格体积偏差 +0.141858%，最小 SICN 0.17656，最小雅可比行列式 3.81266。以上参数用于公开回归，未据此判定实际产品是否合格。

第二份隔离提案重走改型、保存、重开、取消发布、正式发布、采用、预检与提交。两次发布的原生件、STEP 和网格摘要相同。几何清单带生成时间，清单摘要、对应的 INP 来源注释与复核摘要随之变化。分别校验原件后，仅去掉这行来源注释计算有效输入摘要，结果相同。两份工作区的作业号和票据号相同，查证须保留提案路径、发布编号、复核摘要和运行号。

运行 `Rcmb6s0oo` 与 `R01w3zf7t` 的 DAT 文件逐字节一致。FRD 的 85152 行中仅第 5 行的求解时间不同。两次运行各自检查了全部 10647 个节点、六阶位移和 VTU 回读。对照程序再排除 FRD 固定头的日期、时间字段，逐字节检查其余内容。这项检查针对同一物理输入及指定软件版本下的重复性，不代表独立工程参照验收。

- [P0001 提案目录](E:/VibeCAE/outputs/Vibe-Engineering-CE/Design-Iteration/work/proposals/P0001)包含草稿、发布件、冻结输入、原始求解物与回读结果。原始联调目录保留在 `E:\VibeCAE\tmp\ce-m3\live1`。复制后逐一核对了原 57 份文件，交付副本加存[运行来源清单](E:/VibeCAE/outputs/Vibe-Engineering-CE/Design-Iteration/work/proposals/P0001/jobs/d017c3e760cbc3ec/provenance.json)。
- [双运行核对](E:/VibeCAE/outputs/Vibe-Engineering-CE/Design-Iteration/offline/acceptance.json)按各自阶序列出实测值。[振型配对](E:/VibeCAE/outputs/Vibe-Engineering-CE/Design-Iteration/matching.json)给出 MAC、子空间和可用频差。[复算回读](E:/VibeCAE/outputs/Vibe-Engineering-CE/Design-Iteration/repeat.json)来自第二次独立演练。[复算原件](E:/VibeCAE/outputs/Vibe-Engineering-CE/Design-Iteration/replay/P0001)已从临时目录复制并逐份核对 58 个文件，和可编辑 P0002 分开。[重复性报告](E:/VibeCAE/outputs/Vibe-Engineering-CE/Design-Iteration/reproducibility.json)列明两次 R05 发布编号、复核摘要、有效输入和全场对照摘要。
- [界面截图](E:/VibeCAE/outputs/Vibe-Engineering-CE/Design-Iteration/screenshots)覆盖 Flow、CAD、发布、七孔拦截、预检、六阶、日志、对照和 Agent。编辑到预检取自第二次演练，复核与结果取自 P0001。核对桌面 1480 × 924 及紧凑窗口 1280 × 720。
- [本机依赖检查](E:/VibeCAE/outputs/Vibe-Engineering-CE/Design-Iteration/environment.json)与[断网查阅记录](E:/VibeCAE/outputs/Vibe-Engineering-CE/Design-Iteration/offline/browser-check.json)分别记录本机工具和单文件加载情况。断网浏览器只请求了本地 HTML。

## 开发依据与模块边界

按 [两阶段开发路线](E:/VibeCAE/vibe-engineering-docs/docs/产品文档源文件/Vibe-Engineering-两阶段开发路线.md)、[MVP 开发计划 §3、§4、§6](E:/VibeCAE/vibe-engineering-docs/docs/产品文档源文件/Vibe-Engineering-MVP开发计划-v2.7.md)、[产品需求文档 §3.2、§4、§5、§6](E:/VibeCAE/vibe-engineering-docs/docs/产品文档源文件/Vibe-Engineering-产品需求文档-v2.7.md)、[工程空间与工作页](E:/VibeCAE/vibe-engineering-docs/docs/产品文档源文件/Vibe-Engineering-工程空间与工作页-v2.7.md)及[开工终审](E:/VibeCAE/vibe-engineering-docs/docs/产品文档源文件/Vibe-Engineering-第一版开工终审-v2.7.md)切分。Vibe-CAE 仅作实现及固定参考运行环境。

| 工作 | 代码和复现说明 |
| --- | --- |
| SolidCraft 原生编辑与独立几何回读 | [编辑桥](../backend/vibe_engineering/cad/bridge.py) · [原生件](m3-native.md) |
| 草稿与不可变发布 | [发布存储](../backend/vibe_engineering/cad/release.py) · [约束及用例](m3-release.md) |
| 网格、复核与求解 | [进程适配器](../backend/vibe_engineering/cad/solver.py) · [分阶段失败处理](m3-solver.md) |
| CAD 与 CAE 专页 | [CAD 参数页](m3-cad-ui.md) · [CAE 换版页](m3-cae-ui.md) |
| 中控与联调 | [提案状态机](../backend/vibe_engineering/cad/iteration.py) · [API](../backend/vibe_engineering/api/iteration.py) · [文件追溯](../backend/vibe_engineering/cad/trace.py) · [实机演练](../tests/live/iteration.mjs) |

提案模式显式启用，服务只监听本机回环地址。写入绑定提案号、版本及对应草稿、发布或复核摘要，跨进程写锁防止重复提交。读取模型时会复查来源，不会回退到旧 R05。单文件只含查阅数据，不含改参、发起作业或采信入口。

范围限于公开端盖 4→5 mm 与八孔固定。原型的布置用于真实端盖对象，未复制原型截图中的气缸体、虚构项目或无效操作。四孔实机、真实工程师复核、逐指标采信、需求预算和合入仍需独立完成。左侧「验证」使用单独合成数据，不会把公开实测结果写入正式需求。

## 本机复现

在 `E:\VibeCAE\Vibe-Engineering-CE` 执行。已有 8771 服务时，无需重复启动。真实工具依赖本机配置，特别是 `Vibe-CAE` 两套 Python、`tmp\m0next01\ref\backend` 固定参考后端、SolidCraft Web 构建、Chromium 用户缓存和 CalculiX 2.24。不要清理这些目录。

```powershell
$python = '.\.venv\Scripts\python.exe'
$base = 'E:\VibeCAE'
$out = "$base\outputs\Vibe-Engineering-CE\Design-Iteration"
$proposal = "$out\work\proposals\P0001"
& $python -B -X utf8 scripts\m3_doctor.py --base $base
& $python -B -X utf8 scripts\start_iteration.py --check
& $python -B -X utf8 scripts\m3_accept.py --base $base --proposal $proposal
& $python -B -X utf8 scripts\m3_repeat.py --first $proposal --second "$out\replay\P0001" --runs R01w3zf7t Rcmb6s0oo
& $python -B -X utf8 scripts\start_iteration.py --port 8771
```

改动前端后另建独立构建和工作区，避免影响已经打开的页面。

```powershell
$build = "$base\tmp\ce-m3\rebuild-$(New-Guid)"
npm --prefix frontend run build -- --outDir "$build\frontend\dist"
& $python -B -X utf8 scripts\start_iteration.py --frontend "$build\frontend" --workspace "$build\work" --port 8772
```

如需单独通过浏览器演练公开样件，选择尚不存在的 `live数字` 目录名。第一步在 18771 临时端口从 CAD 操作到预检后关闭服务。执行前请确保 `tmp\ce-m3\preview\frontend\dist` 为待验收构建。第二步必须明确提供逐项核对过的复核 SHA-256，专供隔离模拟复核。它会真实提交一次本机求解，不能用于人工签署。

```powershell
node tests/live/iteration.mjs live3 --prepare
# 核对本次 review.json、audit.json 与预检输入之后，显式设置 $checkedReviewSHA
node tests/live/iteration.mjs live3 --simulate $checkedReviewSHA
node tests/live/iteration.mjs live3 --inspect
```

导出只读报告时指定已完成的运行和全新输出目录。导出前验证两份冻结输入与场文件，禁止覆盖已有目录。离线查阅使用独立核对报告作对照。

```powershell
$dest = "$base\tmp\ce-m3\report-$(New-Guid)"
& $python -B -X utf8 scripts\m3_export.py --proposal $proposal --run-id R01w3zf7t --out $dest
node tests/live/workbench_offline.mjs "$dest\Workbench.html" "$base\tmp\ce-m3\offline" "$dest\acceptance.json"
```

## 回归检查

| 检查 | 结果 |
| --- | --- |
| 后端全量 | CE 环境通过 687 项，跳过 4 项。硬链接拒绝用例在支持硬链接的本机环境通过，3 项振型数值回归在固定参考环境通过。补测不与主套件重复计数。 |
| 静态检查 | Ruff 检查通过，134 个文件格式正确。mypy 检查 105 个文件通过。 |
| 同输入重复性 | [核对程序](../scripts/m3_repeat.py)只读回查两份独立提案。17 项单元测试覆盖跨运行、网格、有效输入、缺阶、字段差异与时间头格式。 |
| 前端 | TypeScript、Vite 构建通过，Playwright 18 项通过，独立支承组件测试通过。 |
| 交付构建 | 本机依赖检查 14 项通过。8771 的两个工作页、两份提案和配对接口均返回 HTTP 200。 |
| 离线报告 | Chromium 断网验证覆盖两次运行的六阶数据和振型。导出反例包括混用运行号、篡改场摘要和覆盖既有目录。 |

与原型核对时分别查看 [Flow](E:/VibeCAE/outputs/Vibe-Engineering-CE/Design-Iteration/screenshots/Flow-completed.png)、[CAD 参数](E:/VibeCAE/outputs/Vibe-Engineering-CE/Design-Iteration/screenshots/CAD-edit.png)、[CAE 结果](E:/VibeCAE/outputs/Vibe-Engineering-CE/Design-Iteration/screenshots/CAE-solved.png)和[振型对照](E:/VibeCAE/outputs/Vibe-Engineering-CE/Design-Iteration/screenshots/Twin.png)。测试通过代表本机功能与资料关联经核对，不能据此签发工程结论。
