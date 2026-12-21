# 第十三批 · STEP 直接编辑、曲面装配换版与外部网格多材料

2026-12-21 在 Windows 上完成本机联调。代码基于 CE `b57ce0a` 和第十一、十二批工作树，文档基线为 personal-v1 `8660ff18ce56a11f8e9ebd0d5feab4fa1e3a838f`。依据 V1 第 02、03、04、05、08、10、11、12 章及[验收矩阵](../../vibe-engineering-docs/docs/personal-v1/附表/产品验收矩阵.csv)。三组开发分别交付编辑、映射和网格绑定。中控统一接入工作台、服务端和便携包，使用 Gmsh 4.15.2、OpenCASCADE 和 CalculiX 2.24 复验。

**通过范围为下列样件和操作。** AC-020 本批通过，AC-003、024、025、026、030、033、035、036、071 补充证据。[全量审查](v1-audit.md)继续单列待验组合。验收附件位于 CE 同级目录 [Personal-V1-B13](../../outputs/Vibe-Engineering-CE/Personal-V1-B13/)，独立于源码和实际用户工程。

## 1　STEP 直接编辑与偏移参数

1. 用「＋ → 打开本地 STEP」导入[带孔板](../examples/personal-v1/plate-hole.step)，目标边长 0.003 m、二阶。进入网格页，点「直接编辑」，从俯视图选择顶面。面积、法向、坐标和包围盒是只读测量值。
2. 在同一端面先沿外法向偏移 +3 mm，再偏移 −1 mm，点「重放并预览」。[操作历史和回读表](../../outputs/Vibe-Engineering-CE/Personal-V1-B13/handoff/shots/step-edit-preview.png)显示厚度 6 → 9 → 8 mm。选择「使用此 STEP」并重划后生成独立副本。孔径保持 8 mm，回读体积 5997.876140 mm³。原件、原网格和条件未变。
3. 从副本的「直接编辑历史」返回原件，在对应网格版本的「直接编辑」中调用改型历史。将首步改为 +4 mm，结果为 9 mm。修改或撤销参数会取消旧预览的使用资格。第二步改成 −10 mm 会[阻断压穿](../../outputs/Vibe-Engineering-CE/Personal-V1-B13/handoff/shots/step-edit-blocked.png)，保留可修正输入。重启未自动重放。
4. 在[立方体](../examples/personal-v1/cube.step)上将 +X 端面偏移 2.5 mm，回读体积从 1000 增至 1250 mm³。独立副本从「加入 Flow」挂接到总成。模拟保存拒绝后回退，重试连击仅登记一次。[重启并从关系图重开](../../outputs/Vibe-Engineering-CE/Personal-V1-B13/handoff/shots/step-flow-reopened.png)仍显示实际网格、来源与参数，原件保持独立，既有作业、运行和采用值未改变。

当前支持 1–8 步有符号平面偏移。原件必须有可核验拓扑，面须能唯一定位，轮廓和相邻侧壁须在内核支持范围内。曲面偏移、压穿、孔壁干涉、实体碰撞、不可定位面或不可靠回读均保守阻断。参数属于新建操作历史，无法恢复已丢失的原生特征树。详见[编辑专项](../../outputs/Vibe-Engineering-CE/Personal-V1-B13/edit/review.md)、[带孔板记录](../../outputs/Vibe-Engineering-CE/Personal-V1-B13/handoff/evidence/ce-v1-l2_42wwq/step-edit.json)和[挂接记录](../../outputs/Vibe-Engineering-CE/Personal-V1-B13/handoff/evidence/ce-v1-tq86c5ir/step-flow.json)。

## 2　自由曲面装配与支承映射

用[源装配](../../outputs/Vibe-Engineering-CE/Personal-V1-B13/curves/fixtures/source.step)生成 4 mm 二阶网格，从「装配固定支承」逐体选中三个 B 样条面。用[目标装配](../../outputs/Vibe-Engineering-CE/Personal-V1-B13/curves/fixtures/target.step)生成 3 mm 一阶网格，打开「复核支承映射」。A、B 同形，C 有对称方向。先逐体指定实例和安装方向，再在[源件与目标件双视图](../../outputs/Vibe-Engineering-CE/Personal-V1-B13/handoff/shots/freeform-mapping-evidence.png)中重选并逐面确认。

| 源面 → 目标面 | 旋转 | 源固定节点 | 目标固定节点 |
|---|---|---:|---:|
| B1 F6 → B2 F7 | 绕 (1, 2, 3) 转 37° | 489 | 142 |
| B2 F12 → B3 F13 | 绕 Z 转 90° | 457 | 142 |
| B3 F18 → B1 F1 | 绕 Z 转 −25° | 521 | 140 |

- 目标支承共 748 个单元侧、424 个节点、1272 个自由度。面内和边界双向投影、法向、环与邻接关系、OCC 公共面积及全部网格角点均经核对。距离限值 0.00001 mm，公共面积相对差限值 0.0000001。有限采样只对本次检查点给出误差。
- [错误装配](../../outputs/Vibe-Engineering-CE/Personal-V1-B13/curves/fixtures/wrong.step)保留边界、包围盒、面积、质心与中心法向，仅改动 C 的曲面内部。[覆盖仅 2/3](../../outputs/Vibe-Engineering-CE/Personal-V1-B13/handoff/shots/freeform-mapping-blocked.png)，禁止应用。交换重复实例、错配位置、换网格后重用旧确认也被拒绝。工程仅保留已应用的目标支承。
- 换版和重开均未派发作业。另行设置 E = 210000 MPa、ν = 0.3、ρ = 7800 kg/m³，确认后只运行一次。三独立实体的[六阶有支承模态](../../outputs/Vibe-Engineering-CE/Personal-V1-B13/handoff/shots/freeform-modal-modes.png)为 93460.49、93637.88、98188.91、98422.09、103716.4、103795.6 Hz。[独立手选面对照](../../outputs/Vibe-Engineering-CE/Personal-V1-B13/verify/freeform/ce-v1-pmn_lh28-verified.json)的原始和规范化输入摘要、选区及六阶结果一致。重启未重派。

支持同单位、拓扑逐面对应且能核实刚体变换的装配。面拆并、非刚性改型、退化定位边、复杂周期接缝、奇点和狭窄裁剪可能无法匹配。没有将支承映射推广到接触对或连接器。详见[几何专项](../../outputs/Vibe-Engineering-CE/Personal-V1-B13/curves/review.md)、[配对回执](../../outputs/Vibe-Engineering-CE/Personal-V1-B13/handoff/evidence/ce-v1-pmn_lh28/applied.json)和[模态核验](../../outputs/Vibe-Engineering-CE/Personal-V1-B13/verify/freeform/review.md)。

## 3　外部网格多单元与多材料

「导入外部网格」中选择下列 INP，单位选 mm，检查并保存。在[手动绑定](../../outputs/Vibe-Engineering-CE/Personal-V1-B13/integrated/shots/external-materials-mixed-static-1440.png)中选择固定节点集 FIXED。分别给 LEFT、RIGHT 赋弹性模量 200000、100000 MPa，泊松比都为 0。静力对 TIP 面集施加 +X 合力。模态分别填写密度 8000、2700 kg/m³。检查、冻结和确认运行分开执行。

| 网格 | 节点 / 单元 | 合力 N | X 向支反力 N | 前三阶频率 Hz |
|---|---:|---:|---:|---|
| [C3D8](../examples/personal-v1/external-dual.inp) | 44 / 10 | 10000 | −10000 | 1574.819、1574.819、6678.765 |
| [直边 C3D10](../examples/personal-v1/external-dual-c3d10.inp) | 189 / 60 | 10000 | −10000.001 | 1288.197、1288.903、5416.589 |
| [C3D4、C3D8、C3D10 混合](../examples/personal-v1/external-dual-mixed.inp) | 277 / 130 | 30000 | −30000.001 | 1288.197、1288.903、1574.819 |

各杆长 100 mm、截面 100 mm²，材料分界在 50 mm。混合算例为三根独立杆，每根各承担 10000 N。按各段 FL/(EA) 计算的界面和端部位移为 0.025、0.075 mm，三组静力实算均一致。由分段位移梯度反算轴向应力 100 MPa。详见[独立复算](../../outputs/Vibe-Engineering-CE/Personal-V1-B13/verify/review.md)、[最终六份作业](../../outputs/Vibe-Engineering-CE/Personal-V1-B13/integrated/evidence/ce-v1-29nrjh17/external-materials.json)和[重启记录](../../outputs/Vibe-Engineering-CE/Personal-V1-B13/integrated/evidence/ce-v1-29nrjh17/external-materials-restart.json)。

每个单元必须恰好分配一次，支持 1–64 行材料。直边二阶三角面按三个中间节点等分均布合力，四边形按双线性形函数做 2 × 2 高斯积分。前后端与恢复过程检查重复连接和中点共边关系。服务端额外检查六面体与二次四面体的中心、角点和积分点。新增反例覆盖角点均合格而内部翻转的六面体。采样检查无法证明任意位置的雅可比恒正，也无法排除任意几何穿插。未验证异类网格过渡连接、曲边外部网格绑定或自动 CAD 映射。详见[网格与载荷专项](../../outputs/Vibe-Engineering-CE/Personal-V1-B13/external/review.md)。

## 4　联合验收与回归

- [中控记录](../../outputs/Vibe-Engineering-CE/Personal-V1-B13/verified.json)及[复查脚本](../../outputs/Vibe-Engineering-CE/Personal-V1-B13/verify_b13.py)核对 8 个 STEP 网格、7 个新作业的请求号、票据、运行身份、求解器和输入输出摘要。逐份从原始 INP 重建求解输入。编辑与映射本身无求解，实际运行均由用户确认路径触发。
- [5 份便携包](../../outputs/Vibe-Engineering-CE/Personal-V1-B13/restore/final.md)在同机独立目录完成打包、恢复、复核和 API 回读。25 份工程文件逐字节一致。第二台物理设备与真实断电未验。
- [界面对照日志](../../outputs/Vibe-Engineering-CE/Personal-V1-B13/integrated.log)记录 1440 × 900 下的 V1 核对。关系图、方案展开、项目中心与分屏逐像素相同。表格有 40 个像素差异，最大通道差为 2，在原有阈值内。新增窗口按原型布局、控件和操作复核，另验窄屏，未作新增窗口逐像素一致声明。
- [Python 回归](../../outputs/Vibe-Engineering-CE/Personal-V1-B13/test-totals.json)按用例去重 2919 项通过。首轮 2826 项中通过 2815 项，跳过 10 项，旧版重放恢复 1 项失败。单项和[457 项复测](../../outputs/Vibe-Engineering-CE/Personal-V1-B13/focused.log)均通过，含 93 项新增用例。另以[固定数值环境](../../outputs/Vibe-Engineering-CE/Personal-V1-B13/reference.log)和[硬链接测试](../../outputs/Vibe-Engineering-CE/Personal-V1-B13/links.log)补齐跳过的 10 项。前端 [33 项 Node 测试](../../outputs/Vibe-Engineering-CE/Personal-V1-B13/node.log)、[19 项 Playwright 回归](../../outputs/Vibe-Engineering-CE/Personal-V1-B13/playwright.log)、[工作台复验](../../outputs/Vibe-Engineering-CE/Personal-V1-B13/ui.log)和[几何与求解联调](../../outputs/Vibe-Engineering-CE/Personal-V1-B13/handoff.log)通过。Ruff 检查、格式、后端严格类型检查及构建通过。构建仍有大文件提示。

## 5　从 CE 根目录复现

使用已配置的本机工具和新建目录。`v1-freeform-modal` 会先运行映射与重启核验，再以保存的支承显式提交模态。

```powershell
$py = (Resolve-Path .\.venv\Scripts\python.exe).Path
$env:VE_PERSONAL_KIT = 'E:\VibeCAE\vibe-engineering-docs\docs\personal-v1'
$env:VE_V1_GMSH = 'E:\VibeCAE\Vibe-CAE\build\gmsh-local'
$env:VE_STEP_GMSH = $env:VE_V1_GMSH
$env:VE_V1_CCX = 'E:\VibeCAE\.local\CalculiX\2.24\ccx.exe'
$env:VE_V1_EVIDENCE = Join-Path $env:TEMP ("ce-b13-" + [guid]::NewGuid())
$env:VE_V1_DIST = Join-Path $env:VE_V1_EVIDENCE 'dist'
$env:V1_SHOTS = Join-Path $env:VE_V1_EVIDENCE 'shots'
$env:VE_FREEFORM_FIXTURES = Join-Path $env:VE_V1_EVIDENCE 'fixtures'
$gmsh = Join-Path $env:VE_V1_GMSH 'Scripts\python.exe'
& $gmsh -ISB -X utf8 tests/live/v1-freeform-fixtures.py $env:VE_FREEFORM_FIXTURES
npm --prefix frontend run build -- --outDir $env:VE_V1_DIST
& $py -B -X utf8 tests/live/v1-suite.py v1-step-edit v1-step-flow v1-freeform-modal v1-external-materials
$export = Get-ChildItem $env:VE_V1_EVIDENCE -Filter external-materials.json -Recurse -File
& $py -B -X utf8 tests/live/v1_external_dual.py $export.DirectoryName
```
