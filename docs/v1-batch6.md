# 个人版 V1 第六批联调与验收

2026-12-20 按 personal-v1 `8660ff18ce56a11f8e9ebd0d5feab4fa1e3a838f` 的第 02、04、05、08–12 章和[验收矩阵](v1-audit.md)核对。Windows 本机使用 Gmsh 4.15.2、CalculiX 2.24，独立预览端口 8780。证据根目录为 `E:\VibeCAE\outputs\Vibe-Engineering-CE\Personal-V1-B6`。本次是 AC-029、031、037、046、071 分项验证，未覆盖任意复杂装配的所有接触形式。

## 工作台复现

1. 在「＋ → 导入 STEP」选择下表样件。装配用一次四面体、精细度 5、手动尺寸 0.0025 m。摩擦用一次默认网格。
2. 网格工作页选择「装配接触」或「摩擦接触」。进入「模型检查与接触候选 → 复核候选」，依次点主面和从面，在视口核实隔离的实体及高亮面，再确认每一对。面号仅对当次网格有效。
3. 线弹性材料取 E = 210000 MPa、ν = 0.3。装配施加 1000 N 压紧合力。摩擦勾选「启用库仑摩擦」与「此对使用摩擦」，取 μ = 0.1、切向罚系数 100000 N/mm³、压紧量 0.001 mm、切向位移 +0.002 mm。
4. 确认边界条件，点「应用」或按 Ctrl+Enter。改值后需重新确认。点击「预检查」只冻结，核对摘要后再点「运行」。在「本机作业 → 查看输出」逐项查阅界面传力或摩擦增量、运行号、摘要及日志。结果默认未采信。
5. 对[双孔板](../examples/personal-v1/connector-pins.step)使用默认网格，打开「连接器 → ＋ → 销连接」，选择同一孔上两体的完整圆柱面。转动、轴向平移均可选择弹簧。螺栓支持螺母或螺纹端、材料及预紧。可在对象菜单中复制、停用、启用和删除。单体接地销可用[接地样件](../examples/personal-v1/connector-ground.step)。

## 真实计算与证据

下表为工作台独立提交的计算。目录名位于 `evidence` 下，目录内有工程 ZIP、候选、冻结条件、票据、网格和该次运行的原始文件。每次实算均核对提交前无作业、真实接触输入、请求重送只返回原票据、服务重启零重发及日志归属。

| STEP 样件 | 核验点及读数 | 目录 |
| --- | --- | --- |
| [三件带孔件](../examples/personal-v1/assembly-rings.step) | 两处局部贴合，串联界面分别传递 1000 N。支反力 999.999984 N | `ce-v1-jc040_67` |
| [整体旋转件](../examples/personal-v1/assembly-tilted.step) | 绕 (2,1,0) 旋转 38° 并平移，两处各 1000 N。重启逐字节比较原始票据响应 | `ce-v1-3pkjmly5` |
| [桥式装配](../examples/personal-v1/assembly-bridge.step) | 两板夹两柱，四处贴合。每块板上两路分载 500.9973 N 与 499.0027 N | `ce-v1-moknl8gr` |
| [双斜面楔形件](../examples/personal-v1/assembly-wedges.step) | 两界面法向压紧力 1003.195 N 与 1001.799 N，各自轴向投影为 1000 N。导向承担横向力 | `ce-v1-6wvc95_q` |
| [双体库仑摩擦](../examples/personal-v1/contact-stack.step) | 全滑移，界面法向合力 1095.177 N、切向力幅值 109.5178 N，底面 Z 反力 1095.180361 N | `ce-v1-5pk4g7rh` |
| [连接器](../examples/personal-v1/connector-tilted.step) | 双孔、斜轴与接地件，一二阶网格。验证选面及设置，异轴与作用区复用拒绝，零作业 | `ce-v1-2pt1t5oq` |

- **装配。** 求解按各体独立节点、真实单元侧与三角形重叠区域建立面对面罚接触，检查传力路径、逐体受力与力矩平衡。区分串联传力与并联分载。独立计算验证 11 组实算、4 组 STEP 反例，涵盖间隙、穿透、孤立和倾覆。详见 `assembly/review.md`。
- **摩擦。** 固定下块底面，顶面先沿 −Z 压紧，再保持压紧沿 X 推移，Uy 固定。独立验证 23 组实算、115 个增量，覆盖黏着、部分滑移、全滑移和反向推移，见 `friction/review.md`。同样压紧量下，μ = 0.2 的全滑移切向力为 218.9467 N。积分点缺帧或仅完成压紧时不得当作完成。
- **连接器。** 销提供 RBE2 / RBE3 行为、刚性、自由及扭转或轴向弹簧参数。示例 2.30 N/mm 存为 2300 N/m，切换自由后不保留刚度。三维拾取不污染固定支承草稿。圆边限定为完整圆柱与端面交线，命名选集限当前网格会话。详见 `connector/review.md`。

## 限制及恢复

装配限无摩擦小变形静力、一次 C3D4、唯一支承端和加载端、平行端面、相对端面倾角不超过 15° 的平面贴合。每体施加两点侧向导向，支承约束局部 Uz。材料参数由用户显式指定，全部实体共用。实际接触图仍须通过稳定性和数值检查。一般曲面接触、任意夹具、多方向加载、大滑移和多对摩擦尚未覆盖。当前摩擦仅限同尺寸、轴对齐、沿 Z 整面贴合的两个矩形块。平衡通过不能证明局部峰值已经网格收敛。

连接器仅保存和复核设置，尚未写入求解输入。启用时，相关网格工作页禁止求解。导出网格不包含连接器。独立 INP 仅按其冻结输入运行。工程的同一网格版本只能应用一种接触工况，切换覆盖须确认。恢复仅带已应用设置，复核标记、执行授权与作业均不继承。6 份前端 ZIP 已用同版本恢复工具在独立目录接收、核对，见 `restore/ce-v1-*.xml`。恢复后重新计算仍需本机同版网格归档。本轮未做物理跨机或断电试验。

## 验收与复跑

- 完整后端回归 1613 通过，9 项因环境跳过，已用固定数值参考环境和获准的硬链接测试环境分别补验通过。见 `regression.xml`、`numeric.xml` 和 `links.xml`。最后补充的装配反例纳入本批专项测试，6 个模块测试文件共 186 项通过，见 `mechanics-final.xml`。交叉覆盖的用例不重复相加。Ruff、格式和严格 mypy 核对 72 个文件。
- Playwright 19 项通过。最终构建的 14 组浏览器联调均通过，日志见 `final-ui.log`。1440 × 900 下的 项目中心、VibeFlow、方案、表格与分屏按同一操作对照 V1 原型，最后一次截图一致。实算控件按原型 `cae.js` 及 `cae.css` 的设置编辑器、选面和候选交互核对，另测 720 px 宽度切换、草稿、Ctrl+Enter 与条件失效。新增实算面板无整页逐像素等价声明。截图见 `shots/assembly-candidates.png`、`shots/friction-settings.png`、`shots/connectors-pin.png` 与 `shots/connectors-narrow.png`。
- 预览由 `release/site` 提供，已核对部署的 JS、CSS 与 `release/dist` 一致。保留旧端口及用户工程。验收进程只使用独立测试目录及临时端口。

按 [README](../README.md) 准备运行环境，在 CE 根目录执行以下专项复验。继续运行 `tests/live/v1-suite.py` 不带脚本参数时，根据已配置的依赖扩展到其他工作流。

~~~powershell
$py = '.\.venv\Scripts\python.exe'
$env:VE_STEP_GMSH = (Resolve-Path '..\Vibe-CAE\build\gmsh-local').Path
$env:VE_V1_GMSH = $env:VE_STEP_GMSH
$env:VE_V1_CCX = (Resolve-Path '..\.local\CalculiX\2.24\ccx.exe').Path
& $py -B -X utf8 -m pytest -q -rs tests/unit/test_assembly_contact.py tests/unit/test_friction.py tests/unit/test_connector.py tests/unit/test_mechanics_jobs.py tests/unit/test_mechanics_api.py tests/unit/test_device_restore_mechanics.py
npm --prefix frontend run build
& $py -B -X utf8 tests/live/v1-suite.py v1-assembly v1-friction v1-connectors
foreach ($name in 'bridge','wedges','tilted') {
    $env:VE_V1_ASSEMBLY = $name
    & $py -B -X utf8 tests/live/v1-suite.py v1-assembly
}
$env:VE_V1_ASSEMBLY = 'rings'
~~~
