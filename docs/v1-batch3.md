# V1 第三批联调与验收

依据个人版 V1 `8660ff18ce56a11f8e9ebd0d5feab4fa1e3a838f` 第 02、03、04、05、08、09、10、11、12 章。Windows 本机使用独立目录运行。证据根目录为 `E:\VibeCAE\outputs\Vibe-Engineering-CE\Personal-V1-B3`。结果分别记录真实数值计算、同机跨目录恢复和持久化故障模拟。

| 验收项 | 本轮结论 | 仍需验证 |
| --- | --- | --- |
| AC-037 幂等提交 | 自带模型和固定八孔均验证了重送、重算、服务重启和票据回查 | 其他求解器和跨服务派发 |
| AC-035、036 静力与模态 | 独立实体网格已实算，静力位移及反力可核对 | V1 C 组悬臂梁应力探针、A 件三组模态配对及独立参照 |
| AC-071 归档恢复 | 单系统原生设计及预览在空目录恢复，损坏包拒绝 | 第二台物理设备、完整数据库、外部依赖与实机归档迁移 |
| AC-016 存储事务 | 21 个模拟场景通过。另测 CAD 丢失和等长损坏，未发布新修订 | 实际切断电源、控制器及介质缓存行为 |

## 自带模型求解

从「本机作业 → 打开 INP」选择 [悬臂模态](../examples/personal-v1/cantilever.inp) 或 [拉伸静力](../examples/personal-v1/axial.inp)。需先按 [README](../README.md) 配置本机 `--ccx`。仅运行自带模型时无需 `--modal-deck`。固定八孔沿用原有输入摘要限制。VibeCAE「导入外部网格」继续只做检查，未将检查摘要用于计算。

[输入解析](../backend/vibe_engineering/solver/model_input.py) 校验连接、材料、截面、支承、分析步及上限，压缩稀疏编号后按白名单重新生成求解文件。仅支持自包含的 C3D4、C3D8、C3D10 各向同性线弹性实体，单步模态或集中力静力。原文上限 2 MiB，最多 12,000 节点、30,000 单元和 24 阶。输入采用一致单位制，不推断或换算单位。未实现任意 STEP 自动网格划分、接触、非线性、外部引用及通用 INP 语法。

[模型接口](../backend/vibe_engineering/api/models.py) 的 `POST /api/personal/models` 只冻结原文与规范化输入，分别返回 SHA-256。在对话框确认后才向 `POST /api/personal/models/{model_id}/jobs` 发送请求号。查看 `GET /api/personal/model-jobs` 和按作业号查询的详情。与固定八孔共用单并发执行器。服务重启不补派历史请求，运行身份不明时保留待核实状态。结果未自动采信，未写入 V8 或试验方案。

[构建产物联调](../tests/live/v1-models.cjs) 的实机证据在 `evidence/ce-v1-vsug7fyg/model-receipts.json` 和同级 `model-jobs/<job_id>/`。每次对照原文、实际求解输入、DAT、FRD 和日志的摘要。求解器为本机 CalculiX 2.24，程序 SHA-256 为 `169fd8aa08231db949e8e68ab7cbf84c3b6d477638bf154593ab085936270f71`。

| 操作 | 运行号 | 进程号 | 核对值 |
| --- | --- | ---: | --- |
| 悬臂模态首次提交及重送 | `run-44a7c49bc49140d4a9c5b8aefae8e8da` | 30408 | 1332.291、1332.291、4113.257、6997.118 Hz |
| 主动重算 | `run-90257435bdd145a2a4e40050b193dc27` | 25948 | 新票据和运行号，四阶相同 |
| 轴向拉伸 | `run-6e211567ac0e44219831fbcb09190c6b` | 18104 | 最大位移 1.904762 × 10⁻⁸ m，X 向支承反力 −400 N |

拉伸试件边长 0.1 m，泊松比为零，弹性模量 210 GPa。端面四节点各受 100 N。按 FL/(EA) 计算轴向位移，允许相对误差小于 10⁻⁵，反力残差小于 0.001 N。另在 `evidence/ce-v1-tkybqcp8` 回归 R05 八孔固定输入，首阶 5723.870 Hz。AC-005 的独立参考仍缺。

## 大型 CAD 恢复

[原生编辑器](../frontend/src/v1/native.js) 将超过 96,000 字符的文档及预览按内容摘要写到 `data/cad/sha256`。文档和历史可引用同一对象。读取、保存会话与导出时核验摘要。最新保存点所需文件损坏时保留工程，允许导出完好的早期保存点。旧 IndexedDB 记录须在原工作区、原浏览器内重新导出，缺少原件时禁止用样例补齐。

在「本地存储 → 导出备份」确认资料和体积。在目标工作区进入「恢复为副本 → 选择备份文件」，确认后才创建独立系统。没有外置文件时沿用 JSON。含外置文件时生成无压缩 ZIP，内含 `manifest.json`、`state.json` 和去重后的 `blobs/`。单文件上限 256 MiB，整包 1 GiB，最多 1024 个内容对象。系统状态与工作区写入各受 1 MiB 限制。副本不接管执行授权、个人对话或历史作业。摘要用于完整性检查，导入时仍应选择可信来源。

[双工作区测试](../tests/live/v1-portable.cjs) 先用 SolidCraft 生成 6 mm 气缸体，将导出的 184,547 字节 STEP 非链接导回作为第二实体，以验证大文档往返。两实体重叠，仅用于存储验证。导出后关闭源服务和浏览器，使用不同端口、新浏览器及空工程目录。仅通过备份包传递设计。两端的原生文档与预览逐字节摘要一致，16 个特征、两实体体积和筋厚一致。目标原工程仍为 4 mm。截断包、外来浏览器键、重复路径、路径越界和夹带授权均有拒绝测试。

证据见 `evidence/ce-v1-c8mxl9gs/` 的 `cad-receipt.json`、`test-cad.zip`、`destination/verified.json`。文档 194,683 字符，ZIP 500,268 字节。另有 [服务端回归](../tests/unit/test_portable.py) 使用 8,388,735 字节合成内容。没有在两台物理设备上复验。

## 断电恢复模拟

[故障脚本](../scripts/power_loss.py) 只操作临时合成工程，使用真实文件和 SQLite，在脱机副本模拟丢写、残缺写入和数据损坏。原工程默认使用回滚日志，WAL 用例独立启用。中控复跑记录为 `acceptance-power.json`，分工窗口原始记录为 `power-loss.json`。

| 模拟阶段 | 通过 |
| --- | ---: |
| 写屏障前丢失或残缺写入 | 3 / 3 |
| 内容发布中断与未登记对象 | 4 / 4 |
| 登记、脏页回滚与提交后重送 | 3 / 3 |
| WAL 截断与损坏 | 4 / 4 |
| 提交后文件、目录与索引损坏 | 7 / 7 |

已修复暂存目录丢失阻断历史读取和请求号索引损坏误报成功。Windows 同卷发布请求写穿。损坏场景的通过标准包括阻断不可信修订、保留现场和从有效保存点恢复。完整日志丢失且脏页已经写齐时，仅凭主库无法推断原提交边界。本机没有执行物理断电或系统重启。

## UI 与回归

在 1440 × 900 下按相同顺序核对 V1 原型。VibeFlow、方案页、项目中心、分屏截图一致。表格有 40 个像素存在色差，最大通道差 2。新增 INP 确认、输出和 ZIP 备份对话框复用 V1 作业面板、对话框和按钮，按功能与截图验收。原型没有这些实机对话框的独立像素基准。截图保存在 `shots/`。

主环境 pytest 1137 项通过、8 项跳过，报告为 `pytest.xml`。固定参考环境复跑 51 项覆盖其中 7 项，本机临时目录补跑 1 项硬链接测试。Playwright 19 项、构建产物 8 组联调、Ruff 和 mypy 均通过。Vite 仍提示主包约 5.59 MB。独立预览监听 8777，已核对脚本和样式与构建产物摘要一致。

按 [第二批联调](v1-batch2.md) 设置固定输入与 `VE_TICKETS_*` 变量、按 README 设置 `VE_V1_CCX`、`VE_V1_DECK`、`VE_CE_MODAL_ARCHIVE` 和 `VE_PERSONAL_KIT`，然后在 CE 根目录运行。补测环境见[首批联调](v1-integration.md)。

```powershell
$env:VE_MODELS_CCX = $env:VE_V1_CCX
$env:VE_V1_EVIDENCE = Join-Path $PWD 'workspace\v1-evidence'
$env:VE_V1_DIST = Join-Path $PWD 'workspace\v1-ui\dist'
npm --prefix frontend run build -- --outDir $env:VE_V1_DIST
npm --prefix frontend test
.\.venv\Scripts\python.exe -B -X utf8 tests/live/v1-suite.py
.\.venv\Scripts\python.exe -B -X utf8 scripts/power_loss.py --output power-loss.json
.\.venv\Scripts\python.exe -B -X utf8 -m pytest -q -rs
```
