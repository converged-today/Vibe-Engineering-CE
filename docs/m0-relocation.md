# M0 公开端盖的本机离线移位回归

按 `E:\VibeCAE\vibe-engineering-docs` 开发文档库中《MVP 开发计划》§3、§6.2 第 3–4 项、《第一版开工终审》§2–4 和 PRD §5，本次只核验含中文和空格的路径中能否重开同次证据。样件及基线见 [M0 原生件记录](m0-native.md)。原包的复核由 pytest 夹具模拟，无工程师签署。本次没有建模、划网、签署或启动求解。

## R04 复现

从 CE 根目录执行。R04 只接受下列公开包和 `tmp\m0next01` 下全新的 `rel02-` 前缀目录。前两项用 CE 的 Python，后两项用已有的 `..\Vibe-CAE\.venv` 及 `..\tmp\m0next01\ref\backend` 固定基线。审计需本机已有的 CalculiX 文件以核对摘要。

```powershell
$env:PYTHONUTF8 = '1'
$package = 'E:\VibeCAE\outputs\Vibe-Engineering-CE\M0-20261219-Rztnykz9i'
$out = 'E:\VibeCAE\tmp\m0next01\rel02-' + [guid]::NewGuid().ToString('N')
.\.venv\Scripts\python.exe -B tests\live\r04_relocation.py --package $package --out $out
Get-Content -LiteralPath "$out\relocation.json" -Raw -Encoding UTF8
```

脚本校验测试标记、模拟回执、运行及复核摘要，复制 `native`、`mesh`、`review` 和 `TEST-ONLY.txt` 至 `中文 移位回读` 子目录。每个只读命令退出后逐文件对照 SHA-256，最后重新核对整个原包。报告在副本外保存来源文件清单、四项输出和两份摘要比对结论。命令失败时查报告的 `error` 及标准错误，保留失败目录，核实原包或恢复指定基线后换新目录重试。放弃本次回归只需弃用本次输出目录，无需回写原包。

## 2026-12-19 R04 本机记录

运行 `Rztnykz9i`，复核 SHA-256 为 `b62c51b08ceca5a8a807c636885c21bbf4ea96c78ee2635d51d0fb8a563fd05e`。原包记录 Python 3.12.10、SolidCraft 0.64.0、Gmsh 4.15.2、CalculiX 2.24。移位回归使用 Python 3.12.10，Ruff 0.17.6 格式及静态检查、mypy 2.4.1 严格检查均通过。

| 只读入口 | 实测结果 |
| --- | --- |
| `m0_check_mesh.py` | R04 共 10,650 节点、5,258 个 C3D10，R05 共 10,647 节点、5,264 个 C3D10。两版各固定 1,408 个节点，含 1,012 个中间节点。同名和拆面均为 8/8，对称歧义为 2/8 待确认，缺 H04 为 7/8。 |
| `cad_mass.py inspect-m0` | R04 为 0.1807793696885785 kg，R05 为 0.18363056968857833 kg。缺设计材料修订与发布记录，两版均待发布，不可计入预算。 |
| `m0_modal.py readback` | 与原运行 `result.json` 完全一致。DAT 六阶为 5778.733、10408.07、10409.34、16889.87、16892.49、19494.90 Hz，各阶场覆盖 10,650 节点。 |
| `m0_audit.py` | 输出与原 `audit.json` 一致。另核对几何清单、R04 STEP、网格及实际提交 INP 与冻结源的摘要。 |

`E:\VibeCAE\tmp\m0next01\rel02-test01` 与 `rel02-test02` 两次均通过，四项输出一致。原包 58 个文件、副本 53 个文件均保持原摘要。第二次 `relocation.json` 的 SHA-256 为 `bb4cbe1e0889619e6f42fd29ab42671114ffc71f980edf3de80b1df6c38e5686`。

## R05 中文移位与 ZIP 回读

依据《MVP 开发计划》§3、§6.2，用同一份公开回归记录核对两条路径。R05 只接受固定包 `M0-20261219-Rc5fj00ri` 及其同级同名 ZIP。原包、用户指定的 ZIP 摘要与复核摘要分别校验，不能用其他运行补齐。R04 的源目录、运行号、复核摘要和输出目录限制保持不变。

```powershell
$env:PYTHONUTF8 = '1'
$package = 'E:\VibeCAE\outputs\Vibe-Engineering-CE\M0-20261219-Rc5fj00ri'
$out = 'E:\VibeCAE\tmp\ce-r05\relocation02\rel02-' + [guid]::NewGuid().ToString('N')
.\.venv\Scripts\python.exe -B tests\live\r04_relocation.py --package $package --out $out
Get-Content -LiteralPath "$out\relocation.json" -Raw -Encoding UTF8
```

1. 从原包复制 `native`、`mesh`、`review` 和 `TEST-ONLY.txt` 到 `中文 移位回读`，重验原生来源、网格、质量、同次六阶结果和技术审计。
2. 以固定 SHA-256 校验 ZIP，再将目录条目及 `manifest.json` 与原包文件名、逐文件摘要、运行号与复核摘要核对。按原包清单将每个校验通过的文件写入新目录 `中文 解压回读\fixture`，不使用 ZIP 内路径决定写入位置。原包的 `mesh.html`、`native/editor.html` 和两个锁文件不在压缩清单中。解压目录只使用 ZIP 的内容。
3. 从解压目录重新核验模拟回执、冻结输入、网格重放与审计记录，独立执行上述四个只读命令。将 `zip.results` 与移位副本的 `results` 全量比对。最后重新读取 ZIP 和文件摘要。缺项、错版、摘要不符或前后内容变化时保留失败目录，核实同次来源后在新目录重试。

### 2026-12-19 R05 本机记录

运行 `Rc5fj00ri`，Python 3.12.10。原包记录 SolidCraft 0.64.0、Gmsh 4.15.2、CalculiX 2.24。本次只读已完成的输出。原包 57 个文件，移位副本 53 个，ZIP 解压后 53 个清单条目和 1 个清单文件。全部摘要在核验前后保持一致。

| 证据 | SHA-256 |
| --- | --- |
| 复核记录 | `a4192d47831ce52f4cc537c2518cf8d97ef0329f571c7c8976ecb39d89ac2f41` |
| ZIP | `e7ca984634cce2d3ce85f19bcef20b43a1dfc888459d144a87182ef9c592405b` |
| 解压清单 | `933c33cb92c5f20be43755405366172c54d1b9aa73befe045428484d42df7148` |
| R05 STEP | `14d1fcdc13a462ad19a24eb3f6b04b3d4e6d9ec35d4b7384a25868ffb5072804` |
| R05 INP | `98aa7ed59f2044779e77c6b114c277d2e88bd8d7ee2284877e13589ff6f6eaba` |
| [移位与解压报告](E:/VibeCAE/tmp/ce-r05/relocation02/rel02-01/relocation.json) | `3524a98bb8472409b4a825fdabc1f373db8f1325ba330cefccecdc7908a21605` |

两条路径四项输出一致。R05 有 10,647 个节点、5,264 个 C3D10 单元，固定 8/8 孔壁共 1,408 个节点，含 1,012 个中间节点。设计质量 183.630570 g，网格积分质量 183.891065 g。缺 CAD 发布及材料修订，设计质量仍待发布，不计入预算。DAT 六阶为 5723.870、10373.79、10383.07、16827.91、16834.20、19483.16 Hz。每阶 FRD 与 VTU 均核对到 10,647 个节点。

另在本批隔离目录调用四个只读入口复验 R04 副本，结果与原记录一致。[兼容性与反例报告](E:/VibeCAE/tmp/ce-r05/relocation02/compat01/compat.json) 留有五项拒绝记录，分别为越界的 R04 输出路径、未指定的包目录、错运行、错复核摘要及内存中故意改错的 STEP 摘要。Ruff 格式、静态检查及 mypy 严格检查通过。

本机已有依赖，未验证干净机器安装、中文文件名的 CAD 导入、工作台重启交互、独立工程参照、人工签署或两次正式发布。此记录不能用于产品放行。
