# M0 第 3 项 · 两版固定 STEP 的八孔支承与实体网格

> [后续 SolidCraft 实测](m0-native.md)另用原生设计导出的两版 STEP 重跑了全部用例。本页数字仅适用于先行 OCC 样件。

2026-12-19 在 Windows 本机用 Python 3.12.10、Gmsh 4.15.2 独立进程实测。**两版公开固定样件均定位 8/8，能导出 C3D10 网格。** 每版各跑六种输入，共 12 次，含预期阻断。输入来自第 2 项的 Gmsh OCC 固定 STEP，原生设计为待验证。仅记录联调结果，不作为端盖工程放行依据。

依据为本地 `vibe-engineering-docs` 当前《两阶段开发路线》§2、《MVP 开发计划》§3 第 3 项与 §6.2、《第一版开工终审》§3–4、《产品需求文档》§5 的选区与有效输入要求。

## 复跑

从 CE 根目录运行。可复用第 2 项已有的两版独立 STEP，或用以下命令重建公开样件。只向新目录写入。每次启动脚本前固定解释器路径，CE 服务与测试进程均不加载 Gmsh。

```powershell
$env:PYTHONUTF8 = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$python = (Resolve-Path ..\Vibe-CAE\build\gmsh-local\Scripts\python.exe).Path
$base = Join-Path (Resolve-Path ..).Path ("tmp\八孔 复跑 " + [guid]::NewGuid().ToString('N'))
$geo = Join-Path $base 'geo'
& $python scripts/m0_geometry.py --out $geo
if ($LASTEXITCODE -ne 0) { throw "样件生成失败" }
foreach ($rev in 'R04','R05') {
    $step = Join-Path $geo "$rev.step"
    $out = Join-Path $base "mesh\$rev"
    & $python scripts/m0_mesh.py --step $step --out $out
    if ($LASTEXITCODE -ne 0) { throw "$rev 网格失败" }
    $data = Get-Content "$out\mesh.json" -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($data.coverage -ne '8/8' -or $data.step_sha256 -ne (Get-FileHash $step).Hash) {
        throw "$rev 覆盖或 STEP 摘要不符"
    }
    foreach ($case in 'same-name','symmetric','missing-h04','split-h01','split-missing-h04') {
        $dir = Join-Path $base "cases\$rev\$case"
        & $python scripts/m0_mesh.py --step $step --out $dir --case $case
        $rc = $LASTEXITCODE
        $check = Get-Content "$dir\check.json" -Raw -Encoding UTF8 -ErrorAction Stop | ConvertFrom-Json
        if (Test-Path "$dir\mesh.json") { throw "试验分支不应发布网格" }
        if ($case -in 'same-name','split-h01') {
            if ($rc -ne 0 -or $check.coverage -ne '8/8') { throw "$rev $case 映射失败" }
        } else {
            if ($rc -ne 2 -or $check.elements -or $check.supports) { throw "$rev $case 未阻断" }
            if ($case -eq 'symmetric') {
                if ($check.status -ne '待确认' -or $check.ambiguous.Count -ne 6) { throw '镜像误配' }
            } elseif ($check.coverage -ne '7/8' -or $check.missing -notcontains 'H04') {
                throw '未定位 H04'
            }
        }
        if ($case -like 'split-*' -and $check.faces.H01.Count -ne 2) { throw '未拆分 H01' }
    }
}
.\.venv\Scripts\python.exe -m pytest -q tests/unit/test_m0_mesh.py
```

`--step` 仅支持本轮毫米制 OCC STEP。脚本比对读取前后的 SHA-256，拒绝已有输出目录。正常模式成功时写 `mesh.json`。孔位缺失或映射歧义时只写 `check.json`，返回码 2，无节点、单元及支承集。其余格式或质量错误以非零码退出，核查错误后另选新目录重跑。试验模式均只写 `check.json`，不会替换原始 STEP 或正式联调网格。

## 从孔位到节点

1. 以毫米制单实体的边界为准，检查面向上只邻接该实体。H01 在 (0, 50)，其余沿半径 50 mm 的分布圆顺时针每 45° 一个。对圆柱面取三组参数点，按曲率、法向与 Z 轴关系、内壁法向反推的轴心筛选半径 4 mm 的孔壁。按轴心归组，核对 z=0 至 6 mm 和整壁面积 48π mm²。位置容差 0.00001 mm，面积相对容差 0.000001。面标签只在当前导入实例内解释。
2. 全局目标尺寸 6 mm，距孔壁 1 mm 内目标 2.5 mm，在 7 mm 处过渡到全局尺寸。生成十节点直边四面体，按实测坐标在六个中间节点中分别唯一匹配边 12、23、31、14、24、34 的中点，容差 0.0000001 mm。角点后的顺序据此写为 CalculiX C3D10。直边近似使孔壁棱边中点位于弦上，仅按半径筛节点会漏约束。
3. 用角点索引建立四面体邻接，去除内部共用侧。每片 CAD 面的每个六节点三角形必须对应唯一外侧，核对全部六个节点和 CAD 面含边界的节点全集。禁止重复单元、重复引用单元侧及跨孔共享节点。拆面接缝节点在孔内去重。每次换版重新生成映射，不继承旧确认。
4. `faces.H01[].tag` 是 CAD 面号，`sides` 每项为单元号与 S1–S4 的组合。`supports.H01` 为该孔整壁的升序节点集，H02–H08 同理。`fixed_dofs` 指定三个平移自由度，实际约束写入由后续输入脚本执行。网格中仅保留实体单元及其引用节点。

## 本次实测

| 版本 | 覆盖 | 节点 | C3D10 | CAD 体积 mm³ | 网格体积 mm³ | 体积偏差 | 最小 SICN | 最小 det J |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| R04 | 8/8 | 10,726 | 5,319 | 66,955.322 | 67,051.740 | +0.1440% | 0.17655 | 3.72897 |
| R05 | 8/8 | 10,726 | 5,318 | 68,011.322 | 68,107.740 | +0.1418% | 0.06785 | 4.08534 |

两版各有 606 个受约束单元侧、391 个角点、997 个边中点，共 1,388 个支承节点。各孔 76 侧、49 角点、125 边中点，H06 为 74 侧、48 角点、122 边中点。已另从导出四面体重建外侧，按圆柱角点独立重查单元号与侧号、边中点、最终节点集。两版均一致。

| 试验 | 对实际导入模型做的变更 | 两版共同结果 |
| --- | --- | --- |
| `same-name` | 在内存中给所有边界面同名 Mount | 8/8，按几何唯一定位，未依赖名称 |
| `symmetric` | 故意移除左右基准，保留 X 镜像候选 | 2/8，仅 H01、H05 可确定。H02、H03、H04、H06、H07、H08 待人工核对方向并重选，阻断 |
| `missing-h04` | 在内存中布尔填平 H04，复核体积增加 96π mm³ | 7/8，定位 H04，须恢复几何，阻断 |
| `split-h01` | 在 z=3 mm 用 OCC 圆曲线分割 H01 柱壁 | 9 片面仍为 8/8。H01 两片合计 92 侧、57 角点、149 边中点 |
| `split-missing-h04` | 实际拆分 H01，再从选区移除 H04 | 共 8 片面仍为 7/8，定位 H04，须补选整壁，阻断 |

本机联调目录为 `E:\VibeCAE\tmp\m0next01`。原件在 `geo`，交接文件为 `mesh\R04\mesh.json` 和 `mesh\R05\mesh.json`。最终复跑使用中文、空格路径和字节相同的 STEP 副本，网格摘要与交接件逐版一致。12 次子进程合计约 8.84 秒，记录在 `mesh\复验 01\summary.json`。该记录的 `holes` 数组依次为面数、单元侧数、角点数、边中点数、去重节点数。重新导出 STEP 时文件头可能随时间改变，须按当次输入重新核对摘要。

| 文件 | 本次 SHA-256 |
| --- | --- |
| `R04.step` | `3713162264118d102647461d3b0f55c3ad772889b7f7d0b23ea1ea106961fd65` |
| `R04/mesh.json` | `497efe7c72d5e93f8c46edb90d781ee08427d9858275d7c7f81d0e9f5bdc2020` |
| `R05.step` | `682782c14989aece5fe6a78ad750fc3597dab7fc739e41a90d407d4413e7fe25` |
| `R05/mesh.json` | `ded5e3df0620e9939278a13e146e516cfb00a915d955e9ed0566fc8494f8aae1` |
| `scripts/m0_mesh.py` | `ae594f26021a0702d96bd84c8b52d0858fa1ce1c701ee0ee2ff47fca3a3ea68e` |

**未验范围**　同名与对称试验验证本机导入后的消歧逻辑，尚未验证原厂 CAD 标签跨版本保留。脚本仅阻断非正或非有限的质量值。R05 最小 SICN 较低，正式使用前仍须复核局部网格质量、离散误差与收敛性。本次未签署、未启动求解，未做独立工程参照、振型配对与六阶验收。
