# M3 · 公开端盖草稿与设计发布

本模块对应《两阶段开发路线》§2、《MVP 开发计划 v2.7》§3、§4 的 M3–M5 与 §6、《工程空间与工作页》的 CAD 试改和 §5、§7、《产品需求文档》§3.2、§4.1、§5.1–5.2、T07、T10、T11、《第一版开工终审》§2–3 和《优化试验与版本管理》§3。

每个提案使用独立的 `root`。主线 R04 保留 4 mm。保存草稿后可按标识重开。明确发布 R05 后，八孔分析继续引用原几何，须由上层另行采用。草稿关闭、放弃、预检、人工确认、提交与运行均由上层分别处理。

## Python 接口

从 `vibe_engineering.cad.release` 导入以下函数。路径使用 `pathlib.Path`。调用方从已核验的主线引用取得 `expected_base`，即公开 R04 原生文件的 SHA-256 小写十六进制值 `78c23af60eb371e5fedc1af54e87915d61d9b86b5f89644ee9d005d5017ef429`。

| 调用 | 返回与约束 |
| --- | --- |
| `stage(root, native, expected_base)` | 从本次 SolidCraft 回读目录另存独立草稿，返回含 `status="draft"` 的字典。重复保存产生不同标识 |
| `read_draft(root, draft_id)` | 只读复验指定草稿。草稿的目标修订为 R05，不能计入发布预算 |
| `publish(root, draft_id, expected_base)` | 只发布指定草稿。返回含 `status="published"` 和 `draft_id` 的字典。同一草稿重试时复验原发布件，同一提案的另一草稿不能覆盖它 |
| `read_release(root, release_id)` | 只读复验指定发布件。发布副本能独立查阅，缺失或损坏时拒绝用草稿补齐 |
| `native_dir(root, record)` | 核对完整返回记录和归档内容后提供原件目录。使用方只读，预览、网格和作业产物另选目录 |

记录包含 `id`、`revision`、`base_sha256`、`rib_mm`、`volume_mm3`、`design_mass_kg`、`native_sha256`、`step_sha256`、`geometry_sha256`、`material_revision`、`material` 和 `status`。校验失败抛出 `ValueError`，文件操作失败可抛出 `OSError`。上层保存完整记录，后续按原提案与标识查证。

## 保存与复验

- 每份快照有 `record.json` 和 `native/`，后者只保存 `geometry.json`、`native.json`、两版 `.native.json` 和两版 `.step`。截图、编辑器宿主页、网格和求解结果均不进入快照。原始报告逐字节保存。草稿位于 `root/cad/<draft_id>/`，发布件位于 `root/cad/R05/`。调用方使用接口定位。
- 复用 [M1 资料核对](m1-cad-mass.md)，校验文件名、报告摘要、重开记录、密度换算和质量。按 [M0 公开模板](m0-native.md) 复查唯一毫米制实体、52 面、13 项原生特征、八条筋、H01–H08 孔位、中心孔、外圆与包围盒。除修订名和 `ribThickness` 从 4 改到 5 mm 外，特征历史须一致。核对解析体积，允许 10⁻⁵ mm³ 的跨内核差异。
- 仅支持 [已核验的固定公开件](r05-validation.md)。两版原生件与 STEP 按各自实测字节摘要核对，重写报告也不能换件。M3 生成器由改参入口在采集时核验。存储层核对报告内的生成器摘要、编辑器和改参来源，并将本次报告绑定到标识。兼容原包的 M0 报告用于存储回归。这里不重新执行 SolidCraft 或 Gmsh。
- 设计材料修订 `sample-aluminum-v1` 为本公开件定义的本地示例铝，赋给唯一实体。E 为 70 000 MPa，ν 为 0.33，ρ 为 2 700 kg/m³，等于 2.7 × 10⁻⁹ t/mm³。设计质量按体积乘密度再乘 10⁻⁹ 换算为 kg。回读报告允许 10⁻¹⁵ kg 浮点尾差。转入 M1 精确预算时用原体积的十进制文本与设计密度计算，另绑定工程、分支和装配位置。CAE 等效密度不回写此记录。
- 在提案的 `cad/` 中写临时副本，复验后改名使整份快照一次可见。竞争发布共用同一 R05 目标。失败保留上次完整草稿和发布件。拒绝路径穿越、重解析点和多重硬链接。不可变性由接口拒绝覆盖及回读核验实现，未设置操作系统只读权限。提案目录及其状态由本机调用方管理。

## 专项回归

在 CE 根目录执行。默认只读 `../outputs/Vibe-Engineering-CE/M0-20261219-Rztnykz9i/native`。若需复验新生成件，运行前把 `VE_CE_M3_NATIVE` 指向其完整原件目录。未指定且本机无原包时，依赖该样本的用例显式跳过。

```powershell
$w = 'E:\VibeCAE\tmp\ce-m3\w02'
$run = Join-Path $w ([guid]::NewGuid().ToString('N'))
$env:TEMP = $w
$env:TMP = $w
$python = '.\.venv\Scripts\python.exe'
$module = 'backend/vibe_engineering/cad/release.py'
$test = 'tests/unit/test_cad_release.py'
& $python -B -m pytest -q -p no:cacheprovider --basetemp $run $test
& $python -B -m ruff check --no-cache $module $test
& $python -B -m ruff format --check --no-cache $module $test
& $python -B -m mypy --cache-dir "$w\mypy" $module $test
```

2026-12-19 本机分别以原包和窗口 01 的 `E:\VibeCAE\tmp\ce-m3\w01\native` 为输入，各通过 42 项存储测试。每组 41 项在沙箱内通过，另 1 项因沙箱禁止建立硬链接，在获准的独立临时副本上通过。既有 CAD 质量预算 43 项通过。Ruff 与 mypy 检查通过。

| 输入 | geometry.json 的 SHA-256 |
| --- | --- |
| 原包 | `2db23effc919bd05a44ab0f9e4531572c5c8b68b645bbb86a9c816e656c0b49b` |
| 本次改参 | `742288604d472a4cbe284e33f934adf2c3ba6a1cf11fe257487af039cb989524` |

两份 R05 的体积均为 68011.32210688086 mm³，设计质量均为 0.18363056968857833 kg。测试覆盖只读重开、基线错误、混版、重新计算摘要后的特征与材料异常、原件缺失、并发发布和改名失败。此处仅记录存储回归。界面演练、实际复算、签署、采信及工程验收由对应流程另行留证。
