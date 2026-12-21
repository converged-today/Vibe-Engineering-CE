# 开源个人版 V1 · 第八批联调与验收

2026-12-20，CE 基线 `6a6539b`，个人版 [文档与原型](../../vibe-engineering-docs/docs/personal-v1/读我.md) `8660ff18`。三个 Codex 窗口分别负责间隙接触、预紧夹紧和静力工作页。中控集成网格、条件、求解器、作业票据、场数据和恢复，并用 Windows、Python 3.12.10、Gmsh 4.15.2、CalculiX 2.24 和 Chromium 联调。

**本批通过下列工况的功能验收。** C 组悬臂梁二次网格达到预设误差限。接触受压面积和夹紧局部峰值仍需加密复验。结果保持未采信。

[本机工作台](http://127.0.0.1:8782/) · [75 项审查](v1-audit.md) · [样件](../examples/personal-v1/) · [逐作业清单](../../outputs/Vibe-Engineering-CE/Personal-V1-B8/acceptance.json) · [证据目录](../../outputs/Vibe-Engineering-CE/Personal-V1-B8/)

## 从工作台复验

导入 STEP 并使用手动网格尺寸，精细度 5。以下面号和圆边编号只适用于对应样件的实测网格版本。改变网格后须重新核对。应用只保存已检查的条件。预检查生成冻结输入，确认运行才派发作业。

1. **非匹配曲面与间隙闭合**。用 [圆柱压块](../examples/personal-v1/gap-cylinder.step)，一次四面体，1.5 mm。进入「物理接触设置 → 非匹配曲面与间隙闭合」，复核主面 3、从面 11，固定面 5，加载面 9。材料 E = 210000 MPa、ν = 0.3。先输入全局位移 [0, 0, −0.02] mm，再独立运行 [0, 0, −0.05] mm。按票据查看[闭合历程](../../outputs/Vibe-Engineering-CE/Personal-V1-B8/shots/gap-cylinder-results.png)，对照十个采样点的接触状态、面积和合力。
2. **螺栓预紧与接触**。用 [双法兰](../examples/personal-v1/clamp-flanges.step)，一次四面体，3 mm。通过「连接器 → ＋」设置带螺母的 RBE3 螺栓，头部圆边 11:12，螺母圆边 5:6，直径 6 mm，预紧 1 kN。应用并启用，在「螺栓预紧与接触」复核接触面 3/9，固定面 2，加载面 8，实体材料同上，合力 [0, 0, 200] N。核对预紧步和外载步，再将拉力改至 1500 N 复验分离。
3. **线性静力分析**。用 [C 组悬臂梁](../examples/personal-v1/statics-beam.step)，二次四面体，5 mm。在网格页点「打开静力分析工作页」。从[系统树](../../outputs/Vibe-Engineering-CE/Personal-V1-B8/shots/statics-beam-tree.png)进入[材料设置](../../outputs/Vibe-Engineering-CE/Personal-V1-B8/shots/statics-beam-material.png)，可检索[材料库](../../outputs/Vibe-Engineering-CE/Personal-V1-B8/shots/statics-beam-library.png)。明确指定 E = 200000 MPa、ν = 0.3，固定面 1 的 XYZ，在面 2 设置[合力](../../outputs/Vibe-Engineering-CE/Personal-V1-B8/shots/statics-beam-load.png) [0, 0, −10] N。预检查确认后运行。从「本机作业 → 查看输出 → 查看结果云图」查看[变形](../../outputs/Vibe-Engineering-CE/Personal-V1-B8/shots/statics-beam-deformed.png)、[应力](../../outputs/Vibe-Engineering-CE/Personal-V1-B8/shots/statics-beam-stress.png)、[剖面](../../outputs/Vibe-Engineering-CE/Personal-V1-B8/shots/statics-beam-section.png)、节点原值和 CSV。

## 非匹配接触

参照第 03、04、05、10、12 章及 AC-029、031、034、037、046。两侧网格独立，逐对核对投影及初始离散间隙。在同一份输入内连续十个静力步，每步一个增量，不移动网格节点消除间隙。首次传力表示首次采样到正接触力。位移沿 −Z，轴套沿 +X。

| 样件 | 固定 / 加载面 | 主 / 从三角形数 | 位移模 mm | 首次传力点 | 末态接触合力 N |
| --- | --- | --- | ---: | ---: | ---: |
| 圆柱，未闭合 | 5 / 9 | 146 / 94 | 0.02 | 无 | 0 |
| 圆柱，压紧 | 5 / 9 | 146 / 94 | 0.05 | 7 | 30534.835 |
| [球面](../examples/personal-v1/gap-sphere.step) | 5 / 9 | 161 / 104 | 0.05 | 6 | 32047.193 |
| [B 样条](../examples/personal-v1/gap-freeform.step) | 6 / 12 | 146 / 94 | 0.05 | 7 | 30532.316 |
| [完整轴套](../examples/personal-v1/gap-bushing.step) | 1 / 8 | 446 / 348 | 0.138 | 7 | 35820.889 |

圆柱 CAD 径向间隙 0.04 mm，1.5 mm 网格的离散间隙为 0.03305–0.04859 mm。首次传力发生在总行程 0.030 到 0.035 mm 之间。加密至 1.2 和 1.0 mm 后，末态合力相对前一档分别变化 −10.22% 和 −1.13%，首次传力点变为 8。受压面积尚未稳定。另用两个合成解析算例对算，反例覆盖穿透、刚体失稳、截断、未收敛与力矩失衡。

[间隙专项记录](../../outputs/Vibe-Engineering-CE/Personal-V1-B8/gap/review.md)限定两个独立 C3D4 实体、单一各向同性线弹性材料、正间隙、小变形、无摩擦、整面固定与位移加载。未验证自遮挡、大滑移和任意陡峭曲面。

## 预紧与接触共同传力

参照第 04、05、10、12 章及 AC-029、031、037、046。螺栓、销和面接触共用一份 CalculiX 输入。首步施加预紧力，第二步用 `*BOUNDARY,FIXED` 锁定实际调节量，通过 `*CLOAD,OP=NEW` 切换到外载。螺栓轴力随实体变形变化。保留用户输入的 kN 显示单位，计算用 N。独立连接器静力仍拒绝预紧，切换配置后须重新复核。

| 工况 | 预紧 N | 外载 Z 分量 N | 连接器轴力合计 N | 接触合力 N |
| --- | ---: | ---: | ---: | ---: |
| 法兰 | 1000 | 200 | 1001.375 | 801.375 |
| 减小预紧 | 500 | 200 | 502.361 | 302.361 |
| 完全拉开 | 1000 | 1500 | 1500 | 0 |
| 双栓与弹簧销 | 800 + 600 | 200 | 1402.447 | 1202.447 |

[混合样件](../examples/personal-v1/clamp-bridge.step)用 3 mm 一次网格，固定面 5，加载面 20，合力 [10, −5, 200] N。两根 Ø5 mm RBE3 螺栓分别选头部 27:30、29:32 和螺母 7:13、9:15，RBE2 销选 17、34，转动自由，轴向弹簧 10000 N/mm。[实算](../../outputs/Vibe-Engineering-CE/Personal-V1-B8/shots/clamp-mixed-results.png)两栓轴力 801.3264、601.2197 N，销轴力 −0.09939 N。合计扣除接触力与轴向外载相符。

[夹紧专项记录](../../outputs/Vibe-Engineering-CE/Personal-V1-B8/clamp/review.md)另含[台肩螺钉](../examples/personal-v1/clamp-screw.step)和[双接触面](../examples/personal-v1/clamp-pads.step)。20 条专项记录中 19 条通过，1 条拒绝。整面 RBE3 拉 200 N 时，求解器报告收敛，但一个积分点压力为 −2.893784×10⁻⁵ MPa，未输出有效结果。标准圆边工况从 2.5 加密至 2.0 mm，峰值位移相差 12.77%（以细网格为分母）。局部压力、面积和峰值未证实收敛。限初始贴合的两个 C3D4 实体、平面无摩擦接触、单一材料和小变形。等效连接器不能提供实体螺纹应力。

## 静力工作页和真实场

参照第 04、05、10、11、12 章及 AC-006、028–030、034、035、037、052、053。C 组梁为 200 × 10 × 10 mm。自由端挠度取面 2 全部 37 个不同节点 Uz 的算术平均。中跨顶面取离 (100, 0, 5) mm 最近的节点 1253，坐标 (100, −0.0463905, 5) mm，读取 FRD 外推后节点平均 Sxx。

| 判据 | 参照值 | 二次 5 mm 实测 | 相对误差 | 限值 |
| --- | ---: | ---: | ---: | ---: |
| 平均挠度 mm | −0.16 | −0.15956259 | 0.273% | 1% |
| 中跨 Sxx MPa | 6 | 5.98104 | 0.316% | 2% |
| Z 反力 N，误差按三向合力平衡计算 | 10 | 9.9999977 | 0.000094% | 0.1% |
| 二次网格挠度加密 mm | 5 mm 网格 −0.15956259 | 3 mm 网格 −0.15965864 | 0.060% | 0.2% |

最大位移模 0.159676 mm，最大 Mises 12.15676 MPa，两者与上表指定的比较位置不同。**10 mm 一次网格挠度误差达 52.3%**，即使力平衡也未通过弯曲精度判据。详见[梁、压力与方杆对算](../../outputs/Vibe-Engineering-CE/Personal-V1-B8/statics/solver-review.md)。

- 梁端改为 1 MPa 正压力，X 反力 100 N。用[方杆](../examples/personal-v1/statics-bar.step)，长 1000 mm、截面 100 mm²、E = 200000 MPa、ν = 0。一次 10 mm 网格拉 10000 N，二次 10 mm 网格拉 12000 N 并叠加 20 MPa 内向压力，两者的轴向位移均为 0.5 mm、应力约 100 MPa、应变能约 2.5 J。
- 在同一二次方杆网格另开三次运行，依次施加 10000 N、5000 N、100 MPa 内向压力。末端 Ux 分别为 0.5、0.25、−0.5 mm，Sxx 约 100、50、−100 MPa。工作台及服务重启后逐节点对照原始 FRD 的三向位移、六个应力分量和重算的 Mises。故意返回另一张有效票据的场时，页面拒显。跨度小于 FRD 末位时[提示近似均匀](../../outputs/Vibe-Engineering-CE/Personal-V1-B8/shots/field-run-0.png)，探针和导出保留原值。
- 工作页支持单实体直边 C3D4/C3D10、线弹性小变形、整面 XYZ 固定、最多 64 组合力或正压力。未覆盖多材料分配、温度曲线、重力和非线性。个人材料副本、工作页新建选集和未应用表单只在当前会话保留。Mises 取自平均应力张量，剖面按子四面体线性插值，探针读取节点原值。静力云图只对应静力票据，两个接触入口按各自票据查看传力和历程。

## 联调证据与范围

- [界面专项](../../outputs/Vibe-Engineering-CE/Personal-V1-B8/statics/review.md)对照 [V1 交互原型](../../vibe-engineering-docs/docs/personal-v1/01-交互原型.html) `#cae/stress`，核对 1440 × 900 的系统树、材料设置、材料库、结果工作页及 690 × 790 窄屏结果。单独导入的 STEP 页使用实际网格与运行身份，未接入原型示例的版本试验、模板或双视口对算。公共页面同视口比较，流程、方案、工程页像素一致，表格页差 40 个像素，最大通道差 2，符合原有阈值。新增静力页采用逐项核对，未做整页像素一致性认定。
- [运行复核](../../outputs/Vibe-Engineering-CE/Personal-V1-B8/verify_run.py)从网格和条件重建 16 份输入，逐字节比对 INP。核对每次的请求号、票据、作业、运行、求解器、五份原始输出摘要和重新提取结果。16 次的最大平衡误差约 0.0314%，限值 0.1%。清单包含 13 个独立备份工况与三次共用网格的场对照。不同联调轮次分目录留存，以 [清单](../../outputs/Vibe-Engineering-CE/Personal-V1-B8/acceptance.json) 选定的运行和文件为准。
- [恢复记录](../../outputs/Vibe-Engineering-CE/Personal-V1-B8/restore/review.md)覆盖 13 份浏览器工程备份，5 份间隙、4 份夹紧、4 份静力。逐包对照清单，66 个 SHA-256 均相符。Windows 同机独立目录恢复及会话回读通过。未进行物理跨机、真实断电或迁移后重算。
- [Python 首轮](../../outputs/Vibe-Engineering-CE/Personal-V1-B8/pytest-final.xml) 2069 通过、9 跳过。[数值](../../outputs/Vibe-Engineering-CE/Personal-V1-B8/numeric.xml)、[硬链接](../../outputs/Vibe-Engineering-CE/Personal-V1-B8/links.xml)和[末轮专项](../../outputs/Vibe-Engineering-CE/Personal-V1-B8/focused.xml)补测后，按测试类路径和名称去重，共 2090 项有通过记录，与当前收集数量一致。Ruff、格式、严格类型检查、TypeScript 和生产构建通过，Vite 仍提示公共主包过大。
- [回归](../../outputs/Vibe-Engineering-CE/Personal-V1-B8/final-workbench.log)及[最终预览复验](../../outputs/Vibe-Engineering-CE/Personal-V1-B8/preview-ui.log)等分轮覆盖 21 组浏览器脚本，含此前 17 组、间隙、夹紧、静力和跨票据场核对。预览使用独立空目录，6 份部署脚本与样式的摘要同最终构建一致。先前预览与本机原工程保持独立。

## 复跑

在 CE 根目录运行，按本机位置指定 Gmsh 环境和 CalculiX。默认从同级文档库读取原型。每个浏览器脚本使用独立服务和工程目录。

~~~powershell
$py = '.\.venv\Scripts\python.exe'
$env:VE_STEP_GMSH = 'E:\VibeCAE\Vibe-CAE\build\gmsh-local'
$env:VE_V1_GMSH = $env:VE_STEP_GMSH
$env:VE_V1_CCX = 'E:\VibeCAE\.local\CalculiX\2.24\ccx.exe'
& $py -B -X utf8 -m pytest -q -rs tests/unit/test_gap.py tests/unit/test_clamp.py tests/unit/test_statics.py tests/unit/test_statics_real.py tests/unit/test_mechanics_api.py tests/unit/test_mechanics_jobs.py
npm --prefix frontend run build
& $py -B -X utf8 tests/live/v1-suite.py v1-gap v1-clamp v1-statics v1-field
~~~

三个变体变量分别为 `VE_V1_GAP`（cylinder、open、sphere、freeform、bushing）、`VE_V1_CLAMP`（flanges、reduced、separate、mixed）和 `VE_V1_STATICS`（beam、bar、pressure、mixed）。每次选一个值，重跑对应脚本。留证时将 `VE_V1_EVIDENCE` 和 `V1_SHOTS` 指向新的输出目录。
