# M1 · 按工况切换输入与迟到结果归档

跨窗口联调另外覆盖两项。刷新期间不新建编辑，已打开草稿必须绑定原版本。切回原输入后恢复原采信值，在其他输入生效期间收到的迟到结果继续仅供历史查证。历史读取逐条核对采信、候选、余量和汇总，失去证据的条目不能带正式值或通过结论。

2026-12-19 在 CE 的临时合成工程中验证。**八孔改选 I02 后，一阶正式值和余量留空，四孔仍用原输入。迟到的 I01 运行 C 只能在原输入历史中查阅。** M0 尚待人工放行，本模块没有签署、提交求解或读取真实产品文件。

开发依据为 `E:\VibeCAE\vibe-engineering-docs\docs\产品文档源文件` 的《MVP 开发计划》§3、§4、§6.1，《第一版开工终审》§2–3，以及《产品需求文档》§3.2、§4、§5。CAD 发布、分析选用新输入、设计质量预算和修改门限各自独立。这里仅在明确选择新分析输入时改变工况引用。

## 命令

本机接口 `POST /api/commands/change_input` 与 CE 命令行的 `change_input` 共用命令表。下面的请求适用于刚建立的 `--failed-rerun` 合成样本，A 已采信，重跑 B 失败，工程修订号为 2。示例摘要是文本 `synthetic/R05/eight/modal-01/I02` 的 SHA-256，仅标识这一合成输入。

```json
{
  "expected_revision": 2,
  "condition_id": "eight",
  "reason": "合成回归，八孔单独选用 R05 的 I02",
  "source": {
    "project_id": "front-cover",
    "branch": "main",
    "position": "motor/front-cover",
    "design_revision": "R05",
    "analysis_id": "installation-modal",
    "condition_id": "eight",
    "scheme_id": "modal-01",
    "input_version": "I02",
    "input_digest": "6376dafe3619109a7887785831b302af922c25efa63d656a8cb6701edbd37821"
  }
}
```

实际操作使用最新的 `data.revision`，填写 1 至 500 字的理由。新旧输入必须属于同一工程、分支、装配位置、分析、工况和方案。允许设计修订不变时升级有效输入。本模块要求输入版本和摘要均有变化。沿用同一版本号却更换修订或摘要会返回 `INPUT_VERSION_CONFLICT`，只换版本标签而内容摘要不变会返回 `UNCHANGED`。

## 保留和校验的记录

- 切换操作只更新指定条目的 `source`，追加含时间、原因、`previous_source`、`new_source` 与当时判定的 `change_input` 事件。需求门限、目标版本、其他工况和原运行不变。旧事件缺少这两个可选字段时仍可读，查询不写回原库。
- `record_run` 需要新的运行号和完整的原始输入引用。只有当前引用或已明确记录的历史引用才能接收结果。无引用、只匹配版本名或借用其他工况摘要时返回 `INPUT_MISMATCH`。迟到的完成结果和失败记录均可保留，不能用于当前采信或冲突计算。
- 重新选回完全相同的历史输入时，可恢复该输入原先采信的证据。按登记时的活动输入识别迟到结果，选回旧版本也不会将迟到结果转为候选。仅改门限时直接重评适用证据。
- 重开时从当前引用倒查各次切换是否衔接，再按修订顺序核对运行当时是否已有对应输入，以及候选、采信对象和余量是否一致。引用断裂、跨工况、把将来版本用于更早的运行、在历史中将迟到运行列作候选均拒绝为 `INVALID_PROJECT`。发现矛盾时保留原库并核对备份。

## 复现与结果

从 CE 根目录运行。pytest 使用独立临时目录，覆盖同修订升级、跨修订选择、连续切换、旧版迟到、非法复用、过期写入、历史损坏与旧档读取。

```powershell
.\.venv\Scripts\python.exe -B -m pytest -q tests\unit\test_m1_versions.py tests\unit\test_m1_compat.py tests\unit\test_verification.py tests\integration\test_commands.py
```

专项 67 项通过。另以进程内 API 客户端独立联调。用 `scripts/seed_run_evidence.py --workspace <新目录> --failed-rerun` 建样，先读取 A 第四阶，再执行上述切换。用 `record_run` 在修订 3 登记 C，沿用 A 的完整 I01 引用，运行号改为 C，结果版 P03，频率 498.6 Hz。重开工程后逐项核对。

| 核对项 | 合成结果 |
| --- | --- |
| 八孔 I02 | 待复核后重算，正式值与余量为空，无候选和冲突 |
| 四孔 I01 | 输入与判定保持原状 |
| 迟到运行 C | 保留在 I01，采信被拒绝为 `NOT_CANDIDATE` |
| 原始运行 A | 历史判定不变，第四阶仍为 881.7 Hz，场校验状态 `available`。A 的原输入快照、日志和第四阶响应与切换前一致，原有 5 个归档文件的摘要均未变化 |

以上用合成材料、网格描述和测试字节核对归属。真实 CAD 换版、支承映射、签署、实际求解与六阶振型仍须单独验收。
