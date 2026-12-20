# R05 八孔安装模态预检与回读

本模块对应[两阶段路线 §2](E:/VibeCAE/vibe-engineering-docs/docs/产品文档源文件/Vibe-Engineering-两阶段开发路线.md#personal)、[MVP 开发计划 §3、§4 M3–M5、§6.2](E:/VibeCAE/vibe-engineering-docs/docs/产品文档源文件/Vibe-Engineering-MVP开发计划-v2.7.md#caegates)、[工作页的单项复算](E:/VibeCAE/vibe-engineering-docs/docs/产品文档源文件/Vibe-Engineering-工程空间与工作页-v2.7.md#rerun)、[产品需求 §3.2、§4、§5、§8](E:/VibeCAE/vibe-engineering-docs/docs/产品文档源文件/Vibe-Engineering-产品需求文档-v2.7.md)与[开工终审 §2 及 CAE 工作页终审](E:/VibeCAE/vibe-engineering-docs/docs/产品文档源文件/Vibe-Engineering-第一版开工终审-v2.7.md#caereview)。

## 调用约定

从 `vibe_engineering.cad.solver` 导入 [Solver](../backend/vibe_engineering/cad/solver.py)，用 `Solver(Path(r"E:\VibeCAE"))` 实例化。提案控制器负责草稿、发布、明确采用、授权和并发控制。适配器只接收本机路径。每次预检使用独立的 `out`，后续入口的 `review` 为 `out / "review"`，`sha` 为本次预检返回的 `sha256`。

| 调用 | 行为与结果 |
| --- | --- |
| `prepare(native, out)` | 核对已采用的原生件、报告及 STEP，独立运行 Gmsh 的 `m0_mesh.py --case nominal`、`m0_modal.py prepare --revision R05` 及 `m0_audit.py --revision R05`。保留 `mesh/mesh.json`、`review/`、`audit.json`。返回复核、几何、STEP、网格和 INP 摘要，设计质量、材料、工况、网格质量、支承计数、结果请求及清单。到此待复核。 |
| `preview(review, sha)` | 校验冻结输入，按实际 C3D10 外表面返回 `points`、`triangles`、`supports`、`revision` 和输入属性。`fields` 为空，无运行号和票据。 |
| `confirm(review, sha, reviewer, checklist)` | 重新核对 R05 及摘要，完整转交复核人明确勾选的六项清单。只调用现有确认入口，无提交。 |
| `run(review, sha)` | 独立提交已签署的输入。沿用原提交物重验、重复提交保护和队列回执。按这次回执的运行号再执行 `readback`，比对完整记录后返回运行号、六项数值频率（Hz）、节点数、单元数和修订。失败不自动重提。 |
| `result(review, sha, run_id)` | 只读指定的 R04 或 R05 运行。按复核包、票据、运行号、DAT、FRD、VTU 和网格校验后返回六阶相对振型。缺场、错运行、错摘要均报错。 |

[m3_result.py](../scripts/m3_result.py) 必须显式选择 `--preview` 或 `--run-id`，两者互斥。两种模式均通过 `load_review` 核对冻结输入，再调用 `m0_view.model_data`，以标准输出返回 JSON。三角形和支承引用外表面数组的行号，`points[i][0]` 才是求解节点号。六阶向量是归一化振型，显示倍率不代表受载位移。

## 失败和重复提交保护

从 `vibe_engineering.cad.solver` 导入 `SolverFailure`，在通用 `ValueError` 之前捕获。用 `exc.stage` 区分阶段，工作页只显示 `exc.message` 或等价的 `str(exc)`。提示不包含本机路径、子进程错误输出或原始异常详情。

| `stage` | 适用范围 |
| --- | --- |
| `mesh` | 独立划网失败。覆盖不足时可显示比例、缺失或待确认的 H01–H08 孔位。 |
| `prepare` | 设计来源、输出隔离、预检或输入冻结失败。 |
| `audit` | 预检、确认或提交时对 R05 的技术核验未通过。 |
| `confirm` | 清单、确认操作或签署回执校验失败。没有隐式提交。 |
| `submit` | 已有提交痕迹，或提交、求解状态缺少可信的成功回执。请核对原票据和日志。 |
| `readback` | 联合进程已有本次成功回执后提取失败，或进程正常返回后的解析、同次回读和六阶校验失败。保留原始结果。 |
| `preview` | 冻结输入或网格预览读取失败。 |
| `result` | 指定运行的只读查证失败。不会转用其他运行。 |

[m0_modal.py](../scripts/m0_modal.py) 在 `solve(wait=True)` 返回后才保存 `ticket.json`，随后进入提取。已有队列票据、运行目录、根回执、原始输出摘要、提取错误或结果记录时，本适配器拒绝再次提交。即使没有根回执也不能推断未入队。联合进程报错时，仅当本次成功回执的完成状态、复核摘要、任务、输入指纹、版本、求解器和运行号一致，才归到 `readback`。单独的 `extraction-error.json` 不能证明求解成功。阶段用于定位故障，不授予重提权限，也不替代结果校验。

## 复现预检与只读检查

使用本机 `Vibe-CAE/build/gmsh-local/Scripts/python.exe` 划网，参考进程使用 `Vibe-CAE/.venv/Scripts/python.exe`、`tmp/m0next01/ref/backend` 和 `.local/CalculiX/2.24/ccx.exe`。预检要核对程序摘要。下列命令中，涉及确认和提交的失败用例全部替换了子进程，未实际签署或求解。

```powershell
Set-Location -LiteralPath E:\VibeCAE\Vibe-Engineering-CE
$scratch = 'E:\VibeCAE\tmp\ce-m3\w03'
New-Item -ItemType Directory -Force -Path $scratch | Out-Null
$env:TEMP = $scratch
$env:TMP = $scratch
$env:PYTHONUTF8 = '1'
$env:VE_CE_M3_NATIVE = 'E:\VibeCAE\tmp\ce-m3\w01\native'
$testRoot = Join-Path $scratch ('t-' + [guid]::NewGuid().ToString('N').Substring(0, 8))
.\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -q --basetemp $testRoot tests/unit/test_m3_solver.py tests/live/m3_solver.py
```

## 窗口 03 验证记录

- **合成回归**　[41 项单测](../tests/unit/test_m3_solver.py)通过。覆盖输出隔离、已有输入防覆盖、无效运行号、摘要格式和互斥选项。缺 H04 和 H04 待确认两例以模拟的网格进程输出检查 7/8 拒绝及孔位提示。以模拟进程验证八个阶段的提示、错误信息隔离、残缺或错配回执、六阶数据不完整和禁止重复提交。
- **本机专项**　[3 项测试](../tests/live/m3_solver.py)通过。R04 的 STEP 冒充 R05 在划网前被拒绝。窗口 01 新改型件成功划网、冻结和预览，逐孔核对了预览行号与实际支承节点。预检未生成签署、票据和运行。历史 R04 只读查证限定 `Rztnykz9i`，错运行及错摘要被拒绝，查阅前后逐文件摘要一致。该旧包保留原模拟复核标记。
- **新几何的本机预检样本**　[待复核输入](E:/VibeCAE/tmp/ce-m3/w03/m3-prepare-f42bc0/review/review.json)和[技术核验](E:/VibeCAE/tmp/ce-m3/w03/m3-prepare-f42bc0/audit.json)位于临时目录。样本复核摘要为 `7b1c19104122214a9c8795350597d3186da46bee5fb09a401c3069a9295dfb47`。5 mm、毫米制单实体、示例铝、无外载，固定 H01–H08 全孔壁三向平移。10,647 节点、5,264 个 C3D10、1,408 个支承节点中有 1,012 个中间节点。最小 SICN 为 0.176556，最小雅可比行列式为 3.812659，网格体积相对偏差为 +0.141858%。原有三项公开样件摘要核验保持不变。
- **未验范围**　本窗口没有执行人工确认、提交、求解、界面验收或独立工程参照。新提案的实算与同次结果回读需由中控另行验证。历史结果仅用于查阅回归，不参与新运行。
