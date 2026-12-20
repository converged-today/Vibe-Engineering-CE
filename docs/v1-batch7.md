# 开源个人版 V1 · 第七批联调记录

2026-12-20，按 [个人版 V1](../../vibe-engineering-docs/docs/personal-v1/读我.md) `8660ff18`、第 04 章、第 10 章及交互原型执行。Windows，CPython 3.12.10，Gmsh 4.15.2，CalculiX 2.24。新增三条本机静力路径。11 个浏览器实算工况均完成，最大相对平衡误差 0.000031164，验收上限 0.001。仅放行下列工况的联调，结果保持未采信。

[本机工作台](http://127.0.0.1:8781/) · [证据目录](../../outputs/Vibe-Engineering-CE/Personal-V1-B7/) · [逐作业清单](../../outputs/Vibe-Engineering-CE/Personal-V1-B7/acceptance.json) · [75 项审查](v1-audit.md)

## 在工作台复验

从 [样件目录](../examples/personal-v1/) 导入 STEP，生成四面体网格。接触样件使用一次单元、精细度 5、手动尺寸 2.5 mm。连接器样件用默认尺寸。实体材料均显式输入 E = 210000 MPa、ν = 0.3。以下面号只对列出的网格版本有效，其他网格须在视口重新核对。

1. **曲面与多方向接触**。导入 [三体叠座](../examples/personal-v1/spatial-stack.step)，在「物理接触设置」选择此项，打开「模型检查与接触候选 → 复核候选」。依次查看每对的主面和从面，确认四个斜面及一处 B 样条曲面。固定面 5，加载面 21，选合力并输入全局 XYZ 分量 [50, 25, −1000] N。切换回位移模式会清空三个分量，位移以 mm 输入，包括约束为 0 的分量。可用 [鞍座](../examples/personal-v1/spatial-saddle.step) 或 [自由曲面](../examples/personal-v1/spatial-freeform.step) 试面 5、9 和位移 [0.0001, 0.0002, −0.001] mm。
2. **多对摩擦接触**。导入 [三层叠块](../examples/personal-v1/multifriction-stack.step)。开启库仑摩擦，分别复核下对 6/11 和上对 12/17。下对 μ = 0.1、切向罚系数 100000 N/mm³，上对 μ = 0.6、80000 N/mm³。底面 5 固定，顶面 18 压紧 0.001 mm，再保持压紧沿 X 移动 0.002 mm，Uy 固定。第二组交换两对参数，第三组用原参数改推移为 −0.002 mm。三组分别提交，每组所有界面在同一份输入内求解。
3. **连接器静力**。导入 [双孔板](../examples/personal-v1/connector-pins.step)，从「连接器 → ＋」选销连接、体与体、RBE2。选择完整孔壁 7、15，转动弹簧 80 N·m/rad，轴向弹簧 10000 N/mm。应用并启用后打开「模型检查与连接器 → 复核连接器」。固定面 1、加载面 14，合力 [0, 0, 100] N。另用同一零件单独设置带螺母的螺栓，头部圆边 7:5，螺母圆边 15:11，直径 5 mm、E = 205000 MPa、ν = 0.28，不启用预紧。接地销可用 [单体样件](../examples/personal-v1/connector-ground.step)，不另加固定面。

三条路径都需复核边界条件，应用后预检查，核实冻结参数和摘要后再确认运行。可从「本机作业 → 查看输出」核对界面传力、各增量状态、连接器内力、作用区摘要及日志。确认仅对当前复核有效。调整参数、修改连接器或切换网格后，先前的冻结输入和结果保留在原票据下。

## 真实运行与交叉核验

下列目录均相对证据目录下的 `evidence/`。每组对应唯一的请求号、票据、运行号和输入摘要。目录含工程 ZIP、网格、冻结输入、原始运行文件及浏览器读回的 JSON。

| 浏览器工况 | 实测结果 | 目录 |
| --- | --- | --- |
| 三体五界面 | 四个斜面传力矢量和与第五对曲面相符。底面反力 [−49.999996, −25.000004, 999.999981] N | `ce-v1-efbs9igt` |
| [四斜面座](../examples/personal-v1/spatial-seat.step) | 同一合力，反力 [−49.999994, −24.999997, 1000.000002] N | `ce-v1-89e_v_mh` |
| [旋转座](../examples/personal-v1/spatial-seat-tilted.step) | 绕 (1, 2, 0) 旋转 33°，同步变换合力，重新划网。反力 [441.979843, −270.989928, 856.938325] N | `ce-v1-1c347riw` |
| 圆柱鞍座 | 位移控制，底面反力 [−45.8811, −21.5672, 3171.9637] N | `ce-v1-3mvbeh6e` |
| B 样条曲面 | 位移控制，底面反力 [−146.7498, −154.7210, 3363.4994] N | `ce-v1-8b11gus7` |
| 两对摩擦正推 | 下滑上黏，底面 X 反力 −147.5401 N | `ce-v1-kr4vg9aa` |
| 交换两对参数 | 下黏上滑，底面 X 反力 −147.5400 N | `ce-v1-yu4feb7e` |
| 原参数反推 | 下滑上黏，底面 X 反力 +147.5431 N | `ce-v1-n3w1j2zq` |
| 一次四面体销 | 轴力 100 N，相对轴移 0.010 mm | `ce-v1-lalgbfdy` |
| 二次四面体销 | 轴力 100 N，相对轴移 0.010 mm。核对 3324 条方程和 40 个受载中间节点 | `ce-v1-cftrc_bs` |
| 带螺母螺栓 | 轴力 100 N，轴移 0.0003478118 mm，与 14 mm 杆长的 FL/EA 相符 | `ce-v1-kwjxsnwj` |

- [曲面专项](../../outputs/Vibe-Engineering-CE/Personal-V1-B7/spatial/review.md) 归档 27 次实算。保持网格连接关系同步旋转节点及载荷，三种试件界面合力模的相对差小于 4.3×10⁻⁷。另做重新网格化、支承与加载面对调、对称分载及串联压缩参照。三体叠座在 2.5、2.0、1.7 mm 网格下的峰值位移为 0.0009823、0.0010376、0.0010829 mm，最后两档仍差约 4.19%。圆柱鞍座沿轴向的 Y 反力从 −21.57 N 变为 −6.56 N、−3.24 N，需注意曲面离散误差。
- [多对摩擦专项](../../outputs/Vibe-Engineering-CE/Personal-V1-B7/multifriction/review.md) 归档 13 组、65 个收敛增量。每对独立指定材料面定律，按实际单元侧归属读取压力、滑移与合力并复核增量平衡。串联界面传力不相加。负向推移是另一独立工况，未验循环反向。
- [连接器专项](../../outputs/Vibe-Engineering-CE/Personal-V1-B7/joint/review.md) 归档 27 组。用 `*EQUATION` 及 `SPRING1` 写入启用对象的自由度关系和弹簧。销刚度从 10000 加倍至 20000 N/mm，100 N 下轴移从 0.010 减到 0.005 mm。RBE2 销与 RBE3 螺栓并联分别承担 4.405712 与 95.59429 N，释放销轴向和转动后约为 0 与 100 N。另验接地、螺钉、斜轴、反向、扭转和二阶单元。以上专项与浏览器有重合，不累计为独立样件。

## 能力边界

| 路径 | 当前支持 | 明确限制 |
| --- | --- | --- |
| 曲面与多方向 | 小变形无摩擦静力，C3D4，平面可局部搭接，曲面两侧离散三角片须完整贴合。不同接触法向可共存，全局 XYZ 指定一个加载面的合力或位移，另一个体固定一面 | 未覆盖非匹配曲面、初始间隙闭合、任意多组独立载荷、大滑移或二阶接触。拒绝已识别的自由机构、初始穿透、点线接触和孤立体。不自动加导向或绑定。局部压力、接触面积和峰值位移尚无网格收敛结论 |
| 多对摩擦 | 3 至 8 个同尺寸、轴对齐、沿 Z 整面相贴的矩形块，一次四面体，沿 X 小位移单向推移 | 未覆盖一般曲面摩擦、不同截面堆叠或任意装配摩擦网络 |
| 连接器 | 1 至 32 个连接器，RBE2 或 RBE3，C3D4 或直边 C3D10，小变形线性静力。销支持轴向及转动自由、刚性或弹簧。螺栓用六分量等效刚度 | 仅适用初始及变形后均可核实分离的实体。每根销只接地或跨两体。RBE3 每个连接器最多 480 个两端节点。预紧、同时施加面接触、孔壁局部承压及螺纹应力均未验收 |

## 工作台与工程数据

- 配置本机 Gmsh 和 CalculiX 后，`X-VE-Mechanics-V2` 开启 `spatial`、`multifriction` 和 `joint`。检查候选、应用前校验、冻结输入、确认派发分开执行。缺少复核、条件冲突、选区失效等情况不得派发。启用连接器时，其他入口阻断，避免遗漏连接器继续计算。
- 三组浏览器脚本核对同号重送、服务重启、原作业和日志回读，未增加求解。连接器先冻结 A 并取消，再修改参数重新冻结 B，核对 A 内容保留且仅 B 运行。最终代码逐份重建 11 个输入并重读 55 个原始输出，提取结果与原票据完全相同。复核工具见 [verify_run.py](../../outputs/Vibe-Engineering-CE/Personal-V1-B7/verify_run.py)。
- 已对本表 11 份工程包逐份执行同机恢复检查，验证源文件、网格、拓扑及求解设置。恢复不沿用确认，也不新建作业。另有[跨目录迁移记录](../../outputs/Vibe-Engineering-CE/Personal-V1-B7/restore/review.md)，含开发期与旧路径共 14 个包，两组有重复。跨物理设备、真实断电和完整作业归档迁移均未在本批验收。
- 对照原型 `cae.js` 及 `cae.css` 使用既有设置编辑器、主从面复核、视口高亮、应用及取消交互。1440 × 900 下 VibeFlow、方案、项目中心及分屏与基准相同，表格有 40 个像素不同，最大通道差 2，在既有测试容差内。新增实算控件按操作链核验，未做整页逐像素等价认定。可查看[曲面候选](../../outputs/Vibe-Engineering-CE/Personal-V1-B7/shots/spatial-stack-candidates.png)、[摩擦设置](../../outputs/Vibe-Engineering-CE/Personal-V1-B7/shots/multifriction-stack-settings.png)和[销连接输出](../../outputs/Vibe-Engineering-CE/Personal-V1-B7/shots/joint-results.png)。

## 回归与复跑

- 后端 [全量回归](../../outputs/Vibe-Engineering-CE/Personal-V1-B7/pytest-release.xml) 1842 通过、9 项因环境跳过。按测试标识逐条核对，7 项在[固定数值环境](../../outputs/Vibe-Engineering-CE/Personal-V1-B7/numeric.xml)通过，2 项在[支持硬链接的环境](../../outputs/Vibe-Engineering-CE/Personal-V1-B7/links.xml)通过。[本批专项](../../outputs/Vibe-Engineering-CE/Personal-V1-B7/coupled-final.xml) 258 项全部通过，与全量有重合。Ruff 检查、格式检查和严格 mypy 通过 87 个文件。
- TypeScript 与 Vite 构建、Playwright 19 项、[主流程 17 组](../../outputs/Vibe-Engineering-CE/Personal-V1-B7/final-ui.log)及 8 个附加工况通过。主流程已含三组新样件。新增工况日志见同层 `final-*.log`。预览使用独立 `work` 和 `release/site`，已比对部署的 JS、CSS 摘要。原有端口和用户工程不变。

按 [README](../README.md) 在 CE 根目录的新 PowerShell 会话中准备本机依赖。以下命令复跑专项和表内 11 组浏览器实算。需要保留证据时，将 `VE_V1_EVIDENCE` 和 `V1_SHOTS` 设为新的独立目录。

~~~powershell
$py = '.\.venv\Scripts\python.exe'
$env:VE_STEP_GMSH = (Resolve-Path '..\Vibe-CAE\build\gmsh-local').Path
$env:VE_V1_GMSH = $env:VE_STEP_GMSH
$env:VE_V1_CCX = (Resolve-Path '..\.local\CalculiX\2.24\ccx.exe').Path
& $py -B -X utf8 -m pytest -q -rs tests/unit/test_spatial.py tests/unit/test_multifriction.py tests/unit/test_joint.py tests/unit/test_mechanics_api.py tests/unit/test_mechanics_jobs.py tests/unit/test_device_restore_settings.py
npm --prefix frontend run build
foreach ($name in 'saddle','freeform','seat','seat-tilted','stack') {
    $env:VE_V1_SPATIAL = $name
    & $py -B -X utf8 tests/live/v1-suite.py v1-spatial
    if ($LASTEXITCODE) { throw "spatial $name" }
}
foreach ($name in 'stack','swap','reverse') {
    $env:VE_V1_MULTI = $name
    & $py -B -X utf8 tests/live/v1-suite.py v1-multifriction
    if ($LASTEXITCODE) { throw "multifriction $name" }
}
foreach ($name in 'pin','pin2','bolt') {
    $env:VE_V1_JOINT = $name
    & $py -B -X utf8 tests/live/v1-suite.py v1-joint
    if ($LASTEXITCODE) { throw "joint $name" }
}
$env:VE_V1_SPATIAL = 'saddle'
$env:VE_V1_MULTI = 'stack'
$env:VE_V1_JOINT = 'pin'
~~~
