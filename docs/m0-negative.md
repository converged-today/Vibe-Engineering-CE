# M0 · 前端盖 R04 与 R05 实算后的回读反例

依据本地 `E:\VibeCAE\vibe-engineering-docs` 的《两阶段开发路线》§2、《MVP 开发计划》§3、§6.1、§6.2 第 2–3 项、《第一版开工终审》§2–4、《产品需求文档》§3.2、§4、§5 及《工程空间与工作页》的原运行查证规则。2026-12-19 对公开端盖两次 CalculiX 2.24 运行做只读核对。两份原包均带 `PYTEST-SIMULATION-ONLY (no engineer sign-off)` 标记，使用模拟确认，未经工程师签署。

## 实测

两份原包六阶回读均与各自的 `result.json` 一致。两个独立工作区的作业号同为 `J20261219-001`，查证必须区分修订、运行号、复核输入和当次结果。

| 修订及运行 | 每阶覆盖节点数 | 同次 DAT 第 1 至 6 阶频率（Hz） |
| --- | ---: | --- |
| R04 · `Rztnykz9i` | 10,650 | 5778.733、10408.07、10409.34、16889.87、16892.49、19494.90 |
| R05 · `Rc5fj00ri` | 10,647 | 5723.870、10373.79、10383.07、16827.91、16834.20、19483.16 |

每个方向 6 个单包反例、6 个跨版反例，共 24 份独立副本。每次故障注入后先记录副本全部文件的 SHA-256，再调用 `readback`。每次均按预期退出 1，标准输出为空，读回前后的副本摘要一致。两份原始 `review` 目录各 31 个文件的 SHA-256 逐一未变。实测报告见 [R05 副本混入 R04](E:/VibeCAE/tmp/ce-r05/neg01/R05-from-R04/report.json) 和 [R04 副本混入 R05](E:/VibeCAE/tmp/ce-r05/neg01/R04-from-R05/report.json)。

### 单包反例

两版分别执行下表。六类副本的 `model.dat` 和 `raw.json` 均保持原值。第四阶缺场时，R04 的 16889.87 Hz 和 R05 的 16827.91 Hz 可从各自 DAT 查回。

| 副本 | 仅改变的内容 | 回读提示 |
| --- | --- | --- |
| `wrong-run` | 请求其他运行号，文件不变 | 本包无指定运行 |
| `missing-index` | 发布清单移除第 4 阶 | 振型缺阶 [4]，保留同次 DAT 六阶表 |
| `missing-frd` | 从原始 FRD 移除整个第四阶结果块 | 原始材料已变化，保留原始频率记录，FRD 缺阶 [4] |
| `missing-vtu` | 从 VTU 移除第四阶向量、有效掩码和模长数组 | VTU 文件摘要不符，VTU 缺阶 [4] |
| `missing-field` | 让发布清单指向按新内容命名的缺场 VTU，完整旧文件仍在 | 第 4 阶 VTU 缺场或缺节点 |
| `broken-submission` | 向冻结提交物 `work/v001/.submission/model.inp` 追加测试注释 | 输入与冻结源重建结果不符 model.inp |

### 双向混用反例

先验证两份原包，向目标副本复制另一修订的数据。R04 和 R05 互换角色后重复执行。

| 副本 | 故障注入 | 两个方向的拒绝原因 |
| --- | --- | --- |
| `mixed-dat` | 只换 `model.dat` | 原始材料已变化 |
| `mixed-frd` | 只换 `model.frd` | 原始材料已变化 |
| `mixed-dat-index` | 换 DAT 和副本 `raw.json` 内的 DAT 摘要、六阶读数 | 第 1 阶与 DAT 显示值或单位不符 |
| `mixed-frd-index` | 换 FRD 和副本 `raw.json` 内的 FRD 摘要 | 第 1 阶 FRD 频率不符 |
| `mixed-metrics` | 仅换另一运行的 `metrics.json` | 提取结果并非指定运行或单位 |
| `mixed-vtu` | 保留原场，另复制外来 VTU，按其正确摘要名改发布引用 | VTU run_id 不符 |

另核对了 5 种调用错误。第二包参数不全、运行号不符、复核摘要不符、重复使用同一修订以及输出目录已存在时均停止，未覆盖旧副本。用原有单包命令重跑 R04，报告与原包 `negative.json` 逐行一致。

## 复现

在 CE 根目录新开 PowerShell 会话，使用[模态联调环境](m0-modal.md)中的参考解释器与固定基线。下例只读取上述两个自动化回归包。输出目录由脚本新建。

```powershell
$base = 'E:\VibeCAE\tmp\ce-r05\neg01'
[System.IO.Directory]::CreateDirectory($base) | Out-Null
$env:PYTHONPATH = 'E:\VibeCAE\tmp\m0next01\ref\backend'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:TMP = $env:TEMP = $base
$py = (Resolve-Path ..\Vibe-CAE\.venv\Scripts\python.exe).Path
$root = 'E:\VibeCAE\outputs\Vibe-Engineering-CE'
$r04 = "$root\M0-20261219-Rztnykz9i\review"
$r05 = "$root\M0-20261219-Rc5fj00ri\review"
$sha04 = 'b62c51b08ceca5a8a807c636885c21bbf4ea96c78ee2635d51d0fb8a563fd05e'
$sha05 = 'a4192d47831ce52f4cc537c2518cf8d97ef0329f571c7c8976ecb39d89ac2f41'
$out05 = Join-Path $base ("R05-" + [guid]::NewGuid().ToString('N'))
$out04 = Join-Path $base ("R04-" + [guid]::NewGuid().ToString('N'))
& $py -B -X utf8 tests/live/r04_negative.py --review $r05 --run-id Rc5fj00ri --sha256 $sha05 --other-review $r04 --other-run-id Rztnykz9i --other-sha256 $sha04 --out $out05
if ($LASTEXITCODE -ne 0) { throw 'R05 回读反例未全部通过' }
& $py -B -X utf8 tests/live/r04_negative.py --review $r04 --run-id Rztnykz9i --sha256 $sha04 --other-review $r05 --other-run-id Rc5fj00ri --other-sha256 $sha05 --out $out04
if ($LASTEXITCODE -ne 0) { throw 'R04 回读反例未全部通过' }
```

省略全部三个 `--other-*` 参数可沿用单包命令和原报告格式。脚本只调用 `m0_modal.py readback`，报告写到标准输出。全部指定检查通过才返回 0。副本含故意损坏的数据，仅供测试。本轮没有签署或重新求解。跨修订实算文件的混用检查不能替代同输入两次重跑的 Flow 回归、人工复核、独立参照或振型配对验收。
