# 独立参照计算前的本机准备

依据 `E:\VibeCAE\vibe-engineering-docs` 的《两阶段开发路线》§2、《MVP 开发计划》§3、§6.2 第 1–2 项及《第一版开工终审》§3。本文供开发者本机复验，不放入参照材料目录。

**约定时点**　R04、R05 的开发回归都已经发生，使用模拟复核。独立工程师尚未建立参照模型。请在首次独立参照计算前，人工约定软件版本、总质量和频率容差及单位、振型配对与近重根处理方法，并按实际日期留证。不得倒签，也不能把补填的条件当作此前开发回归已有的验收约定。

## 生成材料

在 CE 根目录使用 Python 3.12 标准库运行。下面两份复核摘要对应本机已核对的回归输入，换包后应重新取得对应摘要。输出目录须尚不存在，父目录须存在。

```powershell
$root = 'E:\VibeCAE\outputs\Vibe-Engineering-CE'
$r04 = "$root\M0-20261219-Rztnykz9i\review"
$r05 = "$root\M0-20261219-Rc5fj00ri\review"
$sha04 = 'b62c51b08ceca5a8a807c636885c21bbf4ea96c78ee2635d51d0fb8a563fd05e'
$sha05 = 'a4192d47831ce52f4cc537c2518cf8d97ef0329f571c7c8976ecb39d89ac2f41'
$base = 'E:\VibeCAE\tmp\ce-r05\ref01'
[System.IO.Directory]::CreateDirectory($base) | Out-Null
$out = Join-Path $base ('独立参照 ' + [guid]::NewGuid().ToString('N'))
.\.venv\Scripts\python.exe -B -S -X utf8 scripts/m0_reference_request.py --r04 $r04 --sha04 $sha04 --r05 $r05 --sha05 $sha05 --out $out
if ($LASTEXITCODE -ne 0) { throw '材料准备失败' }
Get-ChildItem -LiteralPath $out -File | Get-FileHash -Algorithm SHA256
```

脚本核对各自的复核摘要、冻结源摘要、修订、原生件与 STEP 关联、材料、单位、无外载、八孔支承记录及请求。两份几何清单的生成时刻可以不同。两版必须来自同一模板和同一对原生件。为排除自定义文件头携带额外资料，只接受本次已核对的两份公开 STEP 字节。其他导出版本需独立核实，不按同名文件放行。

只输出 `R04.step`、`R05.step`、`建模要求.md`、`约定.json`。中文要求取自固定的物理建模条件，孔位按名义尺寸给出。工程师自行确定约束区域、离散方案和输入，避免复用自动选面与输入生成逻辑。先核对同版材料、单位、实际支承和总质量，再按约定比较振型与配对频率。原始输出显示精度单独核查。

输出不含选面结果、计算网格、求解输入文件、运行号、实算频率、设计质量或结果文件。脚本不调用外部软件，不联网，不发送材料，不签署、不求解、不发布。

## 2026-12-19 隔离实测

`E:\VibeCAE\tmp\ce-r05\ref01\独立参照 03` 为独立测试目录。四个文件的 SHA-256 如下。

| 文件 | SHA-256 |
| --- | --- |
| R04.step | `fee62ccb2a84cd143eaf54515682b0da2bac02edb36b434b6445f312a194ebe9` |
| R05.step | `14d1fcdc13a462ad19a24eb3f6b04b3d4e6d9ec35d4b7384a25868ffb5072804` |
| 建模要求.md | `6abbeec0b857c4d3ecdb34d695dbad66dc2d4cd9511068bb6de4f3d27c346d2a` |
| 约定.json | `a5ca3759fe6adae53aa9d48a158babac0c36467635e73d6a8ceb36b141947103` |

两份 STEP 与来源逐字节一致。两份文本中未发现已有运行标识、频率值、质量值或自动生成文件摘要。约定的 24 个填写项均为“待定”。互换修订、错误摘要及已有同名目录均拒绝，两个 `review` 原目录各 31 个文件摘要未变。

`.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider tests/unit/test_m0_reference_request.py` 覆盖 17 项合成回归，包括重算摘要后改动条件、缺 H04、误换来源、第三方 STEP、受保护路径和写入中断。未完成独立建模、人工约定、质量或模态参照比对。
