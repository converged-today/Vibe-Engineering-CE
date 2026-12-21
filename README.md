# Vibe Engineering · 开源个人版 V1

本地 CAD 与 CAE 工作台，当前为开发预览。产品与交互按 [个人版 V1](https://github.com/converged-today/vibe-engineering-docs/tree/personal-v1/docs/personal-v1) 实施。进入 [开发约定](AGENTS.md)、[75 项切换审查](docs/v1-audit.md) 以及 [首批联调](docs/v1-integration.md)、[第二批联调](docs/v1-batch2.md)、[第三批联调](docs/v1-batch3.md)、[第四批联调](docs/v1-batch4.md)、[第五批联调](docs/v1-batch5.md)、[第六批联调](docs/v1-batch6.md)、[第七批联调](docs/v1-batch7.md)、[第八批联调](docs/v1-batch8.md)、[第九批联调](docs/v1-batch9.md)、[第九批补强](docs/v1-batch9-supplement.md)、[第十批联调](docs/v1-batch10.md)、[第十一批联调](docs/v1-batch11.md)、[第十二批联调](docs/v1-batch12.md) 和 [第十三批联调](docs/v1-batch13.md) 查看进度。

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
- [非匹配曲面与间隙闭合](examples/personal-v1/gap-cylinder.step)用一次网格、1.5 mm。在「物理接触设置」复核主从面与离散间隙，给加载面施加三向位移，查看十个采样点的开合与传力。
- [螺栓预紧与接触](examples/personal-v1/clamp-flanges.step)用一次网格、3 mm。先启用预紧螺栓，再复核接触对和外载，同一次计算先预紧再锁定调节量施加载荷。
- [悬臂梁](examples/personal-v1/statics-beam.step)建议二次网格、5 mm。点「打开静力分析工作页」，指定材料、固定面与合力或压力。确认运行后从票据查看位移、应力、变形、截面和节点原值。设置与精度限制见[第八批联调](docs/v1-batch8.md)。
- 复验局部精度时，对上述圆柱压块选「曲面接触加密」1.21、1.01、0.87 mm，对双法兰选「螺栓圆边加密」1.8、1.7、1.6 mm。各档独立确认并运行，从「本机作业 → 查看输出 → 网格收敛对比」选择另外两档。其他步距有超限记录。
- [双杆](examples/personal-v1/statics-twins.step)建议二次网格、5 mm。在静力工作页逐体指定材料与固定面，分别检查常量重力、统一温度下的材料曲线和端面合力。参数、对照值和限制见[第九批联调](docs/v1-batch9.md)。
- [第九批补强](docs/v1-batch9-supplement.md) 复验首轮两组超限尺寸。圆柱压块选「圆柱接触分段加密」1.2、1.0、0.8 mm，双法兰选「螺栓孔壁分层加密」1.6、1.5、1.4 mm。两种新算法对几何形状有要求，其他模型需独立验证。
- [第十二批](docs/v1-batch12.md) 从「＋ → 打开本地 STEP → 打开原生模型」导入[原生拉杆](examples/personal-v1/parametric-bar.native.json)，试改 `span` 并保存设计。将设计送至网格页后可做「几何准备」。多体网格用「装配固定支承」逐实例复核。外部网格可导入[拉杆 INP](examples/personal-v1/external-bar.inp)，选 mm 保存，再打开「手动绑定」，选择 BODY 单元集、FIXED 支承和 TIP 加载面。详见第十二批的单位与算例。
- [第十三批](docs/v1-batch13.md) 在网格页点「直接编辑」，可将[带孔板](examples/personal-v1/plate-hole.step)上表面依次偏移 +3 和 −1 mm，回读后另存并加入 Flow。自由曲面装配从「复核支承映射」逐件核对。导入[混合网格](examples/personal-v1/external-dual-mixed.inp)时选 mm，在「手动绑定」中为 LEFT、RIGHT 分别指定材料，再预检和冻结。
- [第十一批](docs/v1-batch11.md) 可从「＋ → 打开本地 STEP → 打开原生端盖」修改公开 A 件筋厚并保存 R04、R05。用「使用此 STEP」进入网格。换版后可复核支承或将唯一匹配的单体静力条件带入草稿。选「复用网格」建立独立工况。第十一批的外部 C3D4 只读检查仍可独立使用。
- [第十批](docs/v1-batch10.md) 为[双法兰](examples/personal-v1/clamp-flanges.step)增加「螺栓夹紧过渡加密」。按 2.0、1.8、1.6 mm 或 1.4、1.3、1.2 mm 三档实测。手动尺寸以 m 输入，1.2 mm 填 0.0012。旧算法和旧网格保留。
- [薄肋件](examples/personal-v1/quality-sliver.step)选标准四面体、手动 0.002 m，拒绝后点「定位不合格单元」，可查内部单元 595。[小孔板](examples/personal-v1/quality-bore.step)手动 0.020 m 可查单元 648，改用 0.005、0.003、0.002 m 可生成三档网格。在工作页点「网格质量与收敛」筛选、拾取、孤立或导出问题集合。
- [方杆](examples/personal-v1/statics-bar.step)在静力工作页使用「材料库」保存个人副本、更新修订和显式选用。库更新不会替换工程条件。单体 STEP 模态可带入有密度的常量材料。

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
