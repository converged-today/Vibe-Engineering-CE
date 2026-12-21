# 第十二批联调与验收 · 原生参数、装配换版与外部网格

2026-12-21，CE `b57ce0a` 加第十一、十二批工作树。按 [V1 读我](../../vibe-engineering-docs/docs/personal-v1/读我.md) 的 `8660ff18`、第 01–05、08–12 章、[交互原型](../../vibe-engineering-docs/docs/personal-v1/01-交互原型.html)、[界面核对](../../vibe-engineering-docs/docs/personal-v1/05-界面核对.html)及[验收矩阵](../../vibe-engineering-docs/docs/personal-v1/附表/产品验收矩阵.csv)执行。代码和两个入门算例位于 CE 仓，实测大文件及截图链接指向开发机同级输出目录。

## 1　原生模型修改与几何重放

**操作路径**　「＋ → 打开本地 STEP → 打开原生模型」，选择 [拉杆原生文档](../examples/personal-v1/parametric-bar.native.json)。先保存 R01，再将 `span` 从 80 改为 100 mm，点击「试改」「保存设计」。从 R02「使用此 STEP」生成网格，进入「几何准备」。测量值与原生驱动量分开显示。改动输入后须重新试改，确认有效才能保存。

| 检查 | 实测结果 |
|---|---|
| [端盖](../../outputs/Vibe-Engineering-CE/Personal-V1-B12/shots/A-R02.png) | 读取 30 个参数及特征尺寸，八条筋厚度从 4 改为 6.25 mm，体积从 66,955.322107 增至 69,331.322107 mm³ |
| [带公式的长方体](../../outputs/Vibe-Engineering-CE/Personal-V1-B12/shots/B-replay.png) | 依次将跨度、深度、跨度改为 43、27、42.5 mm。派生高度为跨度的一半，最后为 21.25 mm，体积 24,384.375 mm³。不能直接覆盖派生公式 |
| [失败恢复](../../outputs/Vibe-Engineering-CE/Personal-V1-B12/shots/B-failure.png) | 第四步深度为零，重建失败，保存和导出禁用。重启仍可恢复草稿和历史。另验源件改变、单位缺失、保存拒绝和 STEP 截断 |
| [原生拉杆与派生网格](../../outputs/Vibe-Engineering-CE/Personal-V1-B12/shots/step-replay-history.png) | R01、R02 体积 8,000 和 10,000 mm³。沿 X 放大 1.2 倍、平移 0.003 m、在 X = 6 cm 分割、绕 Z 转 90°，得到两实体、12,000 mm³。原件、原网格和设计记录保持不变 |

[原生专项](../../outputs/Vibe-Engineering-CE/Personal-V1-B12/cad/review.md)和[独立 Gmsh 复测](../../outputs/Vibe-Engineering-CE/Personal-V1-B12/shots/geometry.json)覆盖端盖与长方体各两份 STEP，均能重新划分四面体。拉杆第三步改为 20 cm 时[无交点并暂停](../../outputs/Vibe-Engineering-CE/Personal-V1-B12/shots/step-replay-blocked.png)，没有半成品。修改后重放，撤销再次编辑后复算，派生 STEP 摘要一致。[重启](../../outputs/Vibe-Engineering-CE/Personal-V1-B12/shots/step-replay-restart.png)可回看或选用准备历史，必须在当前输入上重新重放。另有[十组内核验证](../../outputs/Vibe-Engineering-CE/Personal-V1-B12/step/review.md)，含米制源件、多体和带孔板。

**范围**　支持所附 SolidCraft 构建可重建的毫米制 JSON 文档及可编辑的数值驱动参数。保留用户选取的文件副本，未持续监视本机原路径。普通 STEP 走独立副本，允许 1–8 步整体缩放、平移、旋转、坐标平面分割。孔板单轴拉伸遇到体积复核超差时阻断。旧版端盖孔壁分割仍限核验过的原件。AC-024、026 增验通过，AC-019、020 仍缺正式 V/T 内嵌会话共用撤销栈、单面偏移与完整加入 Flow 流程。

## 2　复杂装配拓扑映射

在多体网格点「装配固定支承」。在来源网格选面并应用，随后在目标网格点「复核支承映射」。先核对[实例和安装方向](../../outputs/Vibe-Engineering-CE/Personal-V1-B12/shots/assembly-mapping-proposal-pairs.png)，再在[双视图](../../outputs/Vibe-Engineering-CE/Personal-V1-B12/shots/assembly-mapping-holes-review.png)中逐面重选和复核。相同零件的安装意图由操作者确定。静力、接触、启用的连接器与独立模态条件互斥，可用「复用网格」新建工况。

- 三个独立实体中有两个同形件。目标交换顺序并移动，其中一件绕 Z 旋转 90°，原 +X 面对应目标 +Y 面。4 mm 二次网格的 F2、F12、F18 对应 3 mm 一次网格的 F14、F12、F6。另测两处偏心孔和一个平面，目标为 F6、F13、F20。
- [删除重复实例](../../outputs/Vibe-Engineering-CE/Personal-V1-B12/shots/assembly-mapping-blocked.png)后最多匹配 2/3，无法进入应用。重复占用目标、面并集相同但实例错位、重划后沿用旧确认均被拒绝。初测在弹窗跨宽窄布局时工作页重绘，原回调误判失效。现按工作区、对象和当前版本重新核验，最终测试在 1440 → 720 → 1440 切换后应用通过。
- [映射后直接实算](../../outputs/Vibe-Engineering-CE/Personal-V1-B12/mapped.log)从保留的目标工况逐项核对选区摘要、网格与拓扑。与[独立手选](../../outputs/Vibe-Engineering-CE/Personal-V1-B12/verify/modal/review.md)对照，206 个单元侧、138 个节点、414 个约束自由度一致，两次规范化 INP 字节相同。各实体统一 E = 210,000 MPa、ν = 0.3、ρ = 7,800 kg/m³。[六阶频率](../../outputs/Vibe-Engineering-CE/Personal-V1-B12/mapped/shots/mapped-solve-modes.png)依次为 12,968.40、17,866.58、36,114.20、55,235.47、59,054.86、63,042.26 Hz。漏选第三个实体时前端和服务端均阻止冻结。此算例考察独立实体固定模态，不计接触、连接器和部件间传力。

**范围**　[装配专项](../../outputs/Vibe-Engineering-CE/Personal-V1-B12/assembly/review.md)增加 AC-003、025 的覆盖。按网格连通体核验刚体变换、边界及邻接关系，最多 64 个实体，候选过多时拒绝。已验直边平面和完整内圆柱。自由曲面、非刚体改型、跨单位装配、永久装配树路径及自动迁移接触或连接器未验。工程保留应用后的目标选区，人工配对依据存于验收回执，运行授权不随工程恢复。

## 3　外部网格绑定和实际求解

从「导入外部网格」选择 [100 mm 拉杆](../examples/personal-v1/external-bar.inp)，单位选 mm，检查并保存。重开同一窗口选择「手动绑定」。材料选单元集 BODY，填 E = 200,000 MPa、ν = 0，固定端选 `NSET:FIXED`，加载端选 `SURFACE:TIP`，三向合力填 10000、0、0 N。依次检查、确认、冻结，再核对票据并提交。模态另填密度与阶数。

| 实物 | 结果 |
|---|---|
| [100 mm 拉杆](../../outputs/Vibe-Engineering-CE/Personal-V1-B12/integrated/shots/external-bar-surface.png) | 88 个稀疏编号节点，300 个 C3D4，端部各 8 节点。分别采用 END 节点集和 TIP 表面集，原输入摘要不同，规范化求解输入相同。端部 0.05 mm，反力 −10,000 N，应力 100 MPa，应变能 0.25 J |
| [S01 米制杆](../../outputs/Vibe-Engineering-CE/Personal-V1-B12/integrated/shots/external-solve-10000-result.png) | 1,000 × 10 × 10 mm，404 节点、600 单元。5,000 和 10,000 N 下平均端位移 0.25 和 0.50 mm，中截面应力 50 和 100 MPa，应变能 0.625 和 2.5 J |
| [S01 有支承模态](../../outputs/Vibe-Engineering-CE/Personal-V1-B12/integrated/shots/external-solve-modal-result.png) | 密度 8,000 kg/m³，三阶频率 14.87591、18.65688、93.16190 Hz。重开按冻结模型和票据读取，零重派 |

[外部网格专项](../../outputs/Vibe-Engineering-CE/Personal-V1-B12/external/review.md)、[拉杆独立校验](../../outputs/Vibe-Engineering-CE/Personal-V1-B12/verify/review.md)与[中控运行](../../outputs/Vibe-Engineering-CE/Personal-V1-B12/integrated.log)验证实际选区、面积分配与求解器输出。节点集均分合力，表面集按三角形面积分配。两类绑定在该短杆上等效，不能推广到一般非均匀网格。选区重叠、原件变动、冻结回执不符和登记失败不能覆盖旧绑定。替换原件或单位清除当前绑定，已运行票据保留。

**范围**　AC-033、035 增验通过。仅支持 2 MiB 内自包含 UTF-8 C3D4 文本、单一材料覆盖全部单元、三向固定支承、静力合力或有支承模态。外部原件由客户端解析并重建白名单输入，服务端独立预检和归一化。无 CAD 证据时不自动映射。AC-036 的自由模态和刚体阶次识别仍待验证。

## 4　回归与证据

- [中控汇总](../../outputs/Vibe-Engineering-CE/Personal-V1-B12/acceptance.json)与[核对脚本](../../outputs/Vibe-Engineering-CE/Personal-V1-B12/verify_b12.py)逐份核对 8 次独立运行的请求、票据、原始和规范化输入、DAT、FRD 和求解器摘要，包含两个装配对照运行、两种短杆绑定、三次 S01 运行及一次异常保护后的短杆求解。核对 5 份备份和 9 份网格记录。另验[前批接触、连接器、静力、支承及端盖](../../outputs/Vibe-Engineering-CE/Personal-V1-B12/legacy.log)。
- [恢复工具](../../outputs/Vibe-Engineering-CE/Personal-V1-B12/restore/review.md)在同机独立目录恢复本批 3 包和上批 5 包，共 54 份内容文件。9 个重算清单的篡改副本全部拒绝。未实测第二台物理设备及断电，AC-071 保持局部验证。
- [最终构建](../../outputs/Vibe-Engineering-CE/Personal-V1-B12/build-final.log)通过 TypeScript 与 Vite，重复构建的 36 份文件摘要一致，有大包提示。[预览服务](../../outputs/Vibe-Engineering-CE/Personal-V1-B12/site.json)核对 32 个资源。1440 × 900 的流程、方案、项目中心、分屏与原型截图一致，表格仍有 40 个像素差异，最大通道差 2。新增原生编辑、步骤和装配配对按原型组件与操作检查，另核对 [720 像素装配弹窗](../../outputs/Vibe-Engineering-CE/Personal-V1-B12/shots/assembly-mapping-narrow.png)，未作全屏逐像素一致认定。
- [主回归](../../outputs/Vibe-Engineering-CE/Personal-V1-B12/regression.log)启动时尚在并行开发。22 项恢复测试遇到模块尚未写入，1 项旧夹具只含命名集，已改为真正应用支承与接触冲突。[23 项复测](../../outputs/Vibe-Engineering-CE/Personal-V1-B12/restore/recheck.xml)通过。[专项](../../outputs/Vibe-Engineering-CE/Personal-V1-B12/focused.log)两项装配测试直接读取 Windows 长路径失败，改用现有 mesh_root 后[复测](../../outputs/Vibe-Engineering-CE/Personal-V1-B12/assembly-recheck.log)通过。[固定参考后端](../../outputs/Vibe-Engineering-CE/Personal-V1-B12/reference.log)、[硬链接](../../outputs/Vibe-Engineering-CE/Personal-V1-B12/links.log)、[补测](../../outputs/Vibe-Engineering-CE/Personal-V1-B12/confirm.log)全部通过。按用例全名[去重](../../outputs/Vibe-Engineering-CE/Personal-V1-B12/test-totals.json)共 2,826 项，与最终收集数相同。[Playwright](../../outputs/Vibe-Engineering-CE/Personal-V1-B12/playwright.log) 19 项、[前端模块](../../outputs/Vibe-Engineering-CE/Personal-V1-B12/node.log) 22 项、Ruff、格式和后端严格类型检查通过。未作整版放行。

## 5　从 CE 根目录复现

以下命令使用本机已核准环境与全新测试目录。装配测试会生成三份平面装配与两份偏心孔装配。`v1-mapped-solve` 先复验映射和零派发，随后另启服务，使用已保存的支承运行六阶模态。

```powershell
$py = (Resolve-Path .\.venv\Scripts\python.exe).Path
$env:VE_PERSONAL_KIT = 'E:\VibeCAE\vibe-engineering-docs\docs\personal-v1'
$env:VE_V1_GMSH = 'E:\VibeCAE\Vibe-CAE\build\gmsh-local'
$env:VE_STEP_GMSH = $env:VE_V1_GMSH
$env:VE_V1_CCX = 'E:\VibeCAE\.local\CalculiX\2.24\ccx.exe'
$env:VE_V1_EVIDENCE = Join-Path $env:TEMP ("ce-b12-" + [guid]::NewGuid())
$env:VE_V1_DIST = Join-Path $env:VE_V1_EVIDENCE 'dist'
$env:V1_SHOTS = Join-Path $env:VE_V1_EVIDENCE 'shots'
$env:VE_ASSEMBLY_FIXTURES = Join-Path $env:VE_V1_EVIDENCE 'fixtures'
$env:VE_ASSEMBLY_HOLES = '1'
$gmsh = Join-Path $env:VE_V1_GMSH 'Scripts\python.exe'
& $gmsh -ISB -X utf8 tests/live/v1-assembly-mapping-fixtures.py $env:VE_ASSEMBLY_FIXTURES
npm --prefix frontend run build -- --outDir $env:VE_V1_DIST
& $py -B -X utf8 tests/live/v1-suite.py v1-mapped-solve v1-assembly-modal v1-step-replay v1-parametric
& $gmsh -B -X utf8 tests/live/v1-parametric-geometry.py $env:V1_SHOTS
& $py -B -X utf8 tests/live/v1-suite.py v1-external-bar v1-external-solve v1-external-solve-guards v1-external-import
& $py -B -X utf8 tests/live/v1_external_bar.py
```
