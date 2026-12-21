# 开源个人版 V1 · 第九批补强验收

2026-12-20。CE `6a6539b` 与第八、九批工作区，基线 [个人版 V1 文档与交互原型](../../vibe-engineering-docs/docs/personal-v1/读我.md) `personal-v1 / 8660ff18`。继续第九批，覆盖第 01、02、04、05、08–12 章。三个窗口负责圆柱接触、法兰夹紧和个人材料库。中控负责网格版本、模态接入、作业回读、工程恢复和验收。

**[首轮](v1-batch9.md)的两组固定反例在新算法下通过原门限。** 沿用同一 STEP、面、支承、材料、载荷、测量区域与求解器。两种算法均需显式选择。保留旧算法、旧作业和超限证据。通过只说明指定网格之间的变化达限，全部求解结果仍未采信。

[本机工作台](http://127.0.0.1:8784/) · [75 项审查](v1-audit.md) · [冻结作业清单](../../outputs/Vibe-Engineering-CE/Personal-V1-B9R2/acceptance.json) · [复算对照](../../outputs/Vibe-Engineering-CE/Personal-V1-B9R2/control.json)

## 两个固定反例

| 末两档比较 | 首轮变化 | 本轮变化 | 门限 |
|---|---:|---:|---:|
| 圆柱 1.0 → 0.8 mm，中央峰压 | 13.05% | 1.1984% | 10% |
| 同上，全从面峰压 | 13.33% | 1.1079% | 10% |
| 法兰 1.5 → 1.4 mm，定点位移模 | 5.2962% | 1.4661% | 5% |
| 同上，定点位移向量 | 6.5198% | 1.4706% | 5% |

在网格设置中选相应算法，使用手动一次四面体、精细度 5。尺寸输入框的单位是 m，例如 1.2 mm 输入 0.0012。对每一档分别检查选区、应用、预检并确认。在「本机作业 → 查看输出 → 网格收敛对比」先核对本次原值，再选择另两次运行查看三档表。比较使用相对细档的变化率，绝对差和原始测量位置随 JSON 导出。下列编号仅适用于已核对的样件。

### A　非匹配圆柱面

[圆柱压块](../examples/personal-v1/gap-cylinder.step) 使用「圆柱接触分段加密」`gap-graded`。从面 11、主面 3、固定面 5、加载面 9，E = 210000 MPa，ν = 0.3，径向间隙 0.04 mm，施加 [0, 0, −0.05] mm。双体各需一个四边圆柱面。按弦长协调两侧分段，独立生成非匹配面网格，邻近实体单元尺寸从 h/2 在 2h 内过渡到 h。

| h mm | 节点 / 单元 | 受压面积 mm² | 中央峰压 MPa | 全从面峰压 MPa | 合力 N |
|---:|---:|---:|---:|---:|---:|
| 1.2 | 1956 / 6271 | 80.23289 | 340.1900 | 710.1628 | 25818.12 |
| 1.0 | 2695 / 9154 | 80.23575 | 330.4244 | 691.9300 | 25652.90 |
| 0.8 | 4466 / 15884 | 80.24412 | 326.5116 | 699.6817 | 25464.76 |

[三档实算](../../outputs/Vibe-Engineering-CE/Personal-V1-B9R2/control-graded/shots/gap-graded-series-compare.png) 保留未变形从面中央 X ∈ [−2.5, 2.5] mm、Y ∈ [−2, 2] mm 内完整三角形的原始积分点最大压力。最大相邻变化为中央峰压 2.9555%、全从面峰压 2.6351%、面积约 0.01043% 和合力约 0.7388%，均在 10%、10%、5% 和 3% 内。首次传力均为第 8 步。初版过渡场曾有一次全从面峰压变化 11.64%，已保留。[独立复算](../../outputs/Vibe-Engineering-CE/Personal-V1-B9R2/gap/review.md) 还核对了首轮推荐序列 1.21、1.01、0.87 mm 和追加的 0.76 mm。

### B　螺栓夹紧

[双法兰](../examples/personal-v1/clamp-flanges.step) 使用「螺栓孔壁分层加密」`clamp-graded`。限具有完整同轴圆边、单级凸台的两个环形回转法兰。沿孔壁径向和轴向分层后周向扫掠。实体材料同 A，Ø6 mm RBE3 带螺母螺栓，头部圆边 11:12、螺母圆边 5:6。预紧 1 kN 锁定后施加 [0, 0, 200] N，接触面 3/9，固定面 2、加载面 8。

| h mm | 节点 / 单元 | 全域及头部峰值 μm | 定点向量相邻变化 | 接触面积 mm² | 螺栓轴力 N |
|---:|---:|---:|---:|---:|---:|
| 1.6 | 4680 / 20736 | 1.375271 | — | 199.1487 | 1001.173 |
| 1.5 | 5320 / 23712 | 1.392991 | 1.2724% | 191.9000 | 1001.137 |
| 1.4 | 6480 / 29760 | 1.413717 | 1.4706% | 191.9851 | 1001.094 |

[三档实算](../../outputs/Vibe-Engineering-CE/Personal-V1-B9R2/control-coaxial/shots/clamp-graded-series-compare.png) 以 (3.2, 0, 9) mm 为定点，按三分量重算向量差。全域及头部峰值分别变化 1.2721%、1.4661%。原位移 5%、力 1%、面积 5% 和两步平衡 0.1% 判据均满足。[专项复验](../../outputs/Vibe-Engineering-CE/Personal-V1-B9R2/clamp/review.md) 中 2.0 至 1.4 mm 按 0.1 mm 连续加密均达限。**2.0 → 1.8 mm 仍超限**，向量变化 6.3849%、面积变化 6.6635%。1.3 与 1.2 mm 预计 35376 和 46080 个单元，超过原 30000 预算，未派发求解。

两种新算法单独使用 `step-v5-<算法名>` 参与摘要，不重写 v4 网格。服务端、工作台、队列和备份恢复均核对策略。算法开发中一次漏掉台阶过渡终点，体积检查在求解前拒绝，已修复并补边界测试。AC-034 仍缺不合格单元的完整可视定位。

## C　个人材料版本与模态密度

1. 在静力工作页打开「材料库」，按名称、来源或编号搜索，核对物性、单位和适用温区。用「保存当前材料副本」创建 R1，选用同一条目后可「更新个人材料」生成 R2。[保存修订](../../outputs/Vibe-Engineering-CE/Personal-V1-B9R2/shots/library-update.png)与[提示更新](../../outputs/Vibe-Engineering-CE/Personal-V1-B9R2/shots/library-notice.png)都保留工程原值。须明确带入设置，核实指派实体，在编辑器应用并通过预检查保存。
2. [方杆](../examples/personal-v1/statics-bar.step) 长 1000 mm，截面积 100 mm²。手动 10 mm C3D4，面 1 固定 XYZ，面 2 施加沿 +X 的 10000 N 合力，ν = 0。R1 在 0/100 °C 的 E 为 210000/190000 MPa，R2 为 170000/150000 MPa。统一 50 °C 插值得到 200000/160000 MPa。按 PL/(EA) 独立核对，实算端部平均位移为 **0.500/0.625 mm**，轴向应力均为 100 MPa。另一客户端写入 R3 后，过时版本更新返回 409，可另存。服务和浏览器重启，[R1](../../outputs/Vibe-Engineering-CE/Personal-V1-B9R2/shots/library-history-restart-r1.png)、[R2](../../outputs/Vibe-Engineering-CE/Personal-V1-B9R2/shots/library-history-restart-r2.png) 各自回读，工程仍引用 R2。
3. 单体 STEP 模态可从同一库显式带入常量副本。[缺密度](../../outputs/Vibe-Engineering-CE/Personal-V1-B9R2/shots/surfaces-missing-property.png)或[清空密度](../../outputs/Vibe-Engineering-CE/Personal-V1-B9R2/shots/surfaces-removed-density.png)会提示对应实体和字段。移除密度后零预检请求、零新增票据。重新选用含密度的常量后完成八孔六阶实算。曲线材料不会被静默转成常量。另测密度变为 4 倍后，前四阶频率比接近 0.5。
4. 自带 INP 的已赋材料缺密度会报告材料名及首个相关单元。未指派材料只在[确认页提示](../../outputs/Vibe-Engineering-CE/Personal-V1-B9R2/shots/models-unused.png)。不完整的未赋材料从实际求解输入剔除，既有完整材料保留旧输出。追加未使用且缺密度材料后，规范化摘要及前四阶结果与原件相同。

[工作页实测](../../outputs/Vibe-Engineering-CE/Personal-V1-B9R2/materials/review.md) · [本机材料库](../../outputs/Vibe-Engineering-CE/Personal-V1-B9R2/store/review.md) · [模态专项](../../outputs/Vibe-Engineering-CE/Personal-V1-B9R2/modal/review.md)

个人库按本机工作区独立存储，最多 2048 条修订，正文上限 4 MiB，单次请求 1 MiB。工程备份只带已应用的材料副本。曲线仍限统一温度下查表，不计算热应变或温度场。静力多实体仍要求彼此分离且各有支承。本批未扩展多体装配模态。

## 联调证据

- 使用 Windows、Python 3.12、Node 24、Gmsh 4.15.2、CalculiX 2.24 和 Chromium。对照 [V1 交互原型](../../vibe-engineering-docs/docs/personal-v1/01-交互原型.html) 和[界面核对](../../vibe-engineering-docs/docs/personal-v1/05-界面核对.html)。1440 × 900 下，VibeFlow、方案、项目中心与分屏四处截图完全一致。[表格页](../../outputs/Vibe-Engineering-CE/Personal-V1-B9R2/shots/table.png)与[原型](../../outputs/Vibe-Engineering-CE/Personal-V1-B9R2/shots/table-reference.png)有 [40 个像素](../../outputs/Vibe-Engineering-CE/Personal-V1-B9R2/pixel-audit.json) 差异，位于筛选框圆角边缘，单通道最大差 2，达到原脚本容差上限。新增工作页按操作、状态、窄窗及真实结果核对，不作全界面逐像素一致声明。
- [主验收](../../outputs/Vibe-Engineering-CE/Personal-V1-B9R2/verify.log) 对四个浏览器工程检查 10 张独立作业、50 个原始输出、4 个静力场及两张三档收敛表。[圆柱](../../outputs/Vibe-Engineering-CE/Personal-V1-B9R2/control-graded.log)与[法兰](../../outputs/Vibe-Engineering-CE/Personal-V1-B9R2/control-coaxial.log)在独立目录重跑三档，分别 5 行和 11 行指标完全一致。法兰每档重新创建连接器，输入中仅标题和两处节点集标识变化。重启回读均无重派。[旧算法回归](../../outputs/Vibe-Engineering-CE/Personal-V1-B9R2/prior-steps.log) 另验首轮推荐序列。
- [四个新包](../../outputs/Vibe-Engineering-CE/Personal-V1-B9R2/restore/current/review.md) 同机恢复 9 个网格版本、8 个生效工况、22 份文件。目标个人库为空，工程保留 R2 曲线和 50 °C 的解析值，未沿用执行授权或票据。[上轮四包](../../outputs/Vibe-Engineering-CE/Personal-V1-B9R2/restore/review.md) 的 11 个网格版本兼容。未作跨物理设备或真实断电验证。
- [Python 回归](../../outputs/Vibe-Engineering-CE/Personal-V1-B9R2/regression.xml) 2283 项通过，16 项按环境跳过。结合[专项](../../outputs/Vibe-Engineering-CE/Personal-V1-B9R2/focused.xml)、[数值参考环境](../../outputs/Vibe-Engineering-CE/Personal-V1-B9R2/numeric.xml)、[硬链接](../../outputs/Vibe-Engineering-CE/Personal-V1-B9R2/links.xml)和[个人库硬链接](../../outputs/Vibe-Engineering-CE/Personal-V1-B9R2/store/link.xml)的补测，按完整测试名[去重](../../outputs/Vibe-Engineering-CE/Personal-V1-B9R2/test-totals.json)共 2384 项通过，与最终收集数一致。[Playwright](../../outputs/Vibe-Engineering-CE/Personal-V1-B9R2/playwright.log) 19 项通过。独立浏览器脚本覆盖[前序流程](../../outputs/Vibe-Engineering-CE/Personal-V1-B9R2/preview.log)、[装配](../../outputs/Vibe-Engineering-CE/Personal-V1-B9R2/legacy-mechanics.log)、[原静力与接触](../../outputs/Vibe-Engineering-CE/Personal-V1-B9R2/legacy-physics.log)、[个人库](../../outputs/Vibe-Engineering-CE/Personal-V1-B9R2/candidate.log)、[两项新算法](../../outputs/Vibe-Engineering-CE/Personal-V1-B9R2/control.json)及旧算法。一次同名材料检查使用了较早构建，脚本所需版本标识尚未编入，重新构建后通过。
- Ruff、格式、严格类型检查、TypeScript 与[生产构建](../../outputs/Vibe-Engineering-CE/Personal-V1-B9R2/build-final.log)通过。Vite 提示公共主包偏大。8784 使用独立空工作区，[部署检查](../../outputs/Vibe-Engineering-CE/Personal-V1-B9R2/site.json)核对了 10 个脚本和样式文件，9 条力学队列与个人库初始为空。原 8783 预览和上游文档保留。

## 复现

按 [README](../README.md) 准备依赖。在 CE 根目录新开 PowerShell，沿用实际安装路径。

```powershell
$run = Join-Path $env:TEMP ("ve-v1-b9r2-" + [guid]::NewGuid())
$env:VE_V1_GMSH = 'E:\VibeCAE\Vibe-CAE\build\gmsh-local'
$env:VE_STEP_GMSH = $env:VE_V1_GMSH
$env:VE_V1_CCX = 'E:\VibeCAE\.local\CalculiX\2.24\ccx.exe'
$env:VE_V1_A_STEP = 'E:\VibeCAE\outputs\Vibe-Engineering-CE\M0-20261219-Rc5fj00ri\native\R05.step'
$env:VE_V1_EVIDENCE = Join-Path $run 'evidence'
$env:V1_SHOTS = Join-Path $run 'shots'
$env:VE_V1_DIST = Join-Path $run 'dist'
New-Item -ItemType Directory -Path $env:V1_SHOTS -Force | Out-Null
npm --prefix frontend run build -- --outDir $env:VE_V1_DIST
.\.venv\Scripts\python.exe -B -X utf8 tests\live\v1-suite.py v1-gap-graded-series v1-clamp-graded-series v1-library v1-surfaces v1-models v1-materials
```
