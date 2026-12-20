# V1 第二批 · 固定页、工程恢复和真实求解票据

2026-12-19 本机联调。基于开源个人版 V1 `8660ff18ce56a11f8e9ebd0d5feab4fa1e3a838f` 第 02、05、08、09、10、11 章。CE 基线为 `ba90fa07f5b71900941edc9d5416b59c27c2b945` 加两批工作区改动。Windows、Python 3.12.10、Node.js 24.15.0、Chromium 159.0.8154.6、SolidCraft 0.64.0、CalculiX 2.24。本批通过的范围见下表，完整产品状态仍以 [75 项审查](v1-audit.md) 为准。

| 窗口与编号 | 已在本机复现 | 仍需单独验证 |
| --- | --- | --- |
| 工作页固定与分屏 · AC-008 | Flow 常驻，跟随页与固定页独立，切焦点保持左右顺序，恢复工况备注、俯视及 120% 缩放。历史 DEMO-490 保留 V7 和只读上下文。SolidCraft 修改为 6 mm 后立即关页、刷新、重开，回读 6 mm，总成仍采用 V8。 | CAE 未应用字段按第 11 章保留在当前会话内。未验证 SolidCraft 相机和撤销栈跨进程恢复。 |
| 工程存储恢复 · AC-016 | 写入、发布、登记三处强制终止子进程，重开均读到原修订。未提交脏页写入数据库、已提交但未收到回执两种情况也已复测。提交后重送同一命令不重复登记。 | 实测为进程中断。物理掉电、灾备介质和大型原生文档跨设备迁移未覆盖。 |
| 真实求解票据 · AC-037 | 从工作台运行 R05 八孔模态，按钮连击、并发重送、回执丢失后重送都保留原票据。主动重算使用相同冻结字节、新请求、新票据与新运行。关闭工作页、切页及服务重启后按原票据回查。 | 本轮接入固定公开件。未将任意编辑中的模型、四孔或其余分析接入实机队列。运行中服务异常退出后的进程重连仍属 AC-040。 |

## 工作台与原型核对

在 1440 × 900 中文 Chromium 窗口分别操作 CE 和 V1 离线原型。对比固定的 V8-T2 和跟随的 V8-T1，分屏工作区截图逐字节相同。关系图、方案展开和项目中心截图无差异。最后一次整套回归中，表格两个原生筛选框的边缘共 40 像素不同，单通道最大差值 2 / 255。截图放在 `E:\VibeCAE\outputs\Vibe-Engineering-CE\Personal-V1-B2\shots`。

- [分屏测试](../tests/live/v1-panes.cjs) 在打开窄屏属性区之前进行原型比对。固定页显示 T2 的 651.5 Hz 时，与它并排的 Flow 仍显示 T1。
- [恢复测试](../tests/live/v1-recovery.cjs) 从「本地存储 → 恢复为副本」读回 T2。原系统继续查看 T1，副本不接管旧任务、记忆和执行授权。模拟当前状态不可读时，可以把较早的已校验保存点导出为备份，未向原工程写入。
- [实机联调](../tests/live/v1-real.cjs) 使用原有底部作业面板和监控对话框。新增的保存点选择、真实提交确认和运行日志使用 V1 控件，按功能验收。没有把归档场或演示曲线贴到新运行上。

## 工程保存与恢复

[工程存储](../backend/vibe_engineering/workspace/project.py) 以 `project.vibe` 定位工程 UUID、格式版本和 `data/project.sqlite`。工作台可恢复状态经 `data/staging` 暂存、回读、校验，按指纹发布至 `data/objects/sha256`，最后登记修订。提交冲突不覆盖旧版本。旧版 `personal.sqlite3` 保持只读。未提交的相同内容可在重试时复用，其他孤立文件统计在 `pending`，查询时不自动删除。

`GET /api/personal/recovery` 提供已核验的保存点、损坏修订与暂存统计。`GET /api/personal/recovery/{revision}` 读取具体保存点。恢复时仅复制所选系统，来源系统、修订和摘要随副本留存。单次工作台请求仍限制在 1 MiB，大型 CAD 文档及预览仍依赖当前浏览器的 IndexedDB。工程副本不包含独立求解目录。

[故障注入](../tests/unit/test_project_recovery.py) 覆盖写入中断、发布后未登记、登记后未提交、SQLite 脏页落盘和提交后未响应。前四种重开读取旧修订，第五种读到新修订。重试后的完整性检查均为 `ok`。另测磁盘写满、内容损坏、清单缺失、目录迁移及旧库迁移中断。

## 实机证据

服务在启动时配置程序和固定输入。UI 只发送请求号。只有配置的输入摘要与读入的历史 R05 输入完全相同，才在该记录旁提供运行入口。另一个已核对八孔样例的输入注释不同，不能互换票据。固定文件分别为以下两项。

| 文件 | SHA-256 |
| --- | --- |
| CalculiX 2.24 ccx.exe | `169fd8aa08231db949e8e68ab7cbf84c3b6d477638bf154593ab085936270f71` |
| R05.inp · M0 八孔 | `98aa7ed59f2044779e77c6b114c277d2e88bd8d7ee2284877e13589ff6f6eaba` |

浏览器联调原始证据在 `E:\VibeCAE\outputs\Vibe-Engineering-CE\Personal-V1-B2\evidence\ce-v1-yl1btm2s`。见 `test-receipts.json` 和各作业的 `jobs/<job_id>/run`。

| 操作 | 票据 | 运行 | 进程 |
| --- | --- | --- | ---: |
| 首次提交及重送 | `ticket-c9b760b0469b4f59be3f94a13574f506` | `run-681e228c055347efad0671b241c8f403` | 35220 |
| 主动重算及回执丢失重送 | `ticket-e1601913f8b24be685dcba8c65c2cf47` | `run-8683fae45c1b4533b1c9ed627ccedd20` | 42048 |

两次运行退出码均为 0。六阶频率依次为 5723.870、10373.790、10383.070、16827.910、16834.200、19483.160 Hz。校验了冻结输入、启动身份、求解日志、DAT 频率表、FRD 六阶位移场及固定孔约束。成功日志仅提供按票据校验后的末尾 4 KiB。输出校验失败时不回填其他运行的值。相同输入复跑不能替代 AC-005 的独立基准，结果未采信。

## 复现

按 [README](../README.md) 设置本机文档、对比包和求解程序环境变量，再从 CE 根目录运行。实机脚本会在独立临时目录生成新运行，保留证据时另设 `VE_V1_EVIDENCE`。Windows 长路径下，求解程序只使用核验为同一目录的可用短路径。缺少有效短名且路径超过求解器限制时会提示缩短工作区路径。

```powershell
npm --prefix frontend run build
npm --prefix frontend test
.\.venv\Scripts\python.exe -B -X utf8 tests/live/v1-suite.py
.\.venv\Scripts\python.exe -B -X utf8 -m pytest -q -s tests/unit/test_project_recovery.py
$env:VE_TICKETS_CCX = $env:VE_V1_CCX
$env:VE_TICKETS_COMPARE = $env:VE_V1_DECK
$env:VE_TICKETS_R05 = 'E:\VibeCAE\outputs\Vibe-Engineering-CE\Fixed-Conditions\candidate\proposals\P0001\jobs\d017c3e760cbc3ec\review\jobs\J20261219-001\input\R05.inp'
.\.venv\Scripts\python.exe -B -X utf8 -m pytest -q -rs
```

本轮后端主环境 1013 项通过，8 项跳过。按 [首批补测方式](v1-integration.md) 在固定参考环境复跑 51 项数值测试，覆盖其中 7 项，另 1 项硬链接保护已在本机临时目录补测通过。Playwright 19 项和 6 组构建产物联调均通过。Ruff、mypy 通过。Vite 仍提示包含示例资源的主包约 5.58 MB。

单独在本机 8776 预览的隔离工程中从「本机作业」提交一次。获得 `ticket-ea36525bfa224ff6a835b0ed5dd951ac` 和 `run-6cc0405e2fef4b42af892e8b21ca2ac3`。加载最终服务代码并重启后，只有这一张原票据，频率和已核验日志均可读取。前端脚本与样式的 SHA-256 均与构建目录一致。原 8775 工作区保留。
