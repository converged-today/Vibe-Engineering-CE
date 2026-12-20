# 提案内的前端盖八孔复算

[RecomputePage](../frontend/src/RecomputePage.tsx) 用于本机提案的「安装模态 · 提案」标签，按 [IterationProps](../frontend/src/iteration.ts) 接入。[样式](../frontend/src/recompute.css) 复用工作台的仿真树、设置窗、相机工具和 ModalViewport。页面只覆盖公开毫米制单实体、示例铝、4 → 5 mm 和八孔固定。主线与历史运行仍从原入口只读查阅。

依据为[两阶段路线 §2](E:/VibeCAE/vibe-engineering-docs/docs/产品文档源文件/Vibe-Engineering-两阶段开发路线.md#personal)、[MVP §3、§4 M3–M5、§6](E:/VibeCAE/vibe-engineering-docs/docs/产品文档源文件/Vibe-Engineering-MVP开发计划-v2.7.md#caegates)、[工作页的单项复算及 §7](E:/VibeCAE/vibe-engineering-docs/docs/产品文档源文件/Vibe-Engineering-工程空间与工作页-v2.7.md#rerun)、[PRD §3.2、§4、§5、§8](E:/VibeCAE/vibe-engineering-docs/docs/产品文档源文件/Vibe-Engineering-产品需求文档-v2.7.md)、[版本管理 §3](E:/VibeCAE/vibe-engineering-docs/docs/产品文档源文件/Vibe-Engineering-优化试验与版本管理-v2.7.md)和[开工终审 §2 与 CAE 工作页终审](E:/VibeCAE/vibe-engineering-docs/docs/产品文档源文件/Vibe-Engineering-第一版开工终审-v2.7.md#caereview)。设置与结果布局分别对照本机原型 `doc-4-cae.png`、`prototype-field-4.png`。

## 复现路径

从中控的隔离提案打开 CAD 和 CAE。页面不自行选择工程目录或查询历史 R05。

| 操作 | 核对点 |
| --- | --- |
| 从 CAD 草稿进入 CAE，再从已发布的 R05 进入 | 草稿不能采用。发布后显示「设计 R05 · 算例 R04」、两版设计质量和复算范围。「查看 R04 结果」查看基线频率，原振型从「安装模态 · R04」查阅。 |
| 点「仅八孔采用 R05」 | 控制器收到 `adopt`。返回新状态后八孔算例才切到 R05，原运行留在 R04。 |
| 到「边界」，点 H04，再逐孔勾选复查 | 点孔号只定位。少勾 H04 时显示复查 7/8 及待查孔号。几何孔位数与人工复查数分别显示。全部有效且已勾选才开放「生成网格并预检」。按孔号排序传递 `act("prepare", {supports})`。 |
| 打开「边界」「网格」「输入快照」 | STEP 预览点只用于高亮。冻结后可查逐孔 CAD 面、单元侧数、节点号、全体固定节点及中间节点数。复核包、STEP、网格或 INP 摘要冲突、支承不完整时不得签署。 |
| 返回「人工复核」 | 依次核对单位制、材料、载荷与作用区域、约束、网格质量、转换。六项无默认勾选，复核人去除首尾空白后不能为空。仅「签署复核」触发 `confirm`，参数为 `reviewer` 和按 `reviewKeys` 排列的 `checklist`。 |
| 已签署后打开「提交求解」并取消 | 对话框显示复核人、R05、请求及复核包摘要。取消、Esc、返回提案均不提交。只有在对话框点「确认提交求解」才触发 `run`。 |
| 切到其他页后返回，或重新打开同一提案 | 以控制器返回的提案、版本和阶段恢复。切换输入会重置旧复查、复核人和提交框。关闭标签或刷新不保存未送出的勾选。运行中的请求不自动重提。失败时查「记录」，「返回复查」调用 `retry`，保留事件并重新复查。 |
| 打开「振型结果」并选第 4 阶 | 仅本提案完成且与冻结输入匹配后开放本次频率。核对运行号、复核摘要、阶次、DAT 频率和向量覆盖。缺场时保留可读表值并标明缺场，不借用其他运行。播放、倍率、色标和视角不写入工程。相对位移仅供观察，页面不执行采信。 |

控制器负责附加提案、版本、发布件标识和复核摘要，核对原始产物并在离开后继续查询作业。实际资料结构见[预检与回读](m3-solver.md)。失败信息限于服务返回的错误、事件和已有回执，不推断未附票据、运行号或求解日志。

## 窗口 05 验证记录

- **静态检查**　在 `E:\VibeCAE\Vibe-Engineering-CE\frontend` 执行 `node .\node_modules\typescript\bin\tsc --noEmit --pretty false` 通过。没有写入 `frontend/dist`。
- **界面演练**　使用本机 Playwright 的离线页面，在 1440 × 880、1280 × 720、1024 × 720、720 × 600、420 × 720 下检查了面板和视口。窄窗默认收起遮挡振型的系统树，可用工具栏重新打开。
- **合成回归**　直接传入状态并记录组件回调，未连接工程服务。检查草稿与发布、仅八孔采用、重复点击、漏查或缺失 H04、乱序勾选后顺序传参、六项与空白姓名拦截、切换输入和提案、取消提交、运行中与失败状态、六阶切换播放、色标倍率、缺场、错运行与错摘要。振型交互使用独立合成向量，未使用历史 R05。
- **只读网格检查**　读取窗口 03 的新预检样本 `m3-prepare-f42bc0`，核对原始摘要后用 `m0_view.surface` 提取外表面。页面显示 1,408 个固定节点，含 1,012 个中间节点，H01 对应面 45、76 个单元侧和 174 个节点。更换测试内存副本的面映射、清单或节点计数后，签署入口保持禁用。
- **未验范围**　本窗口未签署、提交、求解或采信。真实队列恢复、实算六阶回读、独立参照与工程验收由中控另行记录。界面演练不作为求解或工程验收证据。

本机临时检查脚本与截图在 [w05](E:/VibeCAE/tmp/ce-m3/w05)。保留本轮 `surface/R04.json`、`surface/R05.json` 及 `w05/precheck.json` 时，可在 PowerShell 中离线复跑。脚本将组件单独打包到临时目录，仅读取本机测试输入，不启动工作台服务。

```powershell
Set-Location -LiteralPath E:\VibeCAE\tmp\ce-m3\w05
$env:TEMP = (Get-Location).Path
$env:TMP = $env:TEMP
$env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $env:LOCALAPPDATA 'ms-playwright'
node .\check.mjs
```
