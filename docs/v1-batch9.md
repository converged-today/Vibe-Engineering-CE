# 开源个人版 V1 · 第九批联调与验收

2026-12-20。CE `6a6539b` 加第八批工作区，产品基线为 [个人版 V1](../../vibe-engineering-docs/docs/personal-v1/读我.md) `personal-v1 / 8660ff18`。三个窗口分别负责曲面接触、夹紧位移、静力材料与载荷。中控负责接口、网格版本、作业回读、跨运行比较和验收。按第 01、02、04、05、08–12 章与验收矩阵复核。

**三条流程已在工作台跑通。两组局部精度只在下列网格范围内达到研发判据。** 两组推荐尺寸都来自补测，保留未达标的步距。相邻网格变化率不能给出相对连续解的绝对误差。运行均未采信，整项工程放行数维持 0。

[本机工作台](http://127.0.0.1:8783/) · [75 项审查](v1-audit.md) · [逐作业清单](../../outputs/Vibe-Engineering-CE/Personal-V1-B9/acceptance.json) · [本机证据](../../outputs/Vibe-Engineering-CE/Personal-V1-B9/)

## 如何复验网格对比

导入下列 STEP。选手动尺寸、精细度 5、一次四面体，显式选择对应加密方法。每档都重新核实面、圆边、支承和载荷，应用后预检查，核对冻结输入并确认运行。编号仅对应各样件本次实测版本。不要将一版的面号用作其他模型的默认值。

在「本机作业 → 查看输出 → 网格收敛对比」中点「查看本次精度」检查原值与位置。选择另外两次运行，点「三档对比」，展开「运行来源与测量位置」，可导出 JSON。只读已完成的本机作业，不重派。无需为比较而重新求解。

[后端](../backend/vibe_engineering/solver/convergence.py) 从原输出重建指标。比较时核对 STEP 摘要、网格算法与选项、求解器、同一生效工况、主从面及区域，按目标尺寸由粗到细排序。拒绝重复运行、重复网格及单元数未递增的序列。每对列出绝对差和相对细网格的变化率。近零分母不作相对达标判定。两次相邻变化均须达限。判据为本轮研发复核所用，不代表 V1 对任意模型的精度承诺。

## A　非匹配圆柱面

[圆柱压块](../examples/personal-v1/gap-cylinder.step) 选「曲面接触加密」。双体四边圆柱面沿周向按目标 h/6 独立分段，母线按 h 分段。保留非匹配网格与初始 0.04 mm 径向间隙。该策略要求两条圆弧和两条直母线，不能用于任意自由曲面。

在「物理接触设置 → 非匹配曲面与间隙闭合」核对主面 3、从面 11，固定面 5，加载面 9，E = 210000 MPa，ν = 0.3。外加位移 [0, 0, −0.05] mm，无摩擦，十个采样步。末步受压面积与接触合力取自 DAT 的 CF。局部区域取未变形从面投影中央一半宽和一半高，本件为 X ∈ [−2.5, 2.5] mm、Y ∈ [−2, 2] mm。CSTR 仅标明单元侧，故取完整落在区域内的三角形上原始积分点压力最大值，另列全从面原始峰值，不平滑、不裁峰。

| 尺寸 mm | 受压面积 mm² | 中央峰压 MPa | 全从面峰压 MPa | 合力 N | 首次传力步 |
|---:|---:|---:|---:|---:|---:|
| 1.21 | 80.23296 | 339.6408 | 687.7178 | 25893.43 | 8 |
| 1.01 | 80.23599 | 327.8924 | 742.7656 | 25736.27 | 8 |
| 0.87 | 80.24127 | 330.9267 | 714.7508 | 25560.94 | 8 |
| 相邻变化上限 | 5% | 10% | 10% | 3% | 相同 |

[工作台三档表](../../outputs/Vibe-Engineering-CE/Personal-V1-B9/shots/gap-series-compare.png) 中央峰压变化 3.583% 和 0.917%，受压面积变化最大 0.00659%。按接触投影宽度每毫米约 5、6、7 段选取三档，[专项验证](../../outputs/Vibe-Engineering-CE/Personal-V1-B9/gap/review.md) 追加约 8 段的 0.76 mm 也通过。普通网格 1.5、1.2、1.0 mm 的面积变化曾达 48.75% 和 13.31%。加密后仍有[反例](../../outputs/Vibe-Engineering-CE/Personal-V1-B9/wide/gap-series-compare.png)，1.0 → 0.8 mm 中央及全从面峰压分别变化 13.05% 和 13.33%。普通 0.55 mm 的负压异常被拒绝。0.76 mm 首次超出干涉检查预算，去除重复候选检查后按原预算重新提交，旧记录保留。

## B　螺栓夹紧

[双法兰](../examples/personal-v1/clamp-flanges.step) 选「螺栓圆边加密」。完整内孔圆边目标尺寸 h/3，按偶数段离散并向外过渡。实体材料同 A。在「连接器」中核对带螺母的 Ø6 mm RBE3 螺栓，头部圆边 11:12，螺母圆边 5:6，杆 E = 205 GPa，ν = 0.28，预紧 1 kN。启用后在「螺栓预紧与接触」核对接触面 3/9、固定面 2、加载面 8。第一步预紧，第二步锁定调节量并施加 [0, 0, 200] N。

末步分别找全域和头部圆边的原始位移模最大值。最大值位置会移动，另对比头部圆边固定方位在同一坐标系下的三向位移。本件每档均命中 (3.2, 0, 9) mm 的实际节点。定点向量变化为两档向量差的模除以细档向量模。

| 尺寸 mm | 头部圆边节点 | 全域与头部峰值 μm | 定点模 μm | 相邻定点向量变化 | 普通网格同档变化 |
|---:|---:|---:|---:|---:|---:|
| 1.8 | 34 | 1.354820 | 1.354820 | — | — |
| 1.7 | 36 | 1.382117 | 1.353673 | 0.5328% | 22.6093% |
| 1.6 | 38 | 1.402237 | 1.391384 | 3.9859% | 11.9780% |

[工作台三档表](../../outputs/Vibe-Engineering-CE/Personal-V1-B9/shots/clamp-series-compare.png) 的原始峰值变化 1.9750% 和 1.4349%。全域峰值、头部峰值、定点模与向量变化上限为 5%，轴力与接触力为 1%，面积为 5%，两步平衡误差均须 ≤ 0.1%。三分量另列诊断。普通网格三档的圆边均只有 18 个节点。[专项对照](../../outputs/Vibe-Engineering-CE/Personal-V1-B9/clamp/review.md) 延伸到 1.5 mm 仍通过，但 1.5 → 1.4 mm 定点模和向量变化达 5.2962% 和 6.5198%。1.3、1.2 mm 分别超出单元和节点预算，未派发。

## C　多实体材料、温度曲线与重力

导入[双杆](../examples/personal-v1/statics-twins.step)，手动 5 mm 二次四面体，共 3678 节点、1588 单元。两根分离方杆长 200 mm，截面 10 × 10 mm²。点「打开静力分析工作页」，从[设置树](../../outputs/Vibe-Engineering-CE/Personal-V1-B9/shots/materials-tree.png)逐体指定材料，固定面 1 和 7 的 XYZ。按以下顺序独立冻结和运行两次。

1. **仅重力**。A、B 弹性模量分别为 200000、100000 MPa，ν 均为 0，密度分别为 7800、2500 kg/m³。清空面载荷，在物理模型设置[常量重力](../../outputs/Vibe-Engineering-CE/Personal-V1-B9/shots/materials-gravity.png) −10 m/s²，方向 [−2, 0, 0]。归一化后实际加速度沿 +X，各体重力 1.56、0.50 N。冻结时复核方向和逐体合力。
2. **温度曲线拉伸**。停用重力，保持 A 不变。为 B 编辑[材料曲线](../../outputs/Vibe-Engineering-CE/Personal-V1-B9/shots/materials-curve.png)，0 和 100 °C 的弹性模量分别为 120000 和 80000 MPa，密度分别为 3000 和 2000 kg/m³，ν 均为 0。统一温度 50 °C，插值后为 100000 MPa、2500 kg/m³。选面 2、8，整组施加 [2000, 0, 0] N，按等面积各分 1000 N。

| 工况 | A 端平均 Ux mm | B 端平均 Ux mm | 总支反力 X 方向 N |
|---|---:|---:|---:|
| 仅重力 | 0.0000078 | 0.0000050 | −2.060000007 |
| 50 °C 拉伸 | 0.010000 | 0.020000 | −1999.99998 |

每体自由端各 37 个节点取算术平均。轴向均布体力总值 W 时端位移为 WL/(2EA)，端面力 P 时为 PL/(EA)。两组均符合解析值。两次运行的材料、重力和结果隔离，重启后按原票据读回[材料及载荷](../../outputs/Vibe-Engineering-CE/Personal-V1-B9/shots/materials-history-restart-1.png)、[重力位移](../../outputs/Vibe-Engineering-CE/Personal-V1-B9/shots/materials-field-restart-0.png)和[拉伸位移](../../outputs/Vibe-Engineering-CE/Personal-V1-B9/shots/materials-field-restart-1.png)。[工作页专项](../../outputs/Vibe-Engineering-CE/Personal-V1-B9/materials/review.md) 含应力、能量、原值及窄窗对照。[求解专项](../../outputs/Vibe-Engineering-CE/Personal-V1-B9/solver/review.md) 另验一次与二次网格、倾斜重力及叠加压力。

- 支持分离且各自固定的线性静力实体。逐体核对材料和支承，不能排除贴合、穿透或载荷下接触时阻断。密度在启用重力时必填。曲线温度严格递增，计算温度必须位于所有生效曲线范围内。缺材料、缺密度、温度越界和错配回执均阻断。旧版单体常量输入保持兼容。
- 统一温度仅用于物性插值，不计算热应变和空间温度场。重力限常量。个人材料库副本仅在会话内，已应用的条件随网格版本保存。材料包最后保存的是拉伸工况，重力记录保留在第一张票据中。

## 证据与复现

Windows、Python 3.12.10、Gmsh 4.15.2、CalculiX 2.24、Chromium。按 [README](../README.md) 准备依赖。在仓库根目录新开 PowerShell，用独立目录保存本次复验产物。

```powershell
$run = Join-Path $env:TEMP ("ve-v1-b9-" + [guid]::NewGuid())
$env:VE_V1_GMSH = 'E:\VibeCAE\Vibe-CAE\build\gmsh-local'
$env:VE_STEP_GMSH = $env:VE_V1_GMSH
$env:VE_V1_CCX = 'E:\VibeCAE\.local\CalculiX\2.24\ccx.exe'
$env:VE_V1_EVIDENCE = Join-Path $run 'evidence'
$env:V1_SHOTS = Join-Path $run 'shots'
$env:VE_V1_DIST = Join-Path $run 'preview'
New-Item -ItemType Directory -Path $env:V1_SHOTS -Force | Out-Null
npm --prefix frontend run build -- --outDir $env:VE_V1_DIST
.\.venv\Scripts\python.exe -B -X utf8 tests\live\v1-suite.py v1-gap-series v1-clamp-series v1-materials
```

[浏览器用例](../tests/live/v1-closure.cjs) 在默认样件和尺寸下重算每项变化率，独立用三分量核对位移模和向量差。可另开目录设置 `VE_V1_GAP_SIZES='1.2,1.0,0.8'` 或 `VE_V1_CLAMP_SIZES='1.6,1.5,1.4'` 验证其他步距。定制尺寸允许记录不稳定结果，脚本退出成功不能代替阅读表格结论。

- [逐作业核验](../../outputs/Vibe-Engineering-CE/Personal-V1-B9/verify.log) 覆盖 11 次独立运行及 55 份原始输出，核对输入、求解器、票据、场和三份收敛表。推荐两组与原导出一致。反例归档早于补充测量位置说明，按最终代码重读后数值、区域和判定一致。原始反例和导出未改写。
- 在新目录额外完成[圆柱](../../outputs/Vibe-Engineering-CE/Personal-V1-B9/control-gap.log)和[夹紧](../../outputs/Vibe-Engineering-CE/Personal-V1-B9/control-clamp.log)各三次求解及重启回读。[重复性核对](../../outputs/Vibe-Engineering-CE/Personal-V1-B9/control.json)显示，原始与复跑的 5 行和 11 行指标分别完全一致。圆柱三份输入逐字节相同。夹紧每次重新建立连接器，输入标识不同，仅标题、节点集声明与输出引用中的同一标识变化，其他内容逐字节相同。
- [同机恢复](../../outputs/Vibe-Engineering-CE/Personal-V1-B9/restore/review.md) 复验四份 ZIP 中的 11 个网格版本，10 个有已应用工况，1 个保留未设置状态。无授权、确认或票据残留。未作跨物理设备或真实断电验收。
- [全量 Python](../../outputs/Vibe-Engineering-CE/Personal-V1-B9/final.xml) 2259 通过，9 项环境跳过。用[参考环境](../../outputs/Vibe-Engineering-CE/Personal-V1-B9/numeric.xml)和[硬链接测试](../../outputs/Vibe-Engineering-CE/Personal-V1-B9/links.xml)补齐，再做[专项复验](../../outputs/Vibe-Engineering-CE/Personal-V1-B9/focused.xml) 373 项，含后增 2 项。按类路径及用例名[去重](../../outputs/Vibe-Engineering-CE/Personal-V1-B9/test-totals.json)共 2270 项通过，与最终收集数一致。开发中途两项新旧网格身份不一致的失败在同版重跑后消除。
- [Playwright](../../outputs/Vibe-Engineering-CE/Personal-V1-B9/playwright-final.log) 含模态归档 19 项全部通过。[前序场景](../../outputs/Vibe-Engineering-CE/Personal-V1-B9/previous.log)、[静力与历史](../../outputs/Vibe-Engineering-CE/Personal-V1-B9/preview-statics.log)、[圆柱三档](../../outputs/Vibe-Engineering-CE/Personal-V1-B9/preview-gap.log)及[夹紧三档](../../outputs/Vibe-Engineering-CE/Personal-V1-B9/preview-clamp.log)共覆盖 24 组独立脚本。1440 × 900 的 VibeFlow、方案、表格、项目中心及分屏五处与 V1 原型截图一致。新增工作页按交互、状态、截图和实际结果核验，未作全界面逐像素证明。
- Ruff、格式检查、严格类型检查、TypeScript 和[生产构建](../../outputs/Vibe-Engineering-CE/Personal-V1-B9/release/rebuild.log)通过。两次构建的 10 个产物逐字节相同。Vite 仍提示公共主包偏大，压缩前约 5.48 MB。工作台在 8783 独立运行，部署的六份脚本和样式摘要与验收构建一致。保留旧预览、原工程和上游 V1 文档。
