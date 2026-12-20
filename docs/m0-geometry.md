# M0 第 2 项 · 初期 OCC 替代样件

> **后续实测已解除原生件阻塞。** [SolidCraft 主路径与验收记录](m0-native.md)另有两份可重开的设计和直接导出的 STEP。本页只记录先行联调件。

2026-12-19 在 Windows 本机实测，**部分通过**。独立 Gmsh 进程成功生成并重新导入两版公开固定件。SolidCraft 原生改参、保存重开、原生件与 STEP 配对仍阻塞。两版固定 STEP 供八孔选面和网格联调，不能据此宣布真实端盖验收通过。

依据为 `E:\VibeCAE\vibe-engineering-docs\docs\产品文档源文件` 的《两阶段开发路线》§2、《MVP 开发计划》§3 和 §6.2、《第一版开工终审》§3–4、《产品需求文档》§5，尤其 §5.1–5.2。

## 原生路径的核查

本轮按名称检查了 PATH、Windows 已安装程序登记、C/D 盘程序目录、用户程序与开始菜单、下载目录和 `E:\VibeCAE` 下可用的工具及样件。未找到可直接执行的 SolidCraft 原生程序或与下述尺寸匹配的可编辑端盖模板。

找到了 SolidCraft 0.64.0 离线 Web 编辑器。原型目录 `outputs\Vibe-Engineering-个人开源版\SolidCraft\PACKAGING.txt` 说明其宿主负责保存恢复，提供的官方示例为 Sample Plate。本机 `tmp\ve-personal\solidcraft-web-0.64.0.zip` 的 SHA-256 为 `bc4d073736ed448d3a3ff8fd1316cdfcf9010a344756d82b77327a1a8480e26a`，与打包说明吻合。压缩包内按文件名未见端盖模板。本次仅做本机命令行验证，未验证浏览器宿主中的端盖设计往返。

解除阻塞还需可编辑的同源端盖和经验证的 SolidCraft 保存、恢复与导出路径。分别保留两版原生件，重开后检查驱动参数，再逐版导出 STEP、复测尺寸和体积并确认文件配对。当前 `geometry.json` 仅记录生成来源、测量值与摘要，`native_design` 留空。

## 固定件与检查方法

独立环境为 Python 3.12.10、Gmsh 4.15.2、Open CASCADE 7.8.1。脚本按毫米构造圆盘，外半径 60，中心通孔半径 12，底板从 z=0 到 6。八个半径 4 的安装通孔在半径 50 的分布圆上，H01 位于 (0, 50)，正视图顺时针每 45° 一个。H04 读回中心为 (35.355339, −35.355339)。八条矩形筋从正 Y 轴顺时针偏 22.5° 起均布，径向 18 到 40，z=6 到 12，唯一变更为切向宽度从 4 增至 5。

1. 每版单独布尔切孔、融合筋体、写出 STEP。清空模型后，检查 STEP 几何上下文实际引用的毫米长度单位，在毫米目标单位下重新导入。该单位检查仅覆盖本脚本的 OCC 单件导出格式。
2. 核对单实体、包围盒、52 个表面和 10 个圆柱壁。按轴线位置、两向直径、轴向范围和整圆柱壁面积复核中心孔、外周及 H01–H08。此处只检查几何，网格支承覆盖须独立复核。
3. 逐条提取筋顶面的四个角点，投影至径向与切向，核对端点、两侧位置和高度。`measured_rib_widths_mm` 保存 8 个实测宽度，`rib_mm` 为平均值保留六位小数。STEP 尺寸属于测量值。
4. 用解析式 `V = 6π(60² − 12² − 8×4²) + 8×22×6×w` 核对 OCC 读回的实体体积。示例铝 E=70000 MPa，ν=0.33，ρ=2700 kg/m³，即 2.70×10⁻⁹ t/mm³。按 `m = V × 2700 / 10⁹` 得到 kg，并与理论质量比较。示例质量只用于联调，不写入设计质量预算。

固定件几何检查取绝对允差 10⁻⁵ mm、10⁻⁵ mm²、10⁻⁵ mm³，质量折算允差 2.7×10⁻¹¹ kg。该阈值仅用于同一解析几何的读写一致性。独立工程参照、网格质量偏差、频率容差与振型配对须另行约定。

| 修订 | 实体数 | 实测筋宽 mm | 回读体积 mm³ | 理论体积 mm³ | 体积绝对误差 mm³ | 折算质量 kg |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| R04 | 1 | 4.000000 | 66955.322106882 | 66955.322106881 | 1.15×10⁻⁹ | 0.180779369689 |
| R05 | 1 | 5.000000 | 68011.322106884 | 68011.322106881 | 3.49×10⁻⁹ | 0.183630569689 |

八条筋加宽 1 mm 的理论增量为 1056 mm³、2.8512 g。两版按回读体积折算的质量与理论值之差均小于 10⁻¹⁴ kg。每条筋的实测宽度和逐孔几何数据保存在回读记录中。

## 样件与实际记录

网格联调采用 `E:\VibeCAE\tmp\m0next01\geo` 首跑文件。目录中保留了当次生成脚本副本与 `geometry.json`，脚本 SHA-256 为 `f8a4ce72e8ae9fd805f43759ae81f554ede8f6781e6a7e16c3ab9430c1ddcfab`。首跑计时 0.723 秒。随后加强单位引用、质量和输出路径检查，改用整圆柱壁面积反算半径，避免包围盒公差外扩影响记录。最终脚本在新目录 `geo\中文 路径复验` 复跑，计时 0.577 秒。计时从开始加载 Gmsh 到两版回读结束，不含人工工时。

| 批次 | 文件 | SHA-256 |
| --- | --- | --- |
| 网格联调 | R04.step | `3713162264118d102647461d3b0f55c3ad772889b7f7d0b23ea1ea106961fd65` |
| 网格联调 | R05.step | `682782c14989aece5fe6a78ad750fc3597dab7fc739e41a90d407d4413e7fe25` |
| 中文路径复验 | R04.step | `3ade90824cd703cbd57acd390498c3971be00e00132720a58eebdb6d4ac49c5f` |
| 中文路径复验 | R05.step | `10215d3d1db0e69a7c9ee58430b70af37b25ee0f50c4b4cfd713b48be0f9a781` |

最终脚本又直接回读了首跑两版原文件，核对了两批的文件摘要、体积及质量。STEP 头部带导出时间，两次同版的 `DATA;` 之后内容逐字节相同。后续联调仍须引用实际输入文件的完整 SHA-256。复核记录在 `geo\中文 路径复验\check.json`。

实机反例均使用临时副本。将 R04 当作 R05 或反向读取均因体积不符被拒绝。改为米制、断开长度单位引用和改动外径均被拒绝。包含多个单位上下文的双实体文件在单位检查处停止。另将 1 mm 立方体加入 R04 同一毫米上下文，回读得到两个实体，在单实体检查处停止，见 `multi-solid-check.json`。

## 复跑

从 CE 根目录执行。输出位置必须为默认工作区外的新目录，已有目录拒绝覆盖。Gmsh 仅由独立命令加载。下列命令已在中文空格路径复跑。重复指定已有输出目录时退出码为 2。CE 自带环境的 8 项单测均通过。

```powershell
$python = (Resolve-Path '..\Vibe-CAE\build\gmsh-local\Scripts\python.exe').Path
$out = Join-Path $env:TEMP ('M0 端盖 ' + [guid]::NewGuid().ToString('N'))
& $python -B -X utf8 scripts\m0_geometry.py --out $out
if ($LASTEXITCODE -ne 0) { throw '端盖回读失败' }
$report = Get-Content -Raw -Encoding UTF8 (Join-Path $out 'geometry.json') | ConvertFrom-Json
foreach ($item in @($report.revisions.R04, $report.revisions.R05)) {
    $hash = (Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $out $item.step)).Hash
    if ($hash -ne $item.step_sha256) { throw 'STEP 摘要不一致' }
    $item | Select-Object step, unit, solids, rib_mm, volume_mm3, mass_kg, volume_error_mm3
}
.\.venv\Scripts\python.exe -B -m pytest -q tests\unit\test_m0_geometry.py
```

失败时检查标准错误与输出路径。重试另选空白位置，保留已有样件与历史记录。本轮未签署、提交或运行求解，未核验两版真实生产几何、独立参照模型和六阶结果。
