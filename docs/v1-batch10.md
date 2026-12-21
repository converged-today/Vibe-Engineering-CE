# 第十批 · 螺栓夹紧加密与问题单元定位

**AC-034 在下列样件和工况上通过。** 双法兰两组原反例均满足原门限。小孔板同件完成三档加密、真实静力求解与一次质量拒绝，重启后回读三份原票据。AC-031、AC-071 仍为局部验证。未将试算自动采信为工程结论。

依据为[个人版 V1](../../vibe-engineering-docs/docs/personal-v1/读我.md) `8660ff18`，第 02、04、08–12 章及[产品验收矩阵](../../vibe-engineering-docs/docs/personal-v1/附表/产品验收矩阵.csv)。对应[交互原型](../../vibe-engineering-docs/docs/personal-v1/01-交互原型.html)、[界面核对](../../vibe-engineering-docs/docs/personal-v1/05-界面核对.html)与[网格质量与收敛入口](../../vibe-engineering-docs/docs/personal-v1/原型源码/cae.js#L3634)。CE 基于 `6a6539b` 及本地第八、九批工作树。Gmsh 4.15.2，CalculiX 2.24。

## A · 双法兰两组三档

在「打开本地 STEP」选择[双法兰](../examples/personal-v1/clamp-flanges.step)和「螺栓夹紧过渡加密」。使用一次四面体，手动尺寸以 m 输入，精细度保留 5。1.2 mm 填 0.0012。每档重新检查、应用、预检、确认。打开「本机作业 → 查看输出 → 网格收敛对比」核对同组的另外两份原票据。保留原算法和版本，禁止跨算法混比。

[过渡加密](../backend/vibe_engineering/solver/clamp_balanced.py)沿孔口与夹紧面优先布层，向外环与板厚方向过渡。先核对两件合计的 12,000 节点和 30,000 单元预算，再生成两体独立网格。手动尺寸控制重点区域，局部对角边可更长。`clamp-balanced` 使用独立的 `step-v6-clamp-balanced` 身份。只支持每件带完整同轴圆边和单级凸台的双环形法兰。夹紧预检再核对两件对中、间隙和穿透。[预算及几何边界](../../outputs/Vibe-Engineering-CE/Personal-V1-B10/fixtures/balance/review.md)中 1.17 mm 为 29,952 单元，1.15 mm 超限拒绝。

工况沿用[第九批补强](v1-batch9-supplement.md)。实体 E 为 210 GPa、泊松比 0.3，Ø6 mm 带螺母 RBE3 螺栓，固定面 2、外载面 8、接触面 3/9，头部边 11:12、螺母边 5:6。先预紧 1,000 N，锁定调节量后沿 +Z 加载 200 N。外载步对照全域、头部圆边和 (3.2, 0, 9) mm 的原始节点向量。面号只适用于该样件。

| 目标尺寸 mm | 节点 | C3D4 | 最小 minSICN | 峰值位移 mm | 接触面积 mm² |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 2.0 | 3,360 | 14,784 | 0.565673 | 0.00130388 | 202.9384 |
| 1.8 | 3,840 | 16,896 | 0.510313 | 0.00133898 | 195.4528 |
| 1.6 | 4,320 | 19,008 | 0.455842 | 0.00137341 | 188.9769 |
| 1.4 | 5,200 | 23,040 | 0.403131 | 0.00140788 | 187.2578 |
| 1.3 | 5,720 | 25,344 | 0.370685 | 0.00142436 | 189.6618 |
| 1.2 | 6,240 | 27,648 | 0.340210 | 0.00144013 | 187.6363 |

相邻差除以后档绝对值，向量用三分量差的范数除以后档范数。全域峰值、头部峰值、定点模长及向量变化各 ≤ 5%，预紧螺栓外载步轴力与接触力变化各 ≤ 1%，接触面积变化 ≤ 5%，两步平衡误差各 ≤ 0.1%。单独分量供回看，未用近零横向分量的相对变化代替向量差。

| 同组三档 mm | 全域峰值变化 | 定点向量变化 | 面积变化 | 证据 |
| --- | --- | --- | --- | --- |
| 2.0 → 1.8 → 1.6 | 2.6212%、2.5071% | 2.6325%、2.5124% | 3.8299%、3.4268% | [原表](../../outputs/Vibe-Engineering-CE/Personal-V1-B10/control-broad/evidence/ce-v1-vpgsm8g3/clamp-balanced-series-report.json) · [界面](../../outputs/Vibe-Engineering-CE/Personal-V1-B10/control-broad/shots/clamp-balanced-series-compare.png) |
| 1.4 → 1.3 → 1.2 | 1.1569%、1.0949% | 1.1584%、1.0958% | 1.2675%、1.0795% | [原表](../../outputs/Vibe-Engineering-CE/Personal-V1-B10/control-fine/evidence/ce-v1-1q_44c68/clamp-fine-series-report.json) · [界面](../../outputs/Vibe-Engineering-CE/Personal-V1-B10/control-fine/shots/clamp-fine-series-compare.png) |

2.0 → 1.8 mm 原向量和面积变化分别为 6.3849%、6.6635%。旧算法 1.3、1.2 mm 预计 35,376、46,080 单元。[专项记录](../../outputs/Vibe-Engineering-CE/Personal-V1-B10/clamp/review.md)含中间档、实际载荷区域与原始读数。中控在两套独立工作区各跑六档，[逐票重读](../../outputs/Vibe-Engineering-CE/Personal-V1-B10/verify_control.py) 12 次运行、60 份原始输出和 4 份导出表。各自输入摘要完全匹配各自票据。跨工程原始 INP 的标题及两处同名节点集引用含独立生成的标识，限定只替换这三处后输入逐字节相同，比较表指标逐行一致。[复核清单](../../outputs/Vibe-Engineering-CE/Personal-V1-B10/control.json)保留两种摘要。

## B · 同件拒绝、修正与实算

[小孔板](../examples/personal-v1/quality-bore.step)沿用[第五批 40 × 20 × 3 mm 板](../../outputs/Vibe-Engineering-CE/Personal-V1-B10/fixtures/bore.md)，通孔半径 0.05 mm。仓内副本仅规范行尾，三档和失败尝试均核对此副本原始摘要。选择标准四面体、一次、精细度 5，先算 5 mm。再从本版「网格设置」改成 20 mm，三次尝试均失败。点击「定位不合格单元」，在第三次划分的 669 个单元中筛出 189 个，[定位 648 号](../../outputs/Vibe-Engineering-CE/Personal-V1-B10/bore/shots/quality-bore-648.png)，核对[导出集合](../../outputs/Vibe-Engineering-CE/Personal-V1-B10/bore/evidence/ce-v1-ck6j8w1m/problem.json)。返回设置后保留 0.020 m。取消后原版本与工况不变，磁盘仍只有一个网格，作业仍只有一次。

继续改为 3、2 mm，每档使用相同的局部曲率策略。实体 E 为 200 GPa、泊松比 0.3。固定 x = 0 面，向 x = 40 mm 面施加 +X 方向 600 N 合力，两端各 60 mm²。按几何坐标 (40, 0, 3) mm 唯一定位，核对原始 FRD 摘要并读取 Ux。

| mm | 单元 | 最低质量单元 | minSICN | Ux / mm | 相邻变化 |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 5 | 1,643 | 132 | 0.0257155 | 0.00197458 | — |
| 3 | 3,560 | 2,924 | 0.0372519 | 0.00197951 | 0.2491% |
| 2 | 6,797 | 6,726 | 0.0537995 | 0.00198069 | 0.0596% |

[同件三档读数和工况](../../outputs/Vibe-Engineering-CE/Personal-V1-B10/bore/evidence/ce-v1-ck6j8w1m/quality-bore.json)由实机脚本生成，重启逐票重读。[工程包](../../outputs/Vibe-Engineering-CE/Personal-V1-B10/bore/evidence/ce-v1-ck6j8w1m/quality-bore.zip)保留三版可用网格。此处的定点位移稳定性不能说明孔边峰值应力已经收敛。

## C · 工作页与只读定位

原型提供质量摘要与三档核验。工作台沿用同名弹窗、对象选择、视图工具条和网格工作页，按第 04 章补足真实单元拾取。真实求解比较仍在作业结果中。进入「网格质量与收敛」，通过分布、问题分组、编号或直接拾取选择，点「定位」看共角点邻域，点「孤立显示」单独核对节点。预警默认 minSICN < 0.1，可调。拒绝条件为 minSICN < 0.01 或非正雅可比，其余原有检查仍执行。

- [薄肋件](../examples/personal-v1/quality-sliver.step)手动 2 mm，一次和二次最后一次尝试均为 1,594 单元，18 个不合格、7 个预警。[595 号](../../outputs/Vibe-Engineering-CE/Personal-V1-B10/shots/quality-rejected.png)四面均有邻居。[导出](../../outputs/Vibe-Engineering-CE/Personal-V1-B10/evidence/ce-v1-b1vl4v6n/source/failed.json)不含可发布网格身份。改变文件或参数即清除旧诊断。仅在有完整失败划分可核验时提供定位，预算超限本身不会产生可定位单元。
- [锥形盲孔](../examples/personal-v1/complex-blind.step)手动 2 mm，两阶均为 3,411 单元、41 个预警。定位[内部 3275 号](../../outputs/Vibe-Engineering-CE/Personal-V1-B10/shots/quality-focus1.png)，将预警改为 0.21，查找并[孤立 779 号](../../outputs/Vibe-Engineering-CE/Personal-V1-B10/shots/quality-internal2.png)。验证四角及六个二阶边中点。[独立射线检查](../../outputs/Vibe-Engineering-CE/Personal-V1-B10/control-view/result.json)五个实际网格均与画布命中一致，最大为 29,760 单元。
- 双法兰 1.6 mm 的[生成原号 4503 与重算 4335](../../outputs/Vibe-Engineering-CE/Personal-V1-B10/control-broad/shots/clamp-balanced-series-quality-tie.png)仅差约 5.10 × 10⁻¹⁴。近似并列时均可定位。坐标舍入不修改原网格。
- 已发布网格核对 STEP、INP、拓扑摘要、节点与单元连接。只在原目录缺失时允许按本工作区文件重建。诊断和相机状态不写回工程。旧包缺失面拓扑时不开放此入口。仅覆盖 CE 的 C3D4 与直边 C3D10。见[逐单元算法](../../outputs/Vibe-Engineering-CE/Personal-V1-B10/quality/review.md)、[只读接口](../../outputs/Vibe-Engineering-CE/Personal-V1-B10/quality-api/review.md)、[独立视口](../../outputs/Vibe-Engineering-CE/Personal-V1-B10/view/review.md)及[原生 Gmsh 对照](../../outputs/Vibe-Engineering-CE/Personal-V1-B10/fixtures/review.md)。
- [同机恢复](../../outputs/Vibe-Engineering-CE/Personal-V1-B10/restore/review.md)核对三包 8 版与 10 份篡改反例。在空工作区通过产品导入[盲孔工程包](../../outputs/Vibe-Engineering-CE/Personal-V1-B10/evidence/ce-v1-b1vl4v6n/source/quality.zip)，重读集合与节点一致，未创建原始网格目录，未重算。跨物理设备和现场断电仍待外部条件具备。

## 复现与回归

在 CE 根目录，按 [README](../README.md) 配置开发依赖。下列命令使用已核验的本机环境。联调脚本会分配独立目录和端口，需设置 `VE_V1_EVIDENCE` 及 `V1_SHOTS` 到新的证据目录以保留文件。

```powershell
$env:VE_V1_GMSH = 'E:\VibeCAE\Vibe-CAE\build\gmsh-local'
$env:VE_STEP_GMSH = $env:VE_V1_GMSH
$env:VE_V1_CCX = 'E:\VibeCAE\.local\CalculiX\2.24\ccx.exe'
$env:VE_V1_EVIDENCE = Join-Path $env:TEMP ("ce-b10-" + [guid]::NewGuid())
$env:V1_SHOTS = Join-Path $env:VE_V1_EVIDENCE 'shots'
$env:VE_V1_DIST = Join-Path $env:VE_V1_EVIDENCE 'dist'
npm --prefix frontend run build -- --outDir $env:VE_V1_DIST
.\.venv\Scripts\python.exe -B -X utf8 tests\live\v1-suite.py v1-clamp-balanced-series v1-clamp-fine-series v1-mesh-quality v1-quality-bore
```

[构建](../../outputs/Vibe-Engineering-CE/Personal-V1-B10/build-final.log)、[原型回归和诊断](../../outputs/Vibe-Engineering-CE/Personal-V1-B10/final.log)、[小孔板](../../outputs/Vibe-Engineering-CE/Personal-V1-B10/bore.log)、[前序实算](../../outputs/Vibe-Engineering-CE/Personal-V1-B10/legacy.log)、[原分层与分段加密](../../outputs/Vibe-Engineering-CE/Personal-V1-B10/graded.log)和 [Playwright 19 项](../../outputs/Vibe-Engineering-CE/Personal-V1-B10/playwright.log)通过。流程、方案、项目中心和 1440 × 900 分屏与原型截图一致。表格有 40 个像素不同，最大通道差为 2。新增的真实诊断视图以交互、几何命中和数据核验，不计入原型逐像素相同的页面。

[主回归](../../outputs/Vibe-Engineering-CE/Personal-V1-B10/regression.log) 2,462 通过、10 跳过。结合[硬链接](../../outputs/Vibe-Engineering-CE/Personal-V1-B10/links.log)、[参考数值](../../outputs/Vibe-Engineering-CE/Personal-V1-B10/numeric.log)、[本批专项](../../outputs/Vibe-Engineering-CE/Personal-V1-B10/focused.log)和[复测](../../outputs/Vibe-Engineering-CE/Personal-V1-B10/confirm.log)按完整用例名[去重](../../outputs/Vibe-Engineering-CE/Personal-V1-B10/test-totals.json)，2,590 项均有通过记录，与最终收集数一致。专项首轮在受限环境终止 Gmsh 时得到 503，独立复测及 314 项重跑均通过。Ruff、格式和后端严格类型检查通过。构建有大包提示，材料库并发用例出现 Pydantic 字段别名警告。未作发行放行。
