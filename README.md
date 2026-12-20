# Vibe Engineering · 开源个人版 V1

本地 CAD 与 CAE 工作台，当前为开发预览。产品与交互按 [个人版 V1](https://github.com/converged-today/vibe-engineering-docs/tree/personal-v1/docs/personal-v1) 实施。进入 [开发约定](AGENTS.md)、[75 项切换审查](docs/v1-audit.md) 以及 [首批联调](docs/v1-integration.md)、[第二批联调](docs/v1-batch2.md)、[第三批联调](docs/v1-batch3.md)、[第四批联调](docs/v1-batch4.md)、[第五批联调](docs/v1-batch5.md)、[第六批联调](docs/v1-batch6.md) 和 [第七批联调](docs/v1-batch7.md) 查看进度。

## 本机启动

Windows 开发环境使用 Python 3.12、uv、Node.js 24 和 npm。在 CE 根目录运行以下 PowerShell 命令。文档包采用 V1 发布包完整解压后的目录，需要保留其中的 SolidCraft 子目录。

```powershell
uv sync --locked
npm --prefix frontend ci
npm --prefix frontend run build
$kit = (Resolve-Path ..\vibe-engineering-docs\docs\personal-v1).Path
.\.venv\Scripts\python.exe -B -m vibe_engineering.api.server --workspace .\workspace\personal-v1 --personal-kit $kit
```

打开 [工作台](http://127.0.0.1:8765/)。省略 `--personal-kit` 时可以使用项目中心和 VibeFlow，原生 CAD 编辑器与开发手册需要完整的本机包。服务只监听 127.0.0.1。

- 双击关系图中的气缸体进入 SolidCraft。在图、结构目录或表格切换 V8、T1、T2，可分别核对当前查看和总成采用。历史回看保持只读。
- 固定工作页后，跟随页可查看另一个方案。点分屏两侧切换焦点，左右位置不变。未应用的 CAE 设置在会话内保留，原生 CAD 草稿可保存后重开。
- 工作区入口为 `project.vibe`，元数据与修订记录在 `data/project.sqlite`，内容按摘要存入 `data/objects/sha256`。旧 `personal.sqlite3` 仅在初次迁移时读取，原件保留。底栏显示保存状态，发生版本冲突时先导出备份再重开。
- 从「本地存储 → 恢复为副本」选择保存点或文件。副本不接管历史作业、助手记忆和执行授权。单次会话写入上限为 1 MiB。大型原生文档和预览按摘要写入工程的 `data/cad/sha256`。有外置 CAD 文件时，「导出备份」生成可迁移的 ZIP。无外置文件时仍可使用 JSON。含旧浏览器索引的历史工程，请在原浏览器和原工作区重新导出。只导入自己信任的备份。
- 示例中的求解、质量、队列和助手回复用于演练。需要核对实机数据时，在启动命令后追加 `--modal-archive <本机归档目录>`，从「＋ → 前端盖 · 实机记录」查看 R04 / R05 原始振型、安装面、支承节点、材料和输入摘要。归档校验失败时停止展示。
- 运行真实八孔算例需要显式配置本机求解器及输入。演示队列和实机票据相互独立。历史实算证据见 [几何与网格](docs/m0-native.md)、[振型配对](docs/m0-compare.md)、[双工况](docs/fixed-conditions.md) 和 [独立参照缺口](docs/m0-reference.md)。旧版报告及其界面只用于回归与追溯。

## 自带模型实算

在启动命令后追加 `--ccx <已核验的本机 CalculiX 2.24 程序>`。打开「本机作业 → 打开 INP」，选择 [悬臂模态](examples/personal-v1/cantilever.inp) 或 [轴向拉伸](examples/personal-v1/axial.inp)，点「检查输入」。核对网格、分析类型、原文及规范化输入摘要，再点「运行」。点击「查看输出」查频率或位移和支承反力。输入采用一致单位制，样例使用 m、kg、s、N。

本批支持自包含的 C3D4、C3D8、C3D10 各向同性线弹性实体，单步模态或集中力静力。文件不超过 2 MiB，最多 12,000 节点、30,000 单元和 24 阶。此入口只接受完整 INP。几何文件需先生成网格并设置材料与边界，检查摘要不能充当分析模型。模型和票据独立于当前示例，不会改变设计采用或自动采信。输入、结果与限制见[第三批联调](docs/v1-batch3.md)。

## STEP 网格和离线验收

在启动命令后追加 `--gmsh-env <已核验的本机 gmsh-local 目录>`。从「＋ → 打开本地 STEP」选择[带孔板](examples/personal-v1/plate-hole.step)，点「导入并生成网格」。从「网格设置」调整精细度或目标边长、生成新版本。可导出 STEP 原件与网格 INP。配置 CalculiX 后，单实体还可指定材料和支承，先预检查再确认运行模态。

- [锥形盲孔](examples/personal-v1/complex-blind.step)和[锥颈法兰](examples/personal-v1/complex-flange.step)可验证自动网格。锥顶、小孔和薄壁按需调整加密策略。
- 单实体网格页点选 CAD 面或从列表选择单元侧，在「固定支承」中保存命名选集并「应用」。应用后按 XYZ 三向固定。新网格须重新选面。
- [双块压紧](examples/personal-v1/contact-stack.step)使用一次四面体。在「模型检查与接触候选 → 复核候选」分别查看主从面，核对导向及边界后设置材料和压紧力。应用后预检查，再确认运行。当前支持同尺寸、轴对齐、沿 Z 整面贴合的双体无摩擦静力。结果与复现见[第五批联调](docs/v1-batch5.md)。
- [装配接触](examples/personal-v1/assembly-rings.step)使用一次网格，建议 2.5 mm。逐对确认局部贴合面，输入材料与轴向压紧合力。[摩擦接触](examples/personal-v1/contact-stack.step)在「物理接触设置」中切换，按两步位移驱动双体。真实算例与限制见[第六批联调](docs/v1-batch6.md)。
- [曲面与多方向接触](examples/personal-v1/spatial-stack.step)在同一作业核对四个斜面和一处曲面。用一次四面体、2.5 mm，选支承及加载面，输入全局 XYZ 合力或位移。曲面两侧的离散面必须完整贴合。
- [多对摩擦接触](examples/personal-v1/multifriction-stack.step)支持 3 至 8 个轴对齐、等尺寸、沿 Z 整面相贴的矩形块。逐对设置摩擦系数和切向罚系数，在一次运行中检查各增量的黏着和滑移。
- [连接器静力](examples/personal-v1/connector-pins.step)支持一次、二次四面体。设置并启用销或无预紧螺栓后，在「模型检查与连接器」复核选区、支承和合力。单独求解连接器传力，不与面接触叠加。上述三条路径的实测工况和限制见[第七批联调](docs/v1-batch7.md)。

[第四批联调](docs/v1-batch4.md) 列出输入限制、复现命令与 Windows x64 离线包构建方式。查看[设备恢复](docs/v1-device-restore.md)与[断电试验工具](docs/v1-physical-power.md)了解源端、接收端与独立见证的分工。当前只完成同机恢复与合成试验。

## 在本机运行 R05 八孔模态

开发机可按以下示例启动独立工作区。其他环境需提供相同版本的本机程序和已核对输入。程序与输入路径仅由服务启动参数指定。不要将 `--workspace` 指向只读归档。

```powershell
$env:VE_CE_MODAL_ARCHIVE = 'E:\VibeCAE\outputs\Vibe-Engineering-CE\M0-20261219-Rztnykz9i-Rc5fj00ri-design'
$env:VE_V1_CCX = 'E:\VibeCAE\.local\CalculiX\2.24\ccx.exe'
$env:VE_V1_DECK = 'E:\VibeCAE\outputs\Vibe-Engineering-CE\M0-20261219-Rc5fj00ri\review\source\R05.inp'
.\.venv\Scripts\python.exe -B -m vibe_engineering.api.server --workspace .\workspace\modal-v1 --personal-kit $kit --modal-archive $env:VE_CE_MODAL_ARCHIVE --ccx $env:VE_V1_CCX --modal-deck $env:VE_V1_DECK
```

选择「本机作业 → 运行八孔模态」。R05 归档的输入摘要一致时，也可以在实机记录页点击「运行」。提交前会显示冻结输入摘要。通过「监控」查看票据、来源、六阶频率和日志。重送使用原请求号，主动重算产生新的票据与运行号。结果仅供查证，未自动采信。关闭工作页不会停止本机服务中的计算。

## 检查

```powershell
.\.venv\Scripts\python.exe -B -m pytest -q
npm --prefix frontend test
$env:VE_PERSONAL_KIT = $kit
.\.venv\Scripts\python.exe -B -X utf8 tests\live\v1-suite.py
```

浏览器测试使用 Playwright Chromium。先构建前端。可将 `VE_CE_MODAL_ARCHIVE` 设为本机只读模态包目录，将 `V1_SHOTS` 设为截图目录。联调脚本自动为每组用例另建临时工作区和端口。设置 `VE_V1_CCX` 时追加自带模型实算，同时设置 `VE_V1_DECK` 时再跑固定八孔，设置 `VE_V1_GMSH` 时增验 STEP 网格、任意面支承、模态和接触。设置 `VE_V1_A_STEP` 指向 R05.step 可用 A 件逐孔复验，默认使用带孔板。可用 `VE_V1_EVIDENCE` 保留实算和跨目录恢复证据，用 `VE_V1_DIST` 指定独立构建目录。缺少手册与编辑器包时跳过原型比对及原生 CAD 检查，缺少模态包时跳过实机查证。

V1 的产品入口为 `frontend/index.html` 和 `frontend/src/v1/index.js`。原合成验证、旧离线导出和历史对比使用专用测试入口 `frontend/tests/verification`。可用 `npm --prefix frontend run build:verification` 单独产出 `frontend/test-results/verification/dist`，该目录与个人版发布构建隔离。

## 代码与许可

项目使用 [AGPL-3.0-only](LICENSE)。V1 渲染模块、示例数据及样式源自用户指定的文档包，来源和改动见 [联调记录](docs/v1-integration.md)。图标保留 [Lucide 许可](frontend/public/Lucide-LICENSE.txt)。SolidCraft 由本机文档包按需加载，许可与声明随其原目录保留。用户工程和实算归档不进入前端构建。
