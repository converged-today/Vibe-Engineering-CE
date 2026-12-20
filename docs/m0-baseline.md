# M0 第 1 项 · 既有后端基线

2026-12-19 在 Windows 11 上复跑 v2.7《MVP 开发计划》第 6.3 节列出的八个后端测试文件，**112 项通过，未跳过任何测试**。本记录仅覆盖参考项目 `Vibe-CAE`。CE 的新增模块单独测试。

## 复验范围

| 检查 | 通过数 | 核对内容 |
| --- | ---: | --- |
| 需求判定、工程命令与复核 | 43 | 仅整项通过仍缺逐指标证据，未确认或输入变化时阻止求解 |
| 单件往返、助手计划、MCP | 61 | 合成 CAD 文件、离线计划与本地协议，未调用外部模型 |
| CalculiX 薄板模态 | 2 | 合成悬臂薄板实算，检查签署后输入、四阶振型、报告和对比 |
| Gmsh 网格与支架静力 | 6 | 独立进程读取公开 STEP，检查选面、C3D10、复核和 CalculiX 实算 |

参考仓库 `main` 有 4 个已修改文件和 4 个未跟踪文件。本次通过 `git archive` 固定到 `1ebfc9389911adbdcca30e4f5427ee58e4ec883c`，排除工作树改动。使用已有 Python 3.12.10 环境，pytest 9.2.0、Pydantic 2.14.4、NumPy 2.5.5、PyVista 0.49.3、CalculiX 2.24、Gmsh 4.15.2。

## 薄板回读

作业 `J20261219-001`，运行 `R8ou84o_a`。逐行核对 `run/R8ou84o_a/ccx/model.dat` 的频率与 `results/metrics.json`，四阶依次为 85.58245、535.4066、814.3793、828.5431 Hz。测试还检查了 VTU 的节点数量和四阶归一化振型。以下为该次运行的 SHA-256。

| 文件 | 摘要 |
| --- | --- |
| `ccx.exe` | `169fd8aa08231db949e8e68ab7cbf84c3b6d477638bf154593ab085936270f71` |
| 工作版和运行副本 `cantilever_modal.inp` | `6b0cf929ff0da5511b1a5609bf4eb38416c870dc7c99fc46f587540540c685ef` |
| 确认记录、冻结提交物和实际求解输入 `model.inp` | `ab0290ce12501e7d33766c98935219ac8ce22b3373f1e94a11218772d03a26a2` |

## 复跑

在包含 `Vibe-CAE` 的父目录新开 PowerShell 会话，复跑后关闭该会话以免影响后续环境变量。使用已有的参考项目虚拟环境、独立 Gmsh 解释器和本地求解器，其他机器按实际位置指定路径。测试在临时目录生成独立工作区，运行号会变化。

```powershell
$repo = (Resolve-Path .\Vibe-CAE).Path
$python = "$repo\.venv\Scripts\python.exe"
$env:CCX_EXECUTABLE = (Resolve-Path .\.local\CalculiX\2.24\ccx.exe).Path
$env:PYTHONUTF8 = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$scratch = Join-Path (Get-Location) ('tmp\vece-m0-' + [guid]::NewGuid().ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Path $scratch -ErrorAction Stop | Out-Null
$env:TEMP = $env:TMP = $scratch
$env:MPLCONFIGDIR = "$scratch\mpl"
git -C $repo archive --format=zip --output "$scratch\source.zip" 1ebfc9389911adbdcca30e4f5427ee58e4ec883c backend tests templates pyproject.toml uv.lock
Expand-Archive -LiteralPath "$scratch\source.zip" -DestinationPath "$scratch\source"
$env:PYTHONPATH = "$scratch\source\backend"
Push-Location "$scratch\source"
try {
    & $python -m pytest --basetemp "$scratch\flow" tests/unit/test_verification.py tests/integration/test_verification_tools.py tests/integration/test_review_gate.py tests/integration/test_cad_part_exchange.py tests/integration/test_agent_plans.py tests/integration/test_mcp_server.py
    & $python -m pytest --basetemp "$scratch\modal" -m calculix tests/integration/test_modal_benchmark.py
    $env:VIBECAE_GMSH_PYTHON = "$repo\build\gmsh-local\Scripts\python.exe"
    & $python -m pytest --basetemp "$scratch\mesh" -rs tests/integration/test_mesh_geometry.py
} finally {
    Pop-Location
}
```

## 后续实机验证

本机命令路径和安装登记中未找到可直接启动的 SolidCraft，尚未核实其原生件保存、重开与两版 STEP 导出。下一步需要同源前端盖 R04、R05 和独立参照，分别验证八孔定位、漏孔阻断和六阶模态。薄板的 5% 误差限只适用于该薄板基准。外部 AI CLI 的隔离与取消也待另验。
