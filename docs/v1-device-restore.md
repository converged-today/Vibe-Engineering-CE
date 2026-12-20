# V1 单系统 CAD 备份的离线恢复

适用个人版 V1 第 03、04、08、09、10 章，M6 的 AC-071、VER-08/09。[离线脚本](../scripts/device_restore.py)从工作台已导出的可信 VE-P1 单系统 ZIP 建立独立工程。两端使用同版的 `scripts/device_restore*.py`、`backend/vibe_engineering` 和带 SQLite 的 Python 3.12。脚本不启动服务、CLI 助手、网格生成器或求解器。工作台另需 CE 服务及前端资源，打开原生 CAD 还需 SolidCraft。

## 命令行契约

在应用根目录调用。把示例中的 `python` 换成携带的解释器或仓库中的 `.\.venv\Scripts\python.exe`。先在 V1「本地存储 → 导出备份」确认资料可以携出。使用本地目录，父目录预先建好，输出目录与回执文件必须尚不存在。不要在已有工程或传递目录里创建接收工作区。建议先将传递目录复制到接收机本地，断网后操作。

```powershell
# 源机保留原件和 transfer 的本地副本，仅携带 transfer 的副本到目标机
python -I -B -X utf8 scripts/device_restore.py pack --source test-cad.zip --bundle transfer

# 目标机，读 transfer/project.zip 和 transfer/manifest.json
python -I -B -X utf8 scripts/device_restore.py restore --bundle transfer --workspace restored --receipt receipt.json

# 将 receipt.json 单独带回源机，用源机留存的原始文件复核
python -I -B -X utf8 scripts/device_restore.py verify --source test-cad.zip --bundle transfer --receipt receipt.json
```

成功退出码 0，拒绝退出码 2。标准输出为 JSON。建议通过独立可信渠道保留两端输出的摘要。接收时可附加 `--manifest-sha256` 和源机给出的 `manifest_sha256`，复核时可附加 `--receipt-sha256` 和接收机给出的 `receipt_sha256`，均为 64 位小写十六进制。不要从待验文件现场计算期望值。保留原 ZIP 和源机那份核验单，重新打包会生成新的随机值，旧回执不再匹配。

接收端完成后，将 `restored` 直接作为 CE 服务的 `--workspace` 根目录，用新的浏览器配置从根 URL 进入 VibeFlow。此时不再需要传递介质。仅登记一个新系统。先核对原生设计、历史和各网格版本，再开始编辑。请保留接收端的现场记录，回执描述恢复完成时的第 1 个保存点。

## 核验范围

1. 源机只读原包，流式复制为 `project.zip`，使用 [VE-P1 校验器](../backend/vibe_engineering/workspace/portable_zip.py)检查固定路径、唯一条目、大小、清单、状态及逐文件摘要。再次核对原包和副本的 SHA-256 后发布含 `manifest.json` 的新目录。整包上限 1 GiB，最多 1024 个内容对象，单个对象上限 256 MiB，工作台会话上限 1 MiB。
2. 接收端先核对整包，再经 `import_package` 和 `BlobStore` 在目标同卷暂存。[工程检查](../scripts/device_restore_state.py)覆盖父子关系、连线、方案和采用版、设计来源、运行对应的分析和工况、快照、原生文档及预览。拒绝缺文件、跨浏览器私有键、未知顶层字段、外链资料、本机授权、对话、作业和自动执行入口。只接受可信自包含的工作台导出件，文档正文和 CAD 内容仍可能包含机密资料。
3. [网格检查](../scripts/device_restore_mesh.py)仅在节点的 `stepMesh.source` 和 `stepMesh.versions[].mesh` 识别 `step` 和 `mesh`，快照执行同样校验。STEP 通过现有 `inspect_source` 做格式、内部引用和单位预检。网格必须只含节点和 C3D4 或 C3D10 单元数据，逐版检查选择下标、输入与设置对应的 `step-v1` 或 `step-v2` 标识、节点和单元数、连接、方向及二次单元中点。不重建实体，不重新生成网格或验证求解结论。
4. [ProjectStore](../backend/vibe_engineering/workspace/project.py)为副本创建新 UUID、`project.vibe`、SQLite 索引、保存点和独立内容文件。项目中心、系统和当前指针重新建立。保留工程数据与源状态摘要，复位到 Flow、助手只读、空对话、空作业、队列暂停、插件关闭。历史运行保留为记录。暂存和发布后分别重开，核对第 1 个保存点的全量字节、恢复索引和全部文件，最后发布回执。异常包不会登记到目标路径。若在工程已发布后发生介质错误或回执写入失败，请保留现场并换新路径复测，工具不会覆盖或移除已发布工程。
5. 源机复核时重新检查留存的包、核验单和原件，依据原状态与回执中的工程入口摘要重建预期的第 1 个保存点，比较其摘要、设备状态、文件清单、复位结果和整份回执。只携回 `receipt.json` 即可。回执不能证明目标机此后没有编辑或损坏工程。

## 物理设备与隐私

请分别看 `ok` 和 `physical_verified`。[本机采集](../scripts/device_restore_identity.py)只读 Windows SMBIOS 系统 UUID 与本机安装标识，使用每次打包的新随机值、分项前缀和 SHA-256。记录仅含分项摘要或 `null`，不记录机器名、账户、原始 UUID 或工作区路径。不接受机器号参数。复核时会再次读取源机信号，若可读值冲突则拒绝。工程目录、端口、工程 UUID 与浏览器配置的变化均不作为换机依据。

| `physical_status` | 解释 |
| --- | --- |
| `same_signal_unverified` | 至少一项信号相同，不能证实跨物理设备 |
| `insufficient_evidence` | 缺失可比较的固件或安装信号，不能证实跨物理设备 |
| `different_signals_pending_physical_check` | 两项信号均不同，需核对两台实体机的现场记录 |

核验单和回执使用完整性摘要，没有硬件签名。不同信号也可能来自虚拟机、重装和固件变化，记录还可能被重新编写。脚本始终将 `physical_verified` 保持为 `false`，不能通过填写值取得物理验收。实体机见证、接收端工作台打开与几何实测由现场验收另行登记。若固件访问受限，可继续核验工程，物理证据不足应如实保留。

## B4 同机复现与证据

开发机在 CE 源码仓库根目录运行 `tests/unit/test_device_restore.py`。离线接收机无需源码仓和测试数据。未设置环境变量时跳过对应实包。网格测试接受其他合法的现场 ZIP，读取实际版本和字节，对照恢复后的接口及文件。

```powershell
$root = (Resolve-Path '..\outputs\Vibe-Engineering-CE').Path
$env:VE_DEVICE_CAD_ZIP = Join-Path $root 'Personal-V1-B3\evidence\ce-v1-c8mxl9gs\test-cad.zip'
$env:VE_DEVICE_MESH_ZIP = Join-Path $root 'Personal-V1-B4\evidence\ce-v1-icxn940r\with-mesh.zip'
.\.venv\Scripts\python.exe -B -X utf8 -m pytest -q -rs --tb=short tests/unit/test_device_restore.py
```

证据位于 `Personal-V1-B4\device`。同机跨目录、独立进程与内存内 API 回读通过，物理跨机待验。参见 `audit.json` 及各目录中的核验单、`receipt.json` 和 `verify.json`。

| 目录 | 实际核对 |
| --- | --- |
| `cad` | B3 ZIP 500,268 字节。56 节点、34 条设计记录、11 条历史运行。V8-T1 为 6 mm，装配仍用 V8。原生文档 194,802 字节、3 处引用，预览 222,563 字节、1 处引用 |
| `existing-transfer` | 直接使用中控先前打好的 `Personal-V1-B4\transfer` 恢复，未重写原核验单 |
| `mesh-v1`、`mesh-v2` | 两轮真实网格 ZIP 分别为 744,082 和 655,251 字节。每包均含 2 份 STEP、5 份 INP。带孔板保留一次和二次版本，立方体保留三档加密，当前下标分别为 1、2 |
| `local-hardware` | 本机可读取两项信号时另外打包、恢复、复核，两项均相同。可用其中的 `transfer` 副本进行现场联调 |

使用真实文件、独立子进程与 FastAPI TestClient 核对工作台会话、保存点和每份文件。重建外层核验单后，内层截断、重复路径和损坏文件仍被拒绝。既有工作区、冒充设备参数与错配回执均被拒绝。默认 Windows 长临时目录回归 64 项通过，1 项受沙箱硬链接权限限制，已单独复测通过。见 `tests-default.xml`、`tests-link-final.xml`。合成测试包括深层路径失败清理、越界、摘要篡改、丢失引用、快照夹带授权与网格夹带求解卡片。

该流程只恢复 ZIP 已携带的单个系统。原工作区的全量数据库历史、独立运行目录、未随包携带的外部资料与个人配置不在范围内。本次文件与接口证据不覆盖接收端 UI、真实物理跨机或 AC-075 的独立整例复算。
