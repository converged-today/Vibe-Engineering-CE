# 第十一批联调与验收 · 几何换版和网格复用

2026-12-21，CE 基线 `b57ce0a`。依据 [V1 开源个人版](../../vibe-engineering-docs/docs/personal-v1/读我.md) `8660ff18` 第 01–05、08–12 章、[交互原型](../../vibe-engineering-docs/docs/personal-v1/01-交互原型.html)、[界面核对](../../vibe-engineering-docs/docs/personal-v1/05-界面核对.html)和[验收矩阵](../../vibe-engineering-docs/docs/personal-v1/附表/产品验收矩阵.csv)。七项通过本批列明的样件场景，AC-071 增加同机证据。未作整项工程放行。下文实测链接指向开发机与仓库并列的输出目录。

## 从工作台复验

1. 选择「＋ → 打开本地 STEP → 打开原生端盖」。保存 4 mm 的 R04，再将筋厚改为 5 mm 并保存 R05。分别重开两个版本，用「使用此 STEP」手动生成网格。原版保留，新网格没有自动继承支承。
2. 在 R05 网格页选择「几何准备」。在副本上分割孔壁，先看三步结果，再使用生成的 STEP。要复核八孔支承，在原网格选齐孔壁并应用，在目标网格选择「复核支承映射」，检查逐孔对应与覆盖。换网格后须重新复核。
3. 导入[拉杆](../examples/personal-v1/statics-bar.step)，用一次四面体，目标边长填 0.01 m。点击「复用网格」建立工况 B，单独指定载荷和支承。将 B 边长改为 0.008 m 后可在新版本「复核静力条件」，唯一对应的整面才可带入草稿，继续应用、复核并确认运行。
4. 在「打开本地 STEP」或网格页选择「导入外部网格」，核对实际单位、集合和单元问题。检查通过才能保存原件和摘要。此入口不会绑定 CAD 或启动求解。

## 实测范围

| 矩阵 | 实际操作与判定 | 复核材料 |
|---|---|---|
| AC-002、026 | 同一 SolidCraft 构建保存两版，三次冷启动。各有 13 个特征、一个闭合实体，STEP 均为 120 × 120 × 12 mm。原生体积从 66,955.322107 增至 68,011.322107 mm³，独立 Gmsh 回读增量为 1,056 mm³。重建失败、单位未知、源件响应被更改和登记失败不升版。保留草稿。 | [设计与错误用例](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/cad/review.md) · [实测几何](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/native-final/geometry.json) · [新原生版](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/shots/revision-R05-saved.png) |
| AC-024 | 在 R05 上依次分割 H01、H04、H02。改用已拆 H01 且填平 H04 的输入，第一步已满足，第二步定位缺失，第三步暂停，无半成品。手选 H03 后重放得到 H01、H03、H02。再次生成摘要相同。重开历史无重放、划分或求解请求。H04 依旧缺失。 | [两份实物对照](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/fixtures/review.md) · [处理记录](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/replay/review.md) · [失败定位](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/shots/replay-blocked.png) · [改选后的结果](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/shots/replay-repaired.png) |
| AC-004 | 同一件上将 H01 拆成两面并填平 H04，八个圆柱面仅覆盖 7/8。缺孔时不应用，零派发。只拆 H01 的正例九面覆盖 8/8。两例均单独从 INP 验证。 | [逐孔明细及进程记录](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/topology/review.md) · [缺孔提示](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/shots/mapping-blocked.png) · [覆盖结果](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/shots/mapping-applied.png) |
| AC-025 | H02、H08 的面都命名为 Mount，再交换面次序。F46 与 F52 的对应关系逆转，要求人工重选。改网格提交旧确认返回 422。目标选区与已确认的节点、单元侧、方向或输入不一致时拒绝应用。 | [对称面](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/topology/live/shots/topology-same-name.png) · [旧确认拒绝记录](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/evidence/ce-v1-d89ibvbt/stale.json) · [最终复测](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/review-final.log) |
| AC-032 | 两工况共享首版网格，均独立复核、冻结与求解。重选已有设置零生成请求。改变边长、局部加密或换几何各另建网格。 | [工况与局部加密](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/mesh/review.md) · [两次实算](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/integrated/check-reuse.log) · [改工况](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/integrated/shots/mesh-reuse-create.png) |
| AC-033 | 空集、重复节点号、C3D8 分别报第 8、9、6 行。另拒绝缺节点、反向、退化及空表面。分别保存无 CAD 的有效原件和与当前网格字节一致的 INP，两者均未获得绑定。 | [异常、单位与来源](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/external/review.md) · [异常定位](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/integrated/shots/external-import-duplicate.png) · [相同字节仍未绑定](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/integrated/shots/external-import-same-bytes-unbound.png) |

## 中控核验

- **固定支承。** R05 来源为 8 mm 二次网格，八孔 3,476 个节点。仅拆 H01 的目标为 10 mm 二次网格，1,364 个单元侧，826 个角点和 2,190 个中间节点。实际冻结的固定集合恰为 3,016 个节点、9,048 个平移自由度。CalculiX 2.24 完成[六阶模态](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/shots/mapping-result.png)，频率为 5792.146、10442.91、10449.60、16983.07、17003.98、19861.24 Hz。本次验证选区与实算链路，AC-005 独立频率参考仍待另验。
- **变载荷。** 拉杆 M1 共 819 节点、2,011 单元。10,000 N 与 5,000 N 的加载端平均位移为 0.50 mm 与 0.25 mm。B 加密至 8 mm 后 M2 为 1,022 节点、2,279 单元，A 的输入与结果保持不变。双法兰改为夹紧过渡加密后从 8,241 增至 14,784 单元，再换几何出现第三次划分。静力结果列表按网格及已应用条件匹配。条件完全相同的工况可查看同一组历史运行，各次运行有独立票据。
- **变网格。** 另取同源拉杆的两端整面做[静力迁移](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/integrated/shots/static-transfer-preview.png)。只带入未确认草稿，取消和带入都不冻结或求解。独立读取[两份实际 INP](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/integrated/check-transfer.log)，固定和加载端各从 5 个节点变为 12 个，固定自由度从 15 到 36，合力均为 10,000 N，两次均为 0.50 mm。
- **保存恢复。** [最终记录](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/acceptance.json)与[复核程序](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/verify_b11.py)按工程逐份核对 7 个 VE-P1 包、48 份内容文件、16 份网格记录和 5 次真实运行，包含输入文件、模态规范化输入、DAT、FRD 与票据摘要。同机另用[五份离线包](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/restore/review.md)核对 40 份文件及 API 复开。便携包导入空目录可回看。缺少本机求解文件时[阻止创建复用工况](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/integrated/shots/mesh-restore-unavailable.png)。手动生成一次，核对原件、网格与拓扑摘要后复用原版。未测试第二台物理设备或真实断电。
- **交互。** 沿用原型的工作页、网格栏、模态窗口、按钮和键盘操作。1440 × 900 的[同操作序列对照](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/review-final.log)中流程、方案、项目中心及分屏截图一致，表格有 40 个像素差异，最大通道差 2。逐项检查[外部网格原型](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/mesh/prototype-sample.png)与[实现](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/integrated/shots/external-import-sample.png)的字段顺序、640 px 对话框与操作。新增真实诊断、映射和重放按界面与交互检查，无全屏逐像素一致结论。拓扑复核另验 720 px 窄窗。

## 限制

公开 A 件只开放已核实的两档筋厚。三步准备只允许三份已核验端盖输入，几何操作为 z = 3 mm 孔壁分割。跨版映射限同坐标系单实体和可证明对应的完整孔壁或平面。静力迁移还要求整面唯一对应。任意模型参数、复杂曲面、跨装配映射、接触与连接器条件自动迁移未验。外部网格限 2 MiB 内自包含 UTF-8 文本 .inp 或 .txt、直角坐标和 C3D4，只读检查节点、单元、集合、单元面及基本质量。未开放外部求解卡、外部依赖或直接求解。

## 复现与回归

从 CE 根目录运行。需要 V1 的本机 SolidCraft、已核准 Gmsh、CalculiX 和只读 R05 STEP。也可用本批原生页导出的同摘要 R05。测试均在新目录执行。

```powershell
$py = (Resolve-Path .\.venv\Scripts\python.exe).Path
$env:VE_PERSONAL_KIT = 'E:\VibeCAE\vibe-engineering-docs\docs\personal-v1'
$env:VE_V1_GMSH = 'E:\VibeCAE\Vibe-CAE\build\gmsh-local'
$env:VE_STEP_GMSH = $env:VE_V1_GMSH
$env:VE_V1_CCX = 'E:\VibeCAE\.local\CalculiX\2.24\ccx.exe'
$env:VE_V1_A_STEP = 'E:\VibeCAE\outputs\Vibe-Engineering-CE\M0-20261219-Rc5fj00ri\native\R05.step'
$env:VE_V1_EVIDENCE = Join-Path $env:TEMP ("ce-b11-" + [guid]::NewGuid())
$env:VE_V1_DIST = Join-Path $env:VE_V1_EVIDENCE 'dist'
$env:V1_SHOTS = Join-Path $env:VE_V1_EVIDENCE 'shots'
npm --prefix frontend run build -- --outDir $env:VE_V1_DIST
node --test frontend/tests/external-mesh.mjs frontend/tests/mesh-reuse.mjs
& $py -B -X utf8 tests/live/v1_native_revision.py (Join-Path $env:VE_V1_EVIDENCE 'native')
& $py -B -X utf8 tests/live/v1-suite.py v1-geometry-revision v1-cover-replay v1-support-mapping v1-topology-mapping v1-mesh-reuse v1-static-transfer v1-external-import v1-mesh-restore
```

[构建与类型检查](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/build-final.log)、[CAD 与映射](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/final.log)、[工况与外部网格](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/integrated.log)、[旧版本交互](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/checks.log)、[既有实算](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/legacy.log)、[Playwright 19 项](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/playwright.log)和[网格模块 9 项](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/node.log)通过。构建保留大包提示。[独立预览核验](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/site.json)逐份比对 27 个资源。

[主回归](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/regression.log)最初 2,579 通过、10 跳过、1 失败。[专项](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/focused.log)复现 Gmsh 超时返回 503。查到 Windows 短暂占用生成目录，清理异常覆盖了原始的 504。仅对共享冲突做有界重试，[连续 80 次](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/stop/review.md)返回 504，原失败用例另跑 10 次通过。结合[修复后专项 233 项](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/confirm.log)、[固定数值环境](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/numeric.log)与[硬链接补测](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/links.log)，按完整用例名[去重](../../outputs/Vibe-Engineering-CE/Personal-V1-B11/test-totals.json)共 2,704 项均有通过记录，与最终收集数一致。
