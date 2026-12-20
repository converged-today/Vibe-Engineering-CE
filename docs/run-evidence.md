# 按运行查证 · R04 八孔合成回放

用同一份合成输入先采信 A，再追加 B。无论 B 待复核、已退回还是重跑失败，指定 A 的第 4 阶都应得到 **881.7 Hz**、A 的场摘要、当次输入快照和 A 的日志。若移走 A 的场，仍能查到这行频率，场状态改为 `missing`。

本次依据 `vibe-engineering-docs/docs/产品文档源文件` 中的《两阶段开发路线》§2、《第一版开工终审》§2–3、《产品需求文档》§3.2、§4、§5 和《MVP 开发计划》§3、§4、§6.1，覆盖 M1 → M2a 的按运行查证合成回归。样本与 M0 几何、网格和待人工复核的输入隔离。

## 一条命令跑回归

在 CE 根目录的 PowerShell 中执行。测试会调用下方脚本生成独立的临时工程，用 FastAPI `TestClient` 直接访问应用，无需启动服务。

```powershell
.\.venv\Scripts\python.exe -B -m pytest -q tests/unit/test_evidence.py tests/integration/test_run_evidence.py
```

每个用例使用独立的临时工作区。先查 B 再查 A，重开工程后退回 B，再次核对两条运行的记录、输入引用、频率表和第 4 阶场摘要。缺场用例按测试字节找到副本中唯一匹配的 A 文件，移到副本外，保留 B 的场和原样本作对照。查询前后比较 `/api/status`，核对工程版本、采信、判定和历史均未改变。

失败重跑用例在新工程中验证 B 的失败原因和日志，重开后再次查 B、A。旧档用例从数据库与清单中移除旧版未包含的字段，验证兼容读取。只读检查比较工程库和归档文件的 SHA-256 及最后修改时间。另测同输入的 B 清单与校验和被一起放到 A 的目录，A 应报错，B 仍可读。

## 保留一份可手工查证的样本

```powershell
$sample = Join-Path $PWD ("run-evidence-" + [guid]::NewGuid().ToString("N"))
.\.venv\Scripts\python.exe -B .\scripts\seed_run_evidence.py --workspace $sample
if ($LASTEXITCODE -ne 0) { throw "样本生成失败，请检查输出目录。" }
.\.venv\Scripts\vibe-ce.exe --workspace $sample status
```

`--workspace` 必填。父目录须存在，脚本只创建一个新目录，拒绝复用已有目录，也拒绝项目或当前目录下的默认 `workspace` 及其子目录。再次回放请用新目录。重开原样本时直接沿用 `$sample`。

### 另建一份失败重跑样本

```powershell
$failed = Join-Path $PWD ("run-failed-" + [guid]::NewGuid().ToString("N"))
.\.venv\Scripts\python.exe -B .\scripts\seed_run_evidence.py --workspace $failed --failed-rerun
if ($LASTEXITCODE -ne 0) { throw "失败重跑样本生成失败。" }
.\.venv\Scripts\vibe-ce.exe --workspace $failed status
```

此时 B 的 `status=failed`，没有结果发布版和指标值，既不作为候选也不形成冲突。八孔的采信值保持 A 的 512.4 Hz，下限 500 Hz 时余量 +12.4 Hz。B 仍可独立查原始输入、失败原因和日志。下方命令可将 `$sample` 替换为 `$failed`。

### 在工作台手工查证

构建前端后，在生成样本的同一 PowerShell 窗口运行以下命令。

```powershell
.\.venv\Scripts\vibe-ce-api.exe --workspace $sample --port 18768
```

打开[双运行工作台](http://127.0.0.1:18768/)。在「运行证据」中打开 B 的快照，选第 4 阶并核对 864.9 Hz。若使用失败重跑样本，选中 B，核对其失败原因和日志，应无可选阶次。关闭快照，从「判定历史」的采信记录打开 A，核对第 4 阶为 881.7 Hz。关闭快照后主界面仍应选中 B。按 Ctrl+C 停止样本服务。

### 从接口查证

在同一窗口中按运行号读取，可重复执行以下片段。

```powershell
@'
import sys
from pathlib import Path
from fastapi.testclient import TestClient
from vibe_engineering.api.app import create_app

with TestClient(create_app(Path(sys.argv[1])), base_url="http://127.0.0.1") as api:
    for query in ("run_id=B&mode=4", "run_id=A&mode=4", "run_id=F"):
        result = api.get("/api/run-evidence?" + query)
        print(result.status_code, result.json())
'@ | .\.venv\Scripts\python.exe -B -X utf8 - $sample
```

## 对照值与来源

A 和四孔参考 F 来自 CE 的 `flow/demo.py`。B 的一阶沿用 [README](../README.md) 的冲突示例。其余阶次和第 4 阶测试字节由 [样本脚本](../scripts/seed_run_evidence.py) 人工指定。所有运行均标为 `origin=synthetic`，只检验记录归属与文件完整性，不代表实算结果，也不能用来绘制振型。

| 运行 | 状态 | 1 阶 Hz | 2 阶 Hz | 3 阶 Hz | 4 阶 Hz | 第 4 阶场 |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| A · P01 | 已采信 | 512.4 | 640.5 | 762.6 | 881.7 | 19 字节，SHA-256 前缀 `5e2aa6643611` |
| B · P02 | 待复核 | 498.6 | 624.3 | 751.2 | 864.9 | 25 字节，SHA-256 前缀 `ac0f5ca5ee6b` |

A、B 的 `run.source` 完全相同，均为 R04 八孔、方案 `modal-01`、输入 `I01`。合成输入摘要为 `d4ff5a2204c4a4815edb86c9b394cef254fc84f176d6edff4f32d726bcc06b9b`。下限为 500 Hz，采信 A 后需求通过。追加 B 后出现冲突，正式值仍为 A 的 512.4 Hz。退回 B 后，需求恢复通过，B 仍可按运行号查证。

## 只读接口与归档规则

`GET /api/run-evidence?run_id=A&mode=4` 的 `mode` 为正整数，省略时取 1。频率表的 `hz` 为十进制字符串。未归档的 F 只有一阶 486.2 Hz，`archived=false`。失败运行传入任意合法阶次都返回 HTTP 200，`frequencies=[]`、`selected_mode=null`、`field.status="unattached"`，不会读取其他运行的场。

| 返回项 | 来源和缺项处理 |
| --- | --- |
| `run` | 完整登记记录。旧版没有 `status` 时按 `completed` 读取。失败运行有 `failure_reason`，`value`、`result_version` 均为 `null`。 |
| `input_snapshot` | 当次归档的 `geometry`、`materials`、`mesh`、`solver`、`output_requests`、`dependencies` 字符串数组及 `input_digest`。摘要必须等于 `run.source.input_digest`。无快照时为 `null`。 |
| `log` | 仅取本次归档的日志原文。未附时为 `null`，不从失败原因、其他运行或工作副本拼接。 |
| `archived` | 表示存在可读的本次归档。旧归档可保留频率表和场，即使未附快照或日志。失败运行也可归档。 |

归档时沿用 `archive_run(root, run, modes, fields)`，可通过关键字参数 `input_snapshot` 和 `log` 附加说明。失败运行的 `modes` 和 `fields` 都须为空字典。每次运行独立写入清单、清单校验和与对应场文件，回读核对后一次发布，不允许覆盖。快照和日志随同一份清单校验。输入摘要标识本样本的合成输入引用，依赖项只是可读说明，不能据此认定已有真实材料文件、网格或求解日志。

查询以 SQLite 只读方式核实工程和运行，校验归档清单与本次登记记录。查询不初始化缺失的工程，不迁移旧资料。已有工程内未知运行号和完成运行未记录的阶次分别返回 HTTP 404 的 `RUN_NOT_FOUND` 和 `MODE_NOT_FOUND`。运行号缺失或阶次不合法时返回 HTTP 422 的 `INVALID_ARGUMENT`。工程不存在时返回 HTTP 409 的 `INVALID_PROJECT`。清单或场文件损坏时分别返回 HTTP 409 的 `EVIDENCE_CORRUPT` 和 `FIELD_CORRUPT`。错误包含 `code`、`reason` 和 `suggestion`。

| `field.status` | 如何核对 |
| --- | --- |
| `available` | 指定阶次的文件存在，字节数和 SHA-256 与归档一致。 |
| `missing` | 文件已丢失。若仍返回字节数和摘要，它们只代表原归档记录。 |
| `unattached` | 此阶从未附场，字节数和摘要均为 `null`。 |

## 验证边界

本次回放使用 CE 的 Python 3.12.10、FastAPI 0.165.2、Pydantic 2.14.4 和 pytest 9.2.0。通过接口核对 B 待采信、退回、模拟失败、重开、缺场、禁止覆盖、旧档、错误返回与只读性。在本机临时端口另用 Uvicorn 对两种样本做 HTTP 联调，查询前后工程文件内容与修改时间一致。

本回归验证的是合成证据归属与失败处理。未通过本回归验收真实输入依赖、网格、求解器故障、同源端盖六阶频率和振型。工作台和助手的交互另行测试。
