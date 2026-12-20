# V1 第四批联调与验收

本轮使用个人版 V1 `8660ff18ce56a11f8e9ebd0d5feab4fa1e3a838f` 第 02–05、08–12 章，按[验收矩阵](v1-audit.md)分项留证。Windows 本机证据根目录为 `..\outputs\Vibe-Engineering-CE\Personal-V1-B4`，相对 CE 仓库根目录。第三批工作区和原件保留。

| 模块 | 本轮实测 | 未验范围 |
| --- | --- | --- |
| STEP 与网格，AC-003、020、034、037 | 使用实际 Gmsh 生成体网格，真实 CalculiX 完成单实体模态。可重开、导出、一次挂接、恢复网格版本 | 实体直接编辑、多体连接、任意面支承、同工况收敛、独立数值参照 |
| [设备恢复](v1-device-restore.md)，AC-071、075 | 已制备自带解释器的离线验收包。在本机全新目录与浏览器中验证原生 CAD、历史、网格和回执 | 第二台实体机未接入。完整工作区数据库、外链、独立实算目录和全流程复验待验 |
| [断电工具](v1-physical-power.md)，AC-016 | 合成工程四个停点、重开和重送已回归。随包命令拒绝缺失证据 | 未在实机断电，待专用物理试验机、独立见证与人工复核 |

## 使用本机 STEP

开发环境见 [README](../README.md)。第四批预览独立使用 8778 端口。从「＋ → 打开本地 STEP」选择[带孔板](../examples/personal-v1/plate-hole.step)或[立方体](../examples/personal-v1/cube.step)，点「导入并生成网格」。网格页复用工作页、分屏、返回 VibeFlow、加入 Flow、版本列表和右侧参数区。网格可旋转、适合窗口、切换网格线、下载原件或纯网格 INP。网格设置中可以切换一阶和二阶，自动精细度为 1–10，默认 5。手动目标边长按 m 输入，显示和网格导出采用 mm。

- [接口](../backend/vibe_engineering/api/step_mesh.py)接收自包含 STEP Part 21 原始正文，最多 8 MiB，1–64 个闭合实体。核对明确的长度单位与换算因子，拒绝外部引用、开放壳、歧义单位和越界输入。球面极点已复测，尖锥试件仍可能因 Gmsh 面片重叠被拒绝。
- Gmsh 4.15.2 使用单独的 Windows 子进程和作业对象。核对启动器、配置、绑定、DLL 摘要，生成限时 60 秒。只处理可信本地输入。自动目标尺寸为包围盒最长边除以 `3 + 0.8 × 精细度`，曲面可局部加密。上限 12,000 节点和 30,000 单元。拒绝非正雅可比、minSICN 低于 0.01 或总体积相对偏差超过 10% 的结果。通过导入检查不代表分析精度达标。
- [网格页](../frontend/src/v1/step.js)将 STEP 原始字节、网格字节与设置分开保存。二阶四面体为直边，边中点按 12、23、31、14、24、34 排列。接收端即使未配置 Gmsh，已有网格也可从「＋ → 打开本地 STEP → 网格版本」查看和导出。
- 单实体可选自由状态或固定坐标极值平面。平面选择高亮其上全部完整外表面，包含中间节点，三向平移约束。确认所选范围再输入弹性模量、泊松比、密度与阶数。程序将 MPa、kg/m³ 转为 mm、N、s 一致单位。先点「预检查」，核对输入后在票据页确认运行。网格生成、恢复和预检查不会派发求解，结果不会自动采信。多体网格不自动建立接触和材料关系。

### 计算回读

| 实体和设置 | 节点数 | 单元数 | 核对结果 |
| --- | ---: | ---: | --- |
| 带孔板 40 × 20 × 6 mm，通孔直径 8 mm，默认一次 | 300 | 781 | CAD 体积 4498.4071 mm³ |
| 同一原件，手动 0.003 m，C3D10 | 2942 | 1496 | 最低 minSICN 0.313321，单元 494，网格体积 4502.7203 mm³ |
| 10 mm 立方体，精细度 5、7、9 | 472 / 836 / 1290 | 1665 / 3297 / 5269 | 三档逐级加密，只核对规模 |
| A 件 R05，自动一次 | 1072 | 2626 | 最低 minSICN 0.118634 |
| A 件 R05，8 mm 二次 | 10755 | 5175 | 最低 minSICN 0.202315。未套用历史八孔边界 |

带孔板 M2 的 X 最小平面含 34 个单元面、87 个节点、261 个受约束自由度。材料取 210000 MPa、0.3、7850 kg/m³。CalculiX 2.24 实算前四阶为 3066.083、8612.456、10635.42、17225.45 Hz。运行 `run-1db446f4c3d34eaf99ffc9255f13ea0f` 已回读 DAT、FRD 与日志摘要。证据见 `evidence/ce-v1-ab6vrrx7/step-report.json`、同目录的 `model-jobs` 与 `with-mesh.zip`、`evidence/front-hrhibslf/report.json`、`mesh/report-final.json`。该算例不能替代 A 件八孔验收。

## 离线验收包

`V1-Offline-Acceptance.zip` 面向 Windows x64 内部验收，129,918,247 字节，含 1,148 项清单文件、独立 CPython 3.12.16、CE 工作台及源码、V1 手册、原版 SolidCraft 0.64、许可、原生 CAD 样本、源端传递目录与两套工具。保留包内声明。没有随包提供 Gmsh 和 CalculiX。先从源端另取以下两个摘要。整包校验通过后在可写的本地目录解压，按根目录 `START.md` 操作。

| 源端文件 | SHA-256 |
| --- | --- |
| V1-Offline-Acceptance.zip | `410bdba3b72f4dc6ad166e699dabe0bdb8a62b5533f2d0903b1a628af290c0a3` |
| transfer/manifest.json | `58085df54c92f1d97655249797d92ae8917e940edd91c044e87260ada08aa1d6` |

源端保留 `device/local-hardware/transfer` 以及第三批 `evidence/ce-v1-c8mxl9gs/test-cad.zip`。目标机恢复到新工作区，仅将回执带回源机，并单独核对接收端记录的回执摘要。设备标识只保存每次随机加盐的分项摘要。即使两项都不同，仍需现场核对两台物理设备。

1. `V1-Offline-Acceptance/test-cad` 中的回执与浏览器记录证明新系统恢复了 56 个对象、34 条设计记录、11 条历史运行和 0 个待执行作业。SolidCraft 回读 6 mm 筋、16 项特征、两实体体积与原预览。接收端默认只读，未继承执行权限。
2. `V1-Offline-Acceptance/test-mesh` 使用本轮另行导出的网格工程，恢复 58 个对象。从界面重开带孔板与立方体，导出两份 STEP 与五份 INP，逐个摘要一致。该测试工程另存于开发机证据目录。
3. 以上均为同机不同目录。两次源端结果均为 `same_signal_unverified`，`physical_verified=false`。浏览器只允许回环请求，记录到 0 次外部 HTTP 请求和 0 次自动派发。没有物理断开主机网络。
4. `power/summary.json` 记录 28 项合成测试及随包解释器复测。写入、发布、登记、已提交四个停点中，前三个应恢复修订 1，最后一个应恢复修订 2。工具不控制电源或重启。即使系统启动事件、外部原件、见证记录和存储检查都符合，也只进入 `pending_independent_review`。

## 回归与复现

[浏览器测试](../tests/live/v1-suite.py)使用独立端口与工作区。产品构建通过 9 组联调，Playwright 通过 19 项。1440 × 900 下项目中心、VibeFlow、方案和分屏与原型截图一致。表格按现有阈值核对，变化不超过 40 像素，每通道差值不超过 2。新增 STEP 控件沿用原型组件和布局，使用实物截图及操作断言单独核对。见 `shots/step-import.png`、`step-quadratic.png`、`step-result.png`。

全量 pytest 在默认 Windows 长临时路径下通过 1301 项，跳过 9 项，见 `pytest.xml`。其中 2 项硬链接拒绝用例单独复测通过，7 项数值用例在固定参照环境随 51 项回归全部通过。44 个 Python 文件通过 Ruff 检查、格式核对和 mypy。三模块均追加长路径回归。

在 CE 仓库根目录运行。依赖、归档和实机环境按 [README](../README.md) 和[第三批](v1-batch3.md)配置。下例以已有测试原件和已核验的运行环境复现，输出使用新路径。

~~~powershell
$py = '.\.venv\Scripts\python.exe'
$root = (Resolve-Path '..\outputs\Vibe-Engineering-CE').Path
$base = Join-Path $root 'Personal-V1-B4'
$kit = (Resolve-Path '..\vibe-engineering-docs\docs\personal-v1').Path
$src = Join-Path $root 'Personal-V1-B3\evidence\ce-v1-c8mxl9gs\test-cad.zip'
$transfer = Join-Path $base 'device\local-hardware\transfer'
$env:VE_V1_DIST = Join-Path $base 'frontend\dist'
$env:VE_STEP_GMSH = (Resolve-Path '..\Vibe-CAE\build\gmsh-local').Path
$env:VE_V1_GMSH = $env:VE_STEP_GMSH
$env:VE_V1_CCX = (Resolve-Path '..\.local\CalculiX\2.24\ccx.exe').Path
$env:VE_DEVICE_CAD_ZIP = $src
$env:VE_DEVICE_MESH_ZIP = Join-Path $base 'evidence\ce-v1-ab6vrrx7\with-mesh.zip'
& $py -B -X utf8 -m pytest -q -rs tests/unit/test_step_mesh.py tests/unit/test_device_restore.py tests/unit/test_physical_power.py tests/unit/test_acceptance_kit.py
& $py -B -X utf8 tests/live/v1-suite.py v1-step

# 构建机另需 installer-cache 中锁定的原始 CPython 归档
$out = New-Item -ItemType Directory (Join-Path $base ([guid]::NewGuid().ToString('N')))
& $py -B -X utf8 scripts/build_acceptance_kit.py build --sample $src --web-dist $env:VE_V1_DIST --personal-kit $kit --bundle $transfer --output "$out\kit.zip"
$sha = (Get-FileHash "$out\kit.zip" -Algorithm SHA256).Hash.ToLowerInvariant()
& $py -B -X utf8 scripts/build_acceptance_kit.py check --archive "$out\kit.zip" --sha256 $sha --extract "$out\app" --smoke
& $py -B -X utf8 tests/live/v1-offline.py --kit "$out\app" --original $src --transfer $transfer --out "$out\cad"
& $py -B -X utf8 tests/live/v1-offline.py --kit "$out\app" --original $env:VE_DEVICE_MESH_ZIP --mesh --out "$out\mesh"
~~~
