# 前端盖 R04 与 R05 实机回归和工作台验收

2026-12-19 · Windows 单机 · Vibe Engineering CE

[打开本机工作台](http://127.0.0.1:8769/)　[离线工作台](E:/VibeCAE/outputs/Vibe-Engineering-CE/Workbench-R04-R05/Workbench.html)　[原始对比表](E:/VibeCAE/outputs/Vibe-Engineering-CE/M0-20261219-Rztnykz9i-Rc5fj00ri-design/comparison.json)　[显示精度核对](E:/VibeCAE/outputs/Vibe-Engineering-CE/Workbench-R04-R05/roundtrip.json)　[采样复算](E:/VibeCAE/outputs/Vibe-Engineering-CE/Workbench-R04-R05/sampling.json)

依据本地 [开发路线](E:/VibeCAE/vibe-engineering-docs/docs/产品文档源文件/Vibe-Engineering-两阶段开发路线.md)、《MVP 开发计划》§3、§6.2、《产品需求文档》§3.2、§4、§5、《工程空间与工作页》及《第一版开工终审》§2–4。架构参考 Vibe-CAE `1ebfc9389911adbdcca30e4f5427ee58e4ec883c`。界面按 [v2.7 文档中的关系图](E:/VibeCAE/vibe-engineering-docs/docs/Vibe-Engineering-产品文档-v2.7.html#space-nodes) 和 CAD、CAE 工作页核对，数据采用本次公开单件。

## 结论与边界

公开端盖的筋宽从 4 mm 加至 5 mm。设计质量增加 **2.8512 g**，八孔固定工况下的一阶频率降低 **54.863 Hz**，约 **0.9494%**。仅适用于下述几何、示例材料、网格和工况。未设置产品门限，未判定设计优劣。不能由两次计算断言单一因素的因果效应。

- R04 使用 [原运行](E:/VibeCAE/outputs/Vibe-Engineering-CE/M0-20261219-Rztnykz9i/review/result.json)，R05 使用本轮从新建原生件开始的 [独立回归运行](E:/VibeCAE/outputs/Vibe-Engineering-CE/M0-20261219-Rc5fj00ri/review/result.json)。两次均使用本机 CalculiX 2.24，求解输入经过各自的技术检查。仅 pytest 扮演模拟复核角色，没有以用户或工程师身份签署。未更新工程预算、采信、正式发布或合入状态。
- 真实求解、软件显示精度、独立工程参照分别验收。前两项的技术回归已有证据，人工复核及独立工程参照仍待办。已在本机准备 [独立建模要求](E:/VibeCAE/outputs/Vibe-Engineering-CE/Independent-Reference-R04-R05/建模要求.md) 和 [计算前约定](E:/VibeCAE/outputs/Vibe-Engineering-CE/Independent-Reference-R04-R05/约定.json)。只提供两版 STEP、物理条件和空白约定，未发送给外部。质量和频率的工程容差、模态对应方法须在独立参照计算前约定，不能事后指定并追认本轮数据。
- 本轮 R05 重新建模至预检耗时 46.076 s，含一次求解、错误运行拒绝、回读和离线导出在内的专项回归为 59.63 s。这是自动化运行耗时。首次安装、人工评审和独立建模工时未实测。

## 两次运行

单实体公开模板的尺寸与限定见 [M0 记录](m0-native.md)。均为示例铝，弹性模量 70,000 MPa，泊松比 0.33，密度 2,700 kg/m³，采用 mm、N、MPa、t、s。无外载，固定 H01–H08 全孔壁的三向平移。原生件均使用 SolidCraft Web 0.64.0 重开，13 个特征、52 个几何面。两份冻结几何报告包含不同的采集时间，各自核对摘要，另检查两次引用的两版原生件和 STEP 均相同。

| 项目 | 主线 R04 | 提案 R05 |
|---|---:|---:|
| 运行号 | Rztnykz9i | Rc5fj00ri |
| 筋宽 mm | 4 | 5 |
| STEP 体积 mm³ | 66,955.3221 | 68,011.3221 |
| 设计质量 g，待发布 | 180.7794 | 183.6306 |
| 网格模型质量 g，仅核查 | 181.0399 | 183.8911 |
| 网格体积相对偏差 | +0.1441% | +0.1419% |
| 节点 / C3D10 单元 | 10,650 / 5,258 | 10,647 / 5,264 |
| 支承节点 / 其中二次中间节点 | 1,408 / 1,012 | 1,408 / 1,012 |
| 最小 SICN | 0.227679 | 0.176556 |
| 最小雅可比行列式 | 3.971252 | 3.812659 |
| 各阶位移覆盖 | 10,650 / 10,650 | 10,647 / 10,647 |

两次使用各自的隔离工作目录，任务编号和队列票据编号恰好重名。查证需绑定修订、运行号、复核摘要、提交文件和同次 DAT、FRD、VTU，不允许单凭任务编号或“最后一次”查结果。R05 实算包的 INP 摘要为 `98aa7ed59f2044779e77c6b114c277d2e88bd8d7ee2284877e13589ff6f6eaba`。窗口 01 早先用旧几何报告产生的待签包和此包分别保存。

## 六阶比较

| 原阶序 | R04 Hz | R05 Hz | 已配对的差值 Hz | 判读 |
|---|---:|---:|---:|---|
| 1 | 5,778.733 | 5,723.870 | −54.863 | MAC 0.999987 |
| 2、3 | 10,408.070 / 10,409.340 | 10,373.790 / 10,383.070 | — | 子空间 0.999973 |
| 4、5 | 16,889.870 / 16,892.490 | 16,827.910 / 16,834.200 | — | 子空间 0.999826 |
| 6 | 19,494.900 | 19,483.160 | −11.740 | MAC 0.944364 |

频差取 R05 减 R04，百分数以 R04 为分母。按 [求解前写下的联调规则](m0-compare.md)，在 z = 0 mm 底面插值到 2,264 个共同物理点。第 2–3 阶交叉 MAC 约为 0.44–0.56，第 4–5 阶约为 0.49–0.51，组内不能唯一对应。组内分别列各自频率，不给逐阶频差。第 6 阶在当前提取范围上界，仍无法排除更高阶关联。相关性为位移向量在共同位置的等权比较，不具有质量加权的全体积正交含义。

**交叉检查**　另用十节点四面体的三维形函数复算。先核对中间节点确为直边中点，通过包围盒找候选并反求重心坐标，由 VTK 计算十节点形函数。逐点重建目标坐标并验证单元交界位移连续。未用通用探针的近似定位替代目标位置。工作台的底面插值与该复算最大绝对差，R04 为 5.55 × 10⁻¹⁶，R05 为 4.44 × 10⁻¹⁶。z = 0、1、3、5、6 mm 的 2,264 个格点及偏移 (1, 1) mm 的 2,248 个底面点，共六种采样均保持上述配对。第 6 阶 MAC 范围为 0.943810–0.944492。此项为结果生成后的敏感性检查，使用原运行的同一对场。

## 工作台验收

| 入口 | 实际验证 |
|---|---|
| [Flow](E:/VibeCAE/outputs/Vibe-Engineering-CE/Workbench-R04-R05/Flow.png) | 常驻 Flow、工程树、关系图、表格、阅读、可收起的本地助手。标签按需打开，同版复用，返回保留位置。 |
| [CAD](E:/VibeCAE/outputs/Vibe-Engineering-CE/Workbench-R04-R05/Design.png) | 核对原生件参数、设计质量、孔位、修订与 STEP。视口为冻结网格的外表面，仅查阅。完整 SolidCraft 参数编辑仍需在外部工具进行。 |
| [R04](E:/VibeCAE/outputs/Vibe-Engineering-CE/Workbench-R04-R05/R04.png) 与 [R05](E:/VibeCAE/outputs/Vibe-Engineering-CE/Workbench-R04-R05/R05.png) | 系统树、设置、材料、边界、网格、六阶振型、变形显示、原运行证据。归一化位移与播放速度只用于观察形态。 |
| [试改支承](E:/VibeCAE/outputs/Vibe-Engineering-CE/Workbench-R04-R05/H04.png) | 在原输入旁开启本地草稿，移去 H04 后 7/8，定位缺孔，恢复并预检为 8/8。草稿不写回、不提交，关闭后丢弃。 |
| [对比](E:/VibeCAE/outputs/Vibe-Engineering-CE/Workbench-R04-R05/Comparison.png) 与 [双视口](E:/VibeCAE/outputs/Vibe-Engineering-CE/Workbench-R04-R05/Twin.png) | 可按组或 MAC 矩阵进入双视口，同步旋转、缩放并独立选阶。按版本查看实际输入摘要与六阶覆盖。 |
| 只读与隔离 | 8769 的 12 阶按钮、视口与对比表共 36 个值和同次 DAT 数值相同，最大误差 0 Hz。离线文件在 Chromium 仅请求 HTML 本身。合成「验证」仅在服务版出现。 |

[实机反例](m0-negative.md)覆盖缺场、错运行和两版文件混用。双向 24 项均被拒绝，两份原始复核目录摘要不变。详见 [回读与原始精度](m0-roundtrip.md)、[恢复](m0-recovery.md)、[移位](m0-relocation.md)、[独立查看](m0-view.md)、[预检](support-check.md) 与 [工作页](ui-alignment.md)。

R05 的恢复测试只在新副本中进行。两条恢复路径得到相同的结果摘要，没有再起求解进程。中文空格路径移位与 ZIP 解压后重新核对几何、设计质量、技术审计和六阶记录，两条路径一致。原始夹具、回归待签件与独立参照材料分开留存。

### 本轮开发回归

- CE 默认环境运行 422 项通过，另 3 项依赖 NumPy 的测试在该环境跳过。固定参考环境另跑配对、设计来源和三维插值共 20 项全部通过，包括这 3 项，两个数字有重叠。Ruff 检查、格式检查、mypy 和 TypeScript 构建通过。
- 设置 `VE_CE_MODAL_ARCHIVE` 为上述对比清单所在目录后运行 `npm --prefix frontend test -- --workers=1`，18 项通过。另用 `node --test frontend/tests/support-check.mjs` 检查本地支承草稿。服务端核查、8769 的 DAT 逐阶核对和断网快照单独验证，未计入 18 项。
- 离线版使用 `scripts/export_workbench.py` 绑定清单，内联样式、脚本、依赖许可及三份数据。查阅前校验数据摘要。需验证整个文件时请使用下表的外部 SHA-256。
- 交付目录另有 10 份佐证文件。使用 [只读核对脚本](../scripts/m0_verify_workbench.py) 对照清单、内嵌数据、原始读数、采样与恢复报告。独立的 10 项测试覆盖正常读取和隔离副本中修改运行号、频率、场摘要、近组归属、恢复与移位记录等错误。摘要用于核对内容一致性，并非签名。

## 受检文件和复现

[两版只读清单](E:/VibeCAE/outputs/Vibe-Engineering-CE/M0-20261219-Rztnykz9i-Rc5fj00ri-design/manifest.json) 绑定两个复核摘要与两个运行号。单版 ZIP 各有 53 个文件及清单，已分别通过带修订参数的校验。请使用下表的外部摘要对照文件。

| 文件 | SHA-256 |
|---|---|
| [R04 ZIP](E:/VibeCAE/outputs/Vibe-Engineering-CE/M0-20261219-Rztnykz9i.zip) | 3b0be2cfab17da635cb4ec73b9c97ddbb32b83f25b07e7c479d778b4a5ab51a7 |
| [R05 ZIP](E:/VibeCAE/outputs/Vibe-Engineering-CE/M0-20261219-Rc5fj00ri.zip) | e7ca984634cce2d3ce85f19bcef20b43a1dfc888459d144a87182ef9c592405b |
| 对比清单 | 016f27a9468bdb7d854686f3d0667c78e91c04c61ac55d9bc74048144ba0568b |
| 离线工作台 | 782bfa0faeb0951d4f7a77c2cffea293705240c5041af55906c754b29a703ff2 |
| [本机工作台与查证报告 ZIP](E:/VibeCAE/outputs/Vibe-Engineering-CE/Workbench-R04-R05.zip) | a7be273cc183b4e2afcbdf68e89f8816cafa8535e298c75f8b09042bac71c83f |
| [工作台交付清单](E:/VibeCAE/outputs/Vibe-Engineering-CE/Workbench-R04-R05/manifest.json) | a6af9b55926b738f421b52126977c86977d106fada9499f50a0fab54995ed4e7 |

工作台 ZIP 包含离线 HTML、七张截图、两份专项报告、十份交叉核对材料和清单，已解压读取并逐文件校验。报告中保留本机路径，仅供本机复验。单独查看只需打开 HTML。两版单独的原生件和求解原始文件分别保存在上表前两个 ZIP 中。

### 查阅和重新导出

从 CE 根目录运行。安装、构建与另启预览见 [README](../README.md)。旧的 8768 单项验证页仍可通过原地址访问。本次 8769 使用独立的 `E:\VibeCAE\tmp\ce-r05\next` 构建与合成工作区，保留其他服务的文件。下面只查验本机资料，不启动 ccx 或模型服务。

```powershell
$packs = 'E:\VibeCAE\outputs\Vibe-Engineering-CE'
$a = "$packs\M0-20261219-Rztnykz9i"
$b = "$packs\M0-20261219-Rc5fj00ri"
$archive = "$packs\M0-20261219-Rztnykz9i-Rc5fj00ri-design"
$stamp = '016f27a9468bdb7d854686f3d0667c78e91c04c61ac55d9bc74048144ba0568b'
$out = Join-Path 'E:\VibeCAE\tmp' ([guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $out | Out-Null
$ce = '.\.venv\Scripts\python.exe'
$env:VE_CE_WORKBENCH = "$packs\Workbench-R04-R05"
& $ce -B scripts/m0_verify_workbench.py --root $env:VE_CE_WORKBENCH --html-sha256 782bfa0faeb0951d4f7a77c2cffea293705240c5041af55906c754b29a703ff2 --manifest-sha256 $stamp
& $ce -B -m pytest -q tests/live/workbench_evidence.py
& $ce -B scripts/m0_verify_bundle.py "$a.zip" --revision R04 --run-id Rztnykz9i --sha256 3b0be2cfab17da635cb4ec73b9c97ddbb32b83f25b07e7c479d778b4a5ab51a7
& $ce -B scripts/m0_verify_bundle.py "$b.zip" --revision R05 --run-id Rc5fj00ri --sha256 e7ca984634cce2d3ce85f19bcef20b43a1dfc888459d144a87182ef9c592405b
& $ce -B scripts/export_workbench.py --dist 'E:\VibeCAE\tmp\ce-r05\next\frontend\dist' --modal-archive $archive --manifest-sha256 $stamp --out "$out\Workbench.html"
node tests/live/modal_roundtrip.mjs --url http://127.0.0.1:8769/ --r04 "$a\review" --run04 Rztnykz9i --r05 "$b\review" --run05 Rc5fj00ri --out "$out\roundtrip.json"
```

重算对比表和核对切片仍使用旧运行。以下命令沿用上节的变量，在已经固定的参考环境中执行。

```powershell
$ref = 'E:\VibeCAE\Vibe-CAE\.venv\Scripts\python.exe'
$env:PYTHONPATH = 'E:\VibeCAE\tmp\m0next01\ref\backend'
$env:CCX_EXECUTABLE = 'E:\VibeCAE\.local\CalculiX\2.24\ccx.exe'
$sha04 = 'b62c51b08ceca5a8a807c636885c21bbf4ea96c78ee2635d51d0fb8a563fd05e'
$sha05 = 'a4192d47831ce52f4cc537c2518cf8d97ef0329f571c7c8976ecb39d89ac2f41'
$pair = @('--r04',"$a\review",'--sha04',$sha04,'--run04','Rztnykz9i','--r05',"$b\review",'--sha05',$sha05,'--run05','Rc5fj00ri')
& $ref -B scripts/m0_comparison_archive.py @pair --out "$out\comparison"
& $ref -B scripts/m0_sampling_check.py @pair --out "$out\sampling.json"
& $ref -B -m pytest -q tests/unit/test_m0_compare.py tests/unit/test_m0_design_summary.py tests/live/sampling_check.py
```

### 重新生成公开回归样件

`scripts/m0_replay.py --revision R05` 的一般入口停在待复核状态，默认修订仍为 R04。下述单独的测试命令会新建公开原生件、核对网格和约束、检查未签署拒绝、在隔离目录模拟复核、实际执行一次 CalculiX 并回读。测试只接受新建样件，不接受既有工程输入。**只查已有结果时无需执行。** 从新的 PowerShell 会话启动，避免继承其他工程的环境变量。

```powershell
$env:VE_CE_TEST_BACKEND = 'E:\VibeCAE\tmp\m0next01\ref\backend'
$env:CCX_EXECUTABLE = 'E:\VibeCAE\.local\CalculiX\2.24\ccx.exe'
$env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $env:USERPROFILE 'AppData\Local\ms-playwright'
$env:VE_CE_TEST_R05 = '1'
$scratch = Join-Path 'E:\VibeCAE\tmp' ([guid]::NewGuid().ToString('N').Substring(0,12))
if (Test-Path $scratch) { throw '需要新的临时目录' }
.\.venv\Scripts\python.exe -B -m pytest -q -s --basetemp $scratch tests/live/r04_benchmark.py::test_new_public_r05_only
```

独立参照另见 [参照材料生成说明](m0-reference.md)。独立建模、审签、工程容差验收、干净 Windows 安装及正式发布均未在本轮完成。若几何、材料、约束、网格或提取设置改变，应绑定新输入重新复核和提交。
