# M1 · CAD 设计质量与装配预算

根据本地 `vibe-engineering-docs` 的《MVP 开发计划》§3、§4、§6.1、《第一版开工终审》§2–3、《产品需求文档》§3.2、§4.1、§5.2 和 T10 实施。范围限独立领域计算与只读命令行。合成发布样本、M0 待发布原件、CAE 运行三者隔离。

## 在 CE 根目录回放合成发布记录

```powershell
$python = '.\.venv\Scripts\python.exe'
& $python -B -X utf8 scripts/cad_mass.py demo --revision R04
& $python -B -X utf8 scripts/cad_mass.py demo --revision R05
& $python -B -X utf8 scripts/cad_mass.py demo --revision R05 --request |
    & $python -B -X utf8 scripts/cad_mass.py budget -
```

`demo --request` 打印完整输入结构。另可使用 `budget "目录\装配清单.json"` 读取 UTF-8 JSON。所有命令向标准输出返回 JSON，不创建工作区或发布记录。预算命令返回码 0 表示总成预算达标，1 表示总成超限或汇总不完整，2 表示输入无效或存在冲突。零件上限和总成上限分别判定，检查零件时还须看对应的 `lines[].verdict`。

| 合成版本 | 前端盖 kg | 上限 1.50 kg 的余量 | 总成 kg | 上限 23.10 kg 的余量 |
| --- | ---: | ---: | ---: | ---: |
| 主线 R04 | 1.36 | 0.14 | 22.90 | 0.20 |
| 提案 R05 | 1.418 | 0.082 | 22.958 | 0.142 |

以上数值复现《MVP 开发计划》§6.1。为便于检验逐位置汇总，样本将其余 21.54 kg 分成两个虚拟位置，分别为 20 和 1.54 kg。示例材料密度 2500 kg/m³，体积按示例质量配对，文件摘要取自合成标识。所有示例均带 `synthetic=true`，不能作为原生件实测或工程放行记录。

## 计算与证据边界

Python 调用入口为 `vibe_engineering.cad`。使用 `AssemblyBudget.model_validate(data)` 解析清单，交给 `summarize_budget(request)` 计算，用 `result.model_dump_json()` 输出。数值建议用十进制字符串，Python 还接受整数与 `Decimal`。返回质量和余量均为 kg。

- `PublishedMass` 对应已发布 CAD 零件。要求 `source=cad`、`status=published`，核对工程、来源分支、零件、设计修订、几何修订、原生件与 STEP 的 SHA-256、材料标识与修订。单实体使用一种设计密度。仅接受显式的 `mm3`、`kg/m3`、`kg`，体积、密度、质量均须为有限正数，质量必须精确等于体积 × 密度 × 10⁻⁹。拒绝草稿、CAE 网格质量、未知单位和额外覆盖字段。
- `PublishedMass.digest` 为上述完整记录的 SHA-256。计算前将三个物理量规范为无多余小数尾零的十进制文本，再以键排序、紧凑 UTF-8 JSON 编码。此摘要供装配引用核对内容一致性。输入由调用方提供，本模块没有发布权限、可信发布库或签名验证，无法凭一份自行声明的 JSON 证明真实发布。
- `AssemblyBudget.required_positions` 是当前分支独立确定的必需装配位置清单。每个 `Position` 指定位置路径、零件、选用设计修订、选用发布证据的 `evidence_sha256` 和可选零件上限。项目与合成标记须一致。提案可明确引用从主线继承的旧发布件。历史修订不会自动顶替新选用的修订。
- 重复引用同一位置只计一次，同一零件的不同安装位置分别计重。同一位置出现不同修订、来源摘要或上限即拒绝。同一发布修订的来源冲突、同一材料修订的密度冲突、同一几何修订的文件或体积冲突也拒绝。分析、网格与运行数量不参与计重。
- 缺少已选质量记录或缺少选用摘要时，`missing_positions` 列出位置，`verdict=incomplete`，仅返回 `subtotal_kg`。正式总重和总成余量为 `null`。空必需清单拒绝计算。调用方须提供完整的装配位置清单，系统无法推断整个漏列的装配位置。
- 使用未舍入的十进制值，余量等于上限减实际质量，等于上限即达标。未设零件上限时该位置的判定留空。T10 反例中，设计 1.52 kg 对 1.50 kg 仍超出 0.02 kg，CAE 1.48 kg 不会代替设计值。当前不执行 CAE 质量调整。

## M0 原生件的只读核对

```powershell
.\.venv\Scripts\python.exe -B -X utf8 scripts/cad_mass.py inspect-m0 ..\tmp\m0next01\native1\geometry.json
```

仅支持本次 SolidCraft 双版本回读格式。检查同目录 `native.json` 的摘要与嵌入记录、原生件和 STEP 的文件名及双侧摘要、重开记录、筋厚和毫米单位，并核算体积与示例密度对应的质量。沿用 M0 跨内核体积差限 10⁻⁵ mm³，仅在读取浮点报告时允许质量换算尾差 10⁻¹⁵ kg。没有重新调用几何内核。该命令执行成功只表示资料间核对一致。

2026-12-19 读取 `native1`，`geometry.json` 的 SHA-256 为 `af30b0ae9c3a1fdf4c4e854aeb198c07b1f5836aeac736eb1d2210f87b02ffa2`。目录中 10 个文件在核对前后的修改时间与内容摘要一致。

| 修订 | 体积 mm³ | 示例密度 kg/m³ | 待发布质量 kg |
| --- | ---: | ---: | ---: |
| R04 | 66955.32210688092 | 2700 | 0.1807793696885785 |
| R05 | 68011.32210688086 | 2700 | 0.18363056968857833 |

两版均缺 CAD 发布记录与设计材料修订，返回 `status=pending_publication`、`budget_eligible=false`、`material_revision=null`。原件及其质量未写入预算，未执行签署、求解或工程验收。

## 专项回归

```powershell
.\.venv\Scripts\python.exe -B -m pytest -q tests/unit/test_cad_mass.py
$paths = @('backend/vibe_engineering/cad', 'scripts/cad_mass.py', 'tests/unit/test_cad_mass.py')
.\.venv\Scripts\ruff.exe check @paths
.\.venv\Scripts\ruff.exe format --check @paths
.\.venv\Scripts\mypy.exe @paths
```

覆盖重复引用、同件多位置、漏件、旧修订、来源和上限冲突、材料与几何修订不一致、无效物性和单位、草稿、CAE 误用、上限相等与微量超限、命令行中文路径、待发布文件替换和质量不符。
