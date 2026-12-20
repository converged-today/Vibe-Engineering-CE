# 专用物理试验机的保存中断验收

对应 personal-v1 §08 VER-05、§09 第 4–6 节、§10 M1 AC-016。文档基线 `8660ff18ce56a11f8e9ebd0d5feab4fa1e3a838f`。本工具只检查合成工作台工程的保存、重开和重送。实际断电待专用实机和独立见证复核。作业派发、写满、其他日志模式和其他硬件组合另验。

## 打包和运行条件

- 仅限获准、独占、没有用户数据的 Windows x64 专用物理试验机。现场人员按本单位既有试验规程独立负责安全与见证。工具没有电源控制、重启、网络或设备控制功能。桌面电脑、虚拟机、普通重启、强退、系统日志和本仓合成测试均不能代替实机见证。
- 在离线包根目录使用随包的 Windows x64 CPython 3.12.16。保留 `scripts/physical_power*.py`、`backend/vibe_engineering/__init__.py` 和其 `workspace/` 中的 `__init__.py`、`project.py`、`project_files.py`、`project_state.py`。只需标准库，含 SQLite、ctypes、winreg 和 XML 支持。无需 Git、uv、.venv、服务器或其他软件包。
- 要求能读取本机 Windows System 事件及系统和机型标识，系统带 wevtutil.exe。使用本机固定卷上的普通盘符绝对路径，支持中文和长路径。工具在内部处理长路径前缀，命令行无需添加。不能有链接、共享目录、同步软件或其他写入者。每次提供一个已有的独立空文件夹，禁止使用产品工程及其子目录。前后须保留相同软件版本、系统、目录位置与原件。
- 执行人与独立见证人使用不同的代号。代号和资产编号为 1–48 个字母、汉字、数字、下划线或短横线。使用已对齐的 UTC 时间。缺条件时保留待验，勿改日志或绕过检查。

## 准备命令

以下示例假定试验机编号为 RIG01，执行人为 OP01，指定的空目录已备好。每次只做一个阶段，四阶段分别建案。命令会一直等在停点。

~~~powershell
.\runtime\python.exe -I -B -X utf8 .\scripts\physical_power.py prepare --lab D:\Lab\W01 --stage write --operator OP01 --asset RIG01 --dedicated-physical-host
~~~

| --stage | 第二次真实保存的停点 | 预期重开修订 |
| --- | --- | --- |
| write | 合成内容全部写入并 flush，尚未调用暂存文件 fsync | 1 |
| publish | 内容寻址对象已发布并回读，尚未写入登记 | 1 |
| register | 保存点和工程序号已在写事务内更新，尚未提交 | 1 |
| committed | 保存已提交并独立回读，尚未向外发出本次保存回执 | 2 |

工具只在空目录下新建一个随机的 `vibe-power-<case_id>` 目录，使用真实 ProjectStore，SQLite DELETE 日志及 FULL 同步。停点同步并回读 ready.json 后才打印 READY。观察终端每十秒的 HOLD，独立留存资产号、case、case_id、stage、ready_utc 和完整 ready_sha256。等待时间和审计写入会影响缓存行为，试验只代表该停点。没有 READY、等待中断、取消、原件丢失或停点不明的试验均无效。Ctrl+C 可取消，已取消的目录不可复用。

## 重启后的验收命令

专用试验机重新可用后，不要打开或移动 project，不要启动工作台。由独立见证人提供外部记录，在 READY 给出的 case 目录根部放置以下两个独立普通文件。工具只读取这些本地副本，不连接外部记录装置。

1. witness.bin 保存试验机之外的原始记录的逐字节副本。独立保留原件，内容需能复核同一台专机、同一停点持续等待和实际供电中断的先后关系。还须能核对记录来源与时钟。仅有屏幕消失、主机重启或本机日志不足以证明供电中断。
2. witness.json 为 UTF-8 无 BOM 的见证声明。下表列出全部字段。不接受缺项、额外字段、重复字段或复用别案记录。声明和原件都不能由准备程序生成。

| 字段 | 取值 |
| --- | --- |
| kind | 固定字符串 independent_physical_supply_loss，仅在见证属实时填写 |
| case_id、asset、stage、ready_sha256 | 分别填入独立记录的 READY 同名字符串，摘要为 64 位小写十六进制 |
| observer | 独立见证人代号 |
| source | external_recorder 或 independent_video |
| continuous_observation | 布尔值 true，表示连续见证 |
| event_utc | 见证的供电中断时刻，ISO 8601 字符串，带 Z 或 +00:00，严格晚于停点且早于下次启动 |
| original_sha256 | 从独立保管的原件取得的完整 SHA-256 小写十六进制字符串，核对 witness.bin |

下面的路径替换为 READY 中 case 指定的实际目录。只接受本次试验在原机原位置创建的目录。

~~~powershell
.\runtime\python.exe -I -B -X utf8 .\scripts\physical_power.py verify --case 'D:\Lab\W01\vibe-power-<case_id>'
~~~

- 先核对目录身份、软件摘要、基线与合成输入、系统身份及机型摘要、系统日志主机和前一次启动锚点。要求只有一次新启动，且五分钟内同时出现 Kernel-Power 41 和 EventLog 6008。缺失、旧事件、同次开机、正常关机、崩溃、休眠或按键线索等有歧义情况拒绝或留待复查。事件仅作交叉核对，身份摘要也不能独立证明物理设备。
- 核对见证后，按固定白名单读取 project 原始文件和可能存在的回滚日志。仅在新建 replay 副本上打开 SQLite，防止自动回滚改变现场。核对完整性、请求号索引、已登记保存点逐字节回读、残留计数和历史不变。未提交暂存片段可丢失或由重送回收，未登记对象可丢失或经校验复用。重送同号两次应均得到 2，同号异内容须冲突。另存修订 3 后迟到的旧请求仍应返回 2。最终仅有三条登记，无损坏和待回收项。
- 标准输出为 JSON。拒绝输入或证据不足时返回非零，记录 refused，保留终端输出。进入回放后在案目录独占写 result.json，storage_failed 返回非零。不得覆盖失败现场。新试验使用新空目录。
- **退出码 0 只表示存储与证据一致性检查完成。** 结果为 pending_independent_review，physical_power_loss_confirmed 始终为 false。工具无法鉴真外部原件、声明或专机性质。由独立复核人对照外部原件、人员、设备、观察时序和审计摘要，逐案另行签署结论。四阶段任一缺失均不可报整组实机通过。禁止将自动检查结果映射成实机通过。

归档每案的控制台输出、ready.json、原始 project、见证文件和独立原件索引、replay、result.json 及其控制台摘要、构建和设备信息、人工结论和复测关系。涉及设备或人员的材料按受控证据保管。

## 开发侧隔离自测

在已安装 pytest 和 CE 运行环境的开发机上运行以下命令。测试独立生成临时合成工程，用合成身份、合成事件和假见证检查拒绝路径和副本恢复。子进程只结束自身以保留 SQLite 现场，不访问真实系统事件、设备或工程。

~~~powershell
python -B -X utf8 -m pytest -p no:cacheprovider -q tests/unit/test_physical_power.py
~~~

实机准备与验收命令没有模拟开关。自测结果单列为合成回归。
