# M0 第 4 项 · R04 与 R05 八孔安装模态

> [原生件实机回归与六阶结果](m0-native.md)和[原始输出及缺场反例](m0-negative.md)已经单列。本页包含人工操作说明与先行固定件的预检记录。

这里只验证公开联调件从指定修订的 STEP、C3D10 实体网格到 CalculiX 的交接。依据本地 `E:\VibeCAE\vibe-engineering-docs` 的《两阶段开发路线》§2、《MVP 开发计划》§3 和 §6.2、《工程空间与工作页》的输入冻结与换版复算、《第一版开工终审》§2–4、《产品需求文档》§3.2、§4 和 §5。固定样本和自动回归不能替代人工复核、独立参照模型比对或产品放行。

## 按修订准备输入

`prepare` 默认选择 R04 的 4 mm 筋。R05 的 5 mm 筋必须显式传入 `--revision R05`。以下命令在 CE 根目录执行，读取同一份公开回归包内两版原生件的 STEP 和网格。每次生成独立的待复核目录。

```powershell
$py = 'E:\VibeCAE\Vibe-CAE\.venv\Scripts\python.exe'
$env:PYTHONPATH = 'E:\VibeCAE\tmp\m0next01\ref\backend'
$env:CCX_EXECUTABLE = 'E:\VibeCAE\.local\CalculiX\2.24\ccx.exe'
$env:PYTHONDONTWRITEBYTECODE = '1'
$pkg = 'E:\VibeCAE\outputs\Vibe-Engineering-CE\M0-20261219-Rztnykz9i'
$base = 'E:\VibeCAE\tmp\ce-r05\win01'
$review = Join-Path $base ('R05-' + [guid]::NewGuid().ToString('N'))
& $py -B -X utf8 scripts/m0_modal.py prepare --revision R05 --geometry "$pkg\native\geometry.json" --step "$pkg\native\R05.step" --mesh "$pkg\mesh\R05\nominal\mesh.json" --out $review
Get-FileHash -LiteralPath "$review\review.json" -Algorithm SHA256
```

核对所选修订的 STEP 摘要、标称与实测筋宽、体积、设计质量、网格和孔壁节点。带 SolidCraft 验证标记时另核对该版原生记录、重开参数和 STEP 摘要关联。两版理论体积只差 1,056 mm³，单靠网格体积偏差筛查可能漏掉误版。程序还从底板上方的节点坐标分别核对八条筋的范围和 32 个顶角。

后续操作只读取已验证的 `review.json` 中的 `revision`，不再接受切版参数。R05 的归档源为 `R05.step`、`R05.inp`，工作输入为 `work/v001/R05.inp`。两版的提交文件均按参考后端约定命名为 `model.inp`，按各自的源指纹和文件摘要核对。即使隔离目录内任务号相同，也不能移用复核回执、票据、运行或场。

### 2026-12-19 双修订预检

| 项目 | R04 默认参数 | R05 显式选版 |
| --- | --- | --- |
| 待复核目录（相对上述 `$base`） | `复验 R04` | `review` |
| 节点 / C3D10 单元 / 支承节点 | 10,650 / 5,258 / 1,408 | 10,647 / 5,264 / 1,408 |
| CAD 体积 mm³ / 示例设计质量 g | 66,955.322107 / 180.779370 | 68,011.322107 / 183.630570 |
| 直边单元体积 mm³ / 网格积分质量 g | 67,051.801864 / 181.039865 | 68,107.801864 / 183.891065 |
| INP 及提交文件 SHA-256 | `09306cf0723c3ac92dbe1e964e2728e43e2d011131e60170d6a896185a30877f` | `8e4f90ce551921af4d9f07d246f89e9592a2516d62f8005f9a8c7a66a76cfdc3` |
| 输入指纹 | `997026d3fc91a1a3a4066ca81d9396380b282c18d67b656ba3a5510932c1481d` | `dfc5369b8b68a06dfc250ad3c046617d466b580d011378c3a2ea4088445f3dbc` |
| 复核包 SHA-256 | `b62c51b08ceca5a8a807c636885c21bbf4ea96c78ee2635d51d0fb8a563fd05e` | `c14a1ba4f13d0f80eeaa9731aa632651737e3f6b7273c16a561fe1c2981f9cd1` |

两份新包均停在 `pending_review`，没有签署、票据或运行。R05 STEP 为 `14d1fcdc13a462ad19a24eb3f6b04b3d4e6d9ec35d4b7384a25868ffb5072804`，网格为 `6033627a3847bff4fd7069c134248a62a650515483a950e1cc1a0ba002349563`。R04 新包重建的 INP 与原包逐字节相同。单独从原测试包只读回查 `Rztnykz9i`，六阶回读与原记录一致，原包 58 个文件摘要未变。原包使用模拟确认。

临时副本的 11 项反例均拒绝。包括误用 STEP，双向错换网格，双向改写 STEP 摘要和 CAD 体积但保留另一版节点，篡改复核修订、工作路径、指纹、提交源清单、任务源路径或执行文件。本次仅核对预检和原 R04 回读，未在这两个新包执行求解。R05 六阶结果及两版工程参照验收需另行留证，网格积分质量不写入设计预算。

## 早期 Gmsh OCC 固定件的预检与复核

在 CE 根目录的 PowerShell 窗口中执行。使用固定基线 `1ebfc9389911adbdcca30e4f5427ee58e4ec883c` 的参考后端和原虚拟环境，Gmsh 由上游单独运行。每次预检选择一个尚不存在的输出目录。下方 `review` 已生成，查看现有包可省略 `prepare` 行。独立复现请换用新目录。

```powershell
$base = 'E:\VibeCAE\tmp\m0next01'
$py = 'E:\VibeCAE\Vibe-CAE\.venv\Scripts\python.exe'
$env:PYTHONPATH = "$base\ref\backend"
$env:CCX_EXECUTABLE = 'E:\VibeCAE\.local\CalculiX\2.24\ccx.exe'
$review = "$base\review"
& $py -B -X utf8 scripts/m0_modal.py prepare --geometry "$base\geo\geometry.json" --step "$base\geo\R04.step" --mesh "$base\mesh\R04\mesh.json" --out $review
Get-Content -LiteralPath "$review\review.json" -Encoding utf8
Get-FileHash -LiteralPath "$review\review.json" -Algorithm SHA256
```

`prepare` 只建任务、预检和请求复核。请查看复核包和实际提交的 INP，核实毫米制、材料参数、无外加载荷、八处整孔壁平移约束、实际网格质量以及输入转换和六阶输出。复核目标摘要取完整 `review.json` 文件的 SHA-256，区别于其中的 INP 指纹。

## 人工确认与另行提交

以下命令属于三个独立操作。复核人逐项完成检查后自行填写摘要、本人姓名和已核对的清单。任何一项未核实都应停止。签署不会启动求解。

```powershell
$sha = Read-Host '输入已复核的 review.json SHA-256'
$person = Read-Host '输入复核人姓名'
& $py -B -X utf8 scripts/m0_modal.py confirm --review $review --sha256 $sha --reviewer $person --checklist units materials loads constraints mesh_quality conversion
```

另行授权求解后才运行下一条。每包只允许一次提交。通过原有队列和核心求解入口执行，完成后提取同次结果。

```powershell
& $py -B -X utf8 scripts/m0_modal.py run --review $review --sha256 $sha
```

重开后指定本次运行号查证，不启动求解。

```powershell
$run = Read-Host '输入本次运行号'
& $py -B -X utf8 scripts/m0_modal.py readback --review $review --sha256 $sha --run-id $run
```

## 提取与恢复

提交前重新从 `source/` 的三个冻结源文件重建 INP，复核孔壁、各孔节点、展示值、文件路径、转换明细和提交物。参考后端要求纯 ASCII 工作区根。中文路径下，程序在最近的纯 ASCII 上级目录内临时存放输入解析副本，执行工程命令时暂移本包的 `jobs/`，结束后移回。请保证该上级目录可写，同一包串行操作。如进程被强制中断，保留临时目录和原包供人工核查。

启动前检查 NumPy、PyVista、基线 FRD 读取和发布模块。求解只通过注册表 `solve` 指令进入原队列，`ticket.json` 保存回执。成功后先保存 `raw.json` 的 DAT 表与原始文件摘要，再经 `extract_results` 生成指标和 VTU。每包只认唯一任务、票据、运行及对应签署。若求解失败，保留原日志。若提取或回读失败，检查 `extraction-error.json`、原始 DAT、FRD，保留可读频率。不得从其他运行补场。

有成功票据和完好的 `raw.json` 时，可在新目录重提取。此操作只读原包，不签署、不提交。原始输入或结果摘要变化时会阻断。

```powershell
& $py -B -X utf8 scripts/m0_modal.py recover --review $review --sha256 $sha --run-id $run --out "$base\recovered-01"
```

`result.json` 记录同次输入、签署、运行号、日志及结果文件摘要。回读要求提取频率逐阶等于 DAT 显示值，FRD 表头按基线精度核对。逐阶按节点号检查 FRD 和 VTU 的归一化振型、有效掩码和坐标，核对单元连接。振型为相对值。独立参考模型的质量、配对频率容差和振型配对方法须在参考求解前另行约定。

## 先行 R04 固定件记录 · 2026-12-19

| 检查 | 结论与证据 |
| --- | --- |
| 公开联调件预检 | Python 3.12.10、Gmsh 4.15.2、CalculiX 2.24 可执行文件摘要已核对。Gmsh OCC 固定 R04 STEP，体积 66955.3221 mm³，示例设计质量 0.18077937 kg，10726 个节点，5319 个 C3D10 单元。八处整孔壁共 1388 个节点，H06 为 170，其余各 174。 |
| 人工关卡 | 任务 `J20261219-001`，预检版本 `v001`，状态 `pending_review`。未签署执行 `run` 返回 1，任务日志摘要不变，无票据、签署或运行。含中文与空格的临时输出副本也通过预检和阻断检查。 |
| 上游反例 | 缺孔和拆面后缺孔均报 7/8，定位 H04。对称歧义报 2/8 和六个待确认孔位。同名、拆面试验未作为正常输入。 |
| 篡改反例 | 临时副本改设计质量、材料、网格展示或提交路径，即便重算整包摘要仍被拒绝。移除 H04 一个节点并重算文件摘要也被拒绝。 |
| 先行固定件边界 | 该预检件未签署、未求解。后续采用从 SolidCraft 重新生成的两份独立测试夹具，详见 [R04 与 R05 实算、恢复及界面核验](r05-validation.md)。人工确认和独立工程参照仍待验收。 |

本次 `review.json` 的 SHA-256 为 `5ae9230bd3efbb7d3de8d5a94e6b12c6e72ea16181c1002556dc49a8a6cedddd`。源 INP 和实际提交物的 SHA-256 均为 `75b3f388873f864fff5e3b93ac759980b29e0a5116323d32b1da756f83b56e93`。STEP、网格、预检记录和程序的完整摘要见复核包。每次重新生成后均应以新包为准。

离线测试使用 CE 自带环境，执行 `.\.venv\Scripts\python.exe -B -m pytest -q tests/unit/test_m0_modal.py`。输入片段与 DAT 数值只检查拒绝条件与解析精度。
