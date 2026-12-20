# 开源个人版 V1 · 首批联调与验收

本批验收限于 M1 工作台和 M0 既有能力接入。测试通过表示下表列出的操作已经复现。尚未给任一整项签发工程放行结论。[75 项审查](v1-audit.md) 记录了旧实现和剩余缺口。

## 基线与分工

2026-12-19 本机，Windows，Python 3.12.10、Node.js 24.15.0、Vite 8.4.1、Playwright Chromium 159.0.8154.6。CE 以 `ba90fa07f5b71900941edc9d5416b59c27c2b945` 加当前工作区为准，锁文件为 `uv.lock`、`frontend/package-lock.json`。个人版 V1 文档提交 `8660ff18ce56a11f8e9ebd0d5feab4fa1e3a838f`。

| 归属 | 对应条目 | 实测与证据 |
| --- | --- | --- |
| 窗口一 · 本机会话 | AC-007、009、016 | [接口](../backend/vibe_engineering/api/personal.py) 按工作区保存一份带版本和摘要的 SQLite 会话，条件更新阻止旧窗口覆盖。已验证重开、竞争写入、回滚、损坏拒读和工作区隔离。见 [接口测试](../tests/unit/test_personal_api.py)。 |
| 窗口二 · 图树表 | AC-012 | [浏览器脚本](../tests/live/v1-flow.cjs) 在 30 个位置核对目录、表格、关系图、版本检索、排序、定位折叠成员和工况。切换后采用版保持 V8，采用质量 28.4 kg。 |
| 窗口三 · 方案和历史 | AC-009、017 | [浏览器脚本](../tests/live/v1-trials.cjs) 验证 V8-T1 的 5.5 mm 待算状态不会借用 5 mm 历史结果，T2 重开保留，回到采用版仍可找回草稿。从旧快照生成 V9 仅关联选用记录，V8-T1 与 V9-T1 独立。历史复算使用演示队列。 |
| 中控 · 项目中心 | AC-007 | [项目测试](../frontend/tests/personal.spec.mjs) 新建同名系统，按稳定身份检索、收藏、切换和重开。 |
| 中控 · 工作台和实机 | AC-001、009、012、017 及第 03、04 章局部 | [集成测试](../tests/live/v1-session.cjs) 以互相独立的浏览器上下文验证后端重开、过时写入拒绝。检查原生编辑器、真实归档和截图。连续切换操作按序保存，同一渲染周期同步三个视图。 |

### 对照范围

CE 使用 V1 随附的 `原型源码` 模块、图标、图片、样式和示例，入口改为 [CE 工作台](../frontend/src/v1/index.js)。没有嵌入原型 HTML。页面状态走 [本机会话](../frontend/src/v1/session.js)，存储失败和并发冲突不静默覆盖。大型原生文档与预览按工作区分隔保存在浏览器，尚无跨设备迁移保证。会话是 UI 恢复数据，不能充当作业票据或正式运行。

同一台机器、同一 Chromium、中文、1440 × 900，每页 1,296,000 像素。对照源是文档包的 `01-交互原型.html`，实测目标是 CE 构建产物经 FastAPI 加载后的页面。

| 画面 | 不同像素数 | 单通道最大差值 |
| --- | ---: | ---: |
| VibeFlow 关系图 | 0 | 0 |
| 气缸体展开方案 | 0 | 0 |
| 表格 | 40 | 2 / 255 |
| 项目中心 | 0 | 0 |

表格差异在类型和状态下拉框的圆角边缘，计算样式和矩形位置一致。其余页面尚未逐一截图比对。本机截图位于 `E:\VibeCAE\outputs\Vibe-Engineering-CE\Personal-V1\shots`。

- 本机挂载 SolidCraft 0.64.0，实际读到 1 个实体、15 条特征时间线记录。气缸体 V8-T1 从 5.5 mm 改为 6 mm，保存重开读回 6 mm，装配仍采用 V8，模态值留空。
- 挂载实机归档时「＋」新增只读查证入口。载入 R04 `Rztnykz9i` 与 R05 `Rc5fj00ri`，验证输入和场文件摘要、运行号、票据以及振型覆盖。R05 第三阶 10383.070 Hz，H04 对应 CAD 面 48、76 个单元面、174 个支承节点。此包使用模拟复核，未采信。该入口没有写入示例分析。
- 上一批新增的独立看板与个人视图代码已删除。旧版工作台保留在独立的历史验证入口，仅供工具回归及离线导出。V1 默认服务不注册提案接口。CAD、网格、求解器和按运行查证代码保留。
- 开发仓的忽略规则已为 `backend/vibe_engineering/workspace` 源码包开例外，用户工作区继续忽略。仅复制 Git 已跟踪和未忽略的前后端文件到隔离目录，用现有依赖验证后端导入与前端构建，JS 摘要一致。完整干净安装仍待验证。

## 回归与复现

按 [README](../README.md) 准备环境后，使用隔离目录运行。下列路径中的归档均只读，数值测试使用固定参考源码与解释器。

```powershell
$env:VE_PERSONAL_KIT = 'E:\VibeCAE\vibe-engineering-docs\docs\personal-v1'
$env:VE_CE_MODAL_ARCHIVE = 'E:\VibeCAE\outputs\Vibe-Engineering-CE\M0-20261219-Rztnykz9i-Rc5fj00ri-design'
$env:V1_SHOTS = 'E:\VibeCAE\outputs\Vibe-Engineering-CE\Personal-V1\shots'
npm --prefix frontend run build
npm --prefix frontend test
.\.venv\Scripts\python.exe -B -X utf8 tests\live\v1-suite.py
.\.venv\Scripts\python.exe -B -X utf8 -m pytest -q -rs
```

主环境 pytest 975 项通过，8 项跳过。参考环境的 51 项数值回归覆盖其中 7 项，另 1 项硬链接保护在允许创建测试硬链接的本机临时目录补验。两次运行有重复用例。Playwright 19 项通过，其中 18 项属于历史验证。另有 3 组 V1 构建产物联调。改动范围的 Ruff 和 mypy 通过。Vite 提示主包约 5.57 MB，包含 V1 示例图片及可视化资源。

```powershell
.\.venv\Scripts\python.exe -B -m pytest -q tests/unit/test_cad_release.py::test_linked_source_or_archive_is_rejected
$env:PYTHONPATH = 'E:\VibeCAE\tmp\m0next01\ref\backend;E:\VibeCAE\Vibe-Engineering-CE\backend'
$env:VE_CE_SUPPORT_REGRESSION = '1'
..\Vibe-CAE\.venv\Scripts\python.exe -B -X utf8 -m pytest -q tests/unit/test_m0_compare.py tests/unit/test_m4_pair.py tests/unit/test_m4_modal.py tests/unit/test_m4_support_report.py
```

## 下一批优先项

1. AC-005 仍缺独立模态参考、容差约定与人工复核，先登记可比的独立来源。
2. AC-008 按第 02 章核验固定页、分屏焦点、历史页锁定与切换工作区。AC-016 补齐工程文件发布、登记和中断恢复，逐步移出依赖浏览器的大型 CAD 数据。
3. 将真实运行票据、冻结输入及结果提取接入 V1 作业与分析页。示例中的求解器、队列、模型回复及报告仍用于交互演练，完整十类分析和发布验收均未完成。
