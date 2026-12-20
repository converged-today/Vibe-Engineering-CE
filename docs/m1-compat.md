# M1 · 失败重跑与旧判定历史

2026-12-19 在独立临时工程中验证。**合成回归通过**。本模块只处理一阶频率的登记、采信与历史读取。M0 实机链仍待人工放行，以下频率、输入和失败记录均为合成样本。

依据为 `E:\VibeCAE\vibe-engineering-docs\docs\产品文档源文件` 中《MVP 开发计划》§3、§4、§6.1，《第一版开工终审》§2–3，以及《产品需求文档》§3.2、§4、§5。按这些章节核对逐指标证据、同输入重跑、改门限重评和失败记录归属。

## 登记与判定

| 登记结果 | 必填内容 | 对当前判定的影响 |
| --- | --- | --- |
| `completed` | 完整输入引用、运行号、结果发布版和非负一阶频率，失败原因为空 | 输入匹配后列为候选。零值是有效数值，采信后按当前门限计算 |
| `failed` | 完整输入引用、运行号和非空失败原因，频率与结果发布版均为 `null` | 保留运行和登记事件，不进入候选、冲突或正式值。采信和退回都返回 `NOT_CANDIDATE` |

旧版成功运行没有 `status` 和 `failure_reason`，读为 `completed` 和 `null`，仍须通过频率、单位及结果发布版检查。状态与数据矛盾时，`record_run` 返回 `INVALID_ARGUMENT`，不增加工程修订。

八孔采信 A 的 512.4 Hz 后，同输入 B 失败，500 Hz 门限下仍为 A、+12.4 Hz、1/1。提高到 520 Hz 后为 A、−7.6 Hz、0/1，运行列表不变。若只有失败记录，正式值和余量留空，需求待验证。失败记录只说明该次运行结果，不能提供缺失的输入资料或振型。

## schema 1 读取范围

- 支持历史工况行只有 `candidate_ids` 的早期格式，以及已有 `candidates` 的格式。每行只接受一种表示。读取时按原编号顺序查找当时可见的完成运行，逐条计算 `运行值 − 该条历史的 limit_hz`，保留当时的工况角色、目标版本、采信对象、事件时间和结论。
- 同一工况行内的采信与候选须匹配原始输入。缺失、重复、跨工况、未来登记、已复核或失败的候选均拒绝为 `INVALID_PROJECT`。此时保留原库，核对原始记录或从完整备份恢复。不会使用同输入最新运行替代缺失编号。
- 只有整项 `legacy_verdict` 且无逐指标证据时保留原标记，需求仍待核验。四孔的独立证据无法填补八孔缺口。
- 转换发生在内存。查询、预览及拒绝操作保留原工程文件。首次成功变更沿用原 SQLite 事务写回完整的 schema 1 记录，包括规范化后的候选和运行状态，历史中只新增当前操作。旧工程的缺失日志、快照与场文件不会由此生成。

旧档回放另用一次**成功完成**的 B（498.6 Hz）。520 Hz 门限下 A 的候选余量为 −7.6 Hz。采信 A 后登记 B，B 的候选余量为 −21.4 Hz。门限恢复 500 Hz 时，B 余量为 −1.4 Hz，与 A 冲突。退回 B 后只保留 A 的正式值。重启后逐条核对这些历史，查询与预览前后 SQLite 文件逐字节一致。

## 复跑

在 CE 根目录使用已有环境。单测用 pytest 临时目录重建旧格式，接口回归通过进程内测试客户端检查失败 B 的日志、空频率表和 A 的原输入与第四阶，不连接已运行的本机服务。

```powershell
.\.venv\Scripts\python.exe -B -m pytest -q tests\unit\test_m1_compat.py tests\unit\test_verification.py tests\integration\test_commands.py tests\integration\test_run_evidence.py
```

如需保留独立的合成失败样本，可在同一目录执行以下命令，输出到新建的临时工程。

```powershell
$root = Join-Path $env:TEMP ('M1 失败重跑 ' + [guid]::NewGuid().ToString('N'))
.\.venv\Scripts\python.exe -B -X utf8 scripts\seed_run_evidence.py --workspace $root --failed-rerun
if ($LASTEXITCODE -ne 0) { throw '合成样本创建失败' }
.\.venv\Scripts\python.exe -B -X utf8 -m vibe_engineering.cli --workspace $root status
```

本次未迁移真实工程，未验证其他历史库格式、真实求解失败、日志提取或六阶振型验收。
