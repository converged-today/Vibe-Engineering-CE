# 当前进度与原型核对

2026-12-22 · 个人版开发预览 · 基线 `personal-v1 / 8660ff1` · [开发指南](development.md) · [后续计划](roadmap.md)

**五个架构阶段均可运行，V1 仍有缺口。** 第 10 章矩阵共 75 项，含 57 项 P0、17 项 P1 和 1 项 P2。以下是分项证据，尚无整项工程放行记录。

## macOS 验证范围 · 第 02–12 章

[隔离回归](development.md#macos-日常开发)通过 Python 3,699 项、Node 333 项、Chrome 74 项，另通过 4 组浏览器组件、1 项资源构建、11 组构建产物场景、批次断线重送、STEP 共享准备、助手联测和菜单栏自测。缺工具、实机归档或指定环境，跳过 Python 258 项、Chrome 5 项。以上使用隔离工作区和合成数据，未调用原生 CAD、网格工具或工程求解器。

**精简源码包**用已缓存的依赖在中文及含空格的临时路径离线复建，Python 3,629 项、Node 322 项、Chrome 74 项通过，分别跳过 328、11、5 项。缺件与实机限制单列，不与完整仓累加。

| AC | 已验证的操作与边界 |
| --- | --- |
| 007–017 | [项目中心](../frontend/tests/personal.spec.mjs)隔离示例和自建项目。[标签](../frontend/tests/tab-menu.spec.mjs)支持关闭其他页、关闭右侧、溢出搜索和本次会话重开，草稿与历史分开。720 × 840 下鼠标、Enter、空格可在工具页、插件页和分屏切换目录与助手，保留键盘焦点。[密集关系图](../frontend/tests/flow-density.spec.mjs)和[工况分组](../frontend/tests/trial-groups.spec.mjs)覆盖图上定位与重送。 |
| 013–017、021、023 | [两个装配位置](../tests/live/v1-assembly-positions.cjs)分别引用 V9 与 V8，图树表单独定位。只读查看不改变采用，不启动总成求解。[工程事件](../tests/unit/test_project_domain.py)按保存点记录升版、采用、采信和报告锁定。配合、基准和刚体变换由用户复核。 |
| 027、030、033、041 | [外部网格](../tests/live/v1-analysis-external.cjs)迟到回执只回原方案。[STEP 工况](../frontend/tests/step-cases.mjs)复制不带确认或结果。[票据](../frontend/tests/step-submissions.mjs)按工况、方案、网格及条件核对。使用合成网格和票据。 |
| 037–043 | [外部网格批次](../tests/live/v1-model-batches.cjs)覆盖断线重送、撤销与局部重试。[STEP 共享准备](../tests/live/v1-mesh-plans.cjs)用合成网格验证撤销模态不影响静力，独立振子从第 250 步派生，原尝试不变。 |
| 038、040、042 | [桌面服务](../tests/unit/test_mac_desktop.py)重连、旧身份拒绝、空闲退出与日志轮换。真实 Mac 子进程采样，合成超量暂停和[跨工作区预算](../tests/unit/test_resource_scheduler.py)。[日志](../tests/unit/test_job_live_log.py)跨片段续读并拒绝替换。 |
| 044–051、053 | [八类独立模型](../frontend/tests/analysis-trials.spec.mjs)支持工况预检、冻结、确认、回读、曲线对比、CSV、SVG 和双记录 JSON 导出。[缺采样或摘要错误](../tests/unit/test_trial_models.py)拒绝提取。模拟不能采信。[求解器切换](../tests/live/v1-solver-review.cjs)展示差异，隔离专属参数。 |
| 052、055–059 | [静力报告](../frontend/tests/static-report.spec.mjs)按同份合成 FRD 分别引用位移和节点 Mises 峰值，保留单位、节点、单元和平均方法。[静力双视口](../frontend/tests/statics-comparison.spec.mjs)对照同工况、同输入的两次运行，独立探针、剖面与 CSV。模态按原始阶次核对，保留零频与重根。[质量明细](../frontend/tests/mass-ledger.spec.mjs)区分实例、缺项与附加质量。 |
| 060–062 | [资料](../frontend/tests/document-files.spec.mjs)支持附件换版、外链核对、两版并列锁定、PDF 原文定位、单位冲突处理及导出。[单系统迁移](../tests/unit/test_device_restore_documents.py)复核受管副本，未收存的外链仍需处理。 |
| 018、063–069 | [助手联测](../tests/live/v1-assistant.cjs)覆盖 CLI、Skill、只读 MCP、暂停撤权、6 → 8 阶及单频 10 → 12.5 Hz。丢失响应后查询原号，仅一次写入。[未知回执](../tests/unit/test_agent_receipts.py)不重发。[映射诊断](../tests/unit/test_agent_mapping.py)只解释歧义，换网格后建议失效。使用本机合成协议。 |
| 070–074 | [工程事件](../tests/live/v1-project-activity.cjs)刷新后按锚点续读，1 MiB 以上附件分块核验。[旧工程升级](../tests/unit/test_upgrade_flow.py)迁入旧 Flow 判定和合成场证据。[归档介质](../tests/unit/test_archive_media.py)用临时目录模拟断盘，按原摘要补回受管附件，拒绝同名异内容。[清理](../tests/unit/test_cleanup.py)复查引用。[精简源码包](../scripts/export_source.py)从 Git 索引构建，核对 54 项 npm 和 32 项 Python 依赖的许可元数据。 |

## 界面和交互 · 第 02、11 章，AC-009、012、017

[三屏复测](../tests/live/v1-preview-check.cjs)使用 Chrome 159、1630 × 970、设备缩放 1、画布 62%。参考图为产品仓 `预览/` 中的原始 PNG。差异率统计整屏中任一 RGB 通道绝对差大于 24 的像素占比，仅用于定位差异。

| 预览与操作 | 状态和尺寸 | 差异率 |
| --- | --- | --- |
| vtflow · 展开气缸体方案 | 目录、工作区、助手宽 275、1019、336 px。V8 被采用，整机 318 Hz 达标。T1 为 5.5 mm 待复算，T2 为 651.5 Hz | 4.747% |
| vtdrawer · 选 T1，打开历史 | 抽屉宽 435 px。5 mm 历史列出 665、668 Hz 及 163 MPa，当前 5.5 mm 无结果 | 4.791% |
| vtmatrix · 对比并选 T1 的 5 mm 历史 | 对比框 1080 × 688 px。V8、T1 历史、T2 分别为 638、665、651.5 Hz。表格比参照上移约 1 px，高约 2 px | 4.454% |

以上均为演示值。完整离线包已按发布摘要核验。[其余七屏](../tests/live/v1-interface.cjs)按《05-界面核对》原尺寸检查。插件中心和详情、CAE 分屏、CAD 单页和分屏、表格检索、前端盖状态通过。前端盖移除 H04 后显示 7/8，恢复后通过，历史记录仍为 512.4 Hz。除 CAD 分屏外，六屏差异率为 2.143%–6.439%。CAD 分屏的参考图仍在加载左侧历史模型，工作台加载完成后显示只读 V7，整屏差异率为 12.139%。

[交互原型同屏比对](../tests/live/v1-session.cjs)使用 1440 × 900 的 Chrome 159。整帧软件渲染下 Flow、展开方案、表格和项目中心均为 0 像素差异。默认渲染各差 5、66、2、0 个像素，通道最大差 6、4、5、0。前三屏未过严格门槛。表格选中工况后，CE 按第 02 章展开左栏，原型保留折叠。

[Web 建模](../tests/live/v1-session.cjs)验证 V8 的 T1 草稿由 5.5 改为 6 mm，重开还原，装配仍采用 V8，旧模态值未带入。[便携恢复](../tests/live/v1-portable.cjs)在新浏览器、新端口和空工作区复核原生几何、预览和摘要，拒绝损坏件与旧设备索引。均属同机验证。

## 功能缺口

| 阶段与编号 | 仍需开发或验证 |
| --- | --- |
| M0 · AC-001–006 | Windows 复现 4 → 5 mm 改型，逐孔核对二阶单元、节点和自由度。缺 H04 时 7/8 且零派发。AC-005 缺预先约定的独立基准、容差和振型配对。 |
| M1 · AC-007–018 | 默认渲染差异、真实模型换版后的引用与失效链、Windows 插件路径及文件锁。 |
| M2 · AC-019–026 | 原生编辑、共享文档与撤销、几何重放、按位置复算、非刚体装配换版和映射歧义须用目标 CAD 复验。 |
| M3 · AC-027–043 | 实机复核静力、模态、接触和预紧。STEP 批次已覆盖静力与模态的准备阶段。尚须验证复杂装配到报告的依赖、通知送达和真实求解器检查点。失联进程不自动接管。 |
| M4 · AC-044–054 | 八类分析仍需真实模型、白名单输入、工程求解和原件提取。各分析类型的工程场对比及导出待补。Abaqus 副本和 ODB 回传限 P2 支持组合。 |
| M5 · AC-055–069 | 复核真实应力与质量、跨机报告原件、目标 CLI 和工具权限。助手设置写入限模态阶数与谐响应单频，计算仍须单独确认。 |
| M6 · AC-070–075 | 还需验证物理归档盘、旧工程真实求解档案、第二台设备和独立见证断电。**完整仓严格发布检查未通过。** 精简包剔除 39 个样件、17 张预览图、手册正文和站点图标，保留来源和许可清单。 |
