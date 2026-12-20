# M3 · 从公开 R04 改筋厚并回读草稿

本模块对应《两阶段开发路线》§2、《MVP 开发计划》§3、§4 M3–M5、§6.2、《产品需求文档》§2.2、§3.2、§5.1–5.2、§8 T07、《工程空间与工作页》的「在 CAD 里试改加强筋厚度」「从 CAD 提交到一项仿真的复算」及《第一版开工终审》§2 与工作页终审。

**边界**　仅处理公开单实体端盖，单位为 mm，材料为示例铝，驱动参数 `ribThickness` 从 4 mm 改到 5 mm。导出的 R05 是待发布草稿。此处不更新主线、提案或分析引用。设计发布、分析采用、预检、人工复核、提交各自独立。

## 离线复现

在 CE 根目录新开 PowerShell 会话。需已有本机 SolidCraft 离线包、前端 Playwright 与 Chromium、独立 Gmsh Python。以下命令新建一次性目录。每次重试均另选空位置，保留失败目录供排查。

```powershell
$base = 'E:\VibeCAE'
$editor = "$base\outputs\Vibe-Engineering-开源个人版V1文档\SolidCraft"
$source = "$base\outputs\Vibe-Engineering-CE\M0-20261219-Rztnykz9i\native\R04.native.json"
$gmsh = "$base\Vibe-CAE\build\gmsh-local\Scripts\python.exe"
$work = "$base\tmp\ce-m3\w01\$([guid]::NewGuid().ToString('N'))"
New-Item -ItemType Directory -Path $work | Out-Null
$env:TEMP = $env:TMP = $env:TMPDIR = $work
$out = "$work\native"
node scripts/m3_solidcraft.mjs --editor "$editor" --source "$source" --rib-mm 5 --out "$out"
if ($LASTEXITCODE -ne 0) { throw 'SolidCraft 改型失败' }
& $gmsh -B -X utf8 scripts/m3_native_check.py --native "$out" --out "$out\geometry.json"
if ($LASTEXITCODE -ne 0) { throw 'Gmsh 回读失败' }
.\.venv\Scripts\python.exe -B -X utf8 scripts/cad_mass.py inspect-m0 "$out\geometry.json"
```

当 Playwright 误指向沙箱的空缓存时，可在上述命令所在的 PowerShell 会话中运行 `$env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $env:LOCALAPPDATA 'ms-playwright'`，指向已有浏览器缓存目录。全程无需启动 HTTP 服务。

1. Node 只读取指定原生件，按字节核验公开 R04 摘要、编辑器构建号、`embed.js` 和本地模块。输出目录的父目录应已存在，输出目录须为新目录。
2. 在独立 Chromium 上下文导入并导出 R04，确认副本摘要与来源一致。重开该副本为 R05，执行一次 `parameters.change`。两版各自从磁盘重开，检查参数、13 个特征、单一闭合实体与体积，分别截取 PNG 并导出 STEP。使用编辑器页内卷取回 STEP 字节，校对内核与落盘摘要。
3. 成功后目录包含 `editor.html`、两组 `.native.json`、`.step`、`.png` 和最后写入的 `native.json`。报告保留 M0 的重开记录结构，`edit` 记录来源摘要和操作，`generator_sha256` 指向本次 M3 脚本。报告和截图用于核对本次操作。
4. 独立进程校验来源、改参记录、截图及两版原生件和 STEP 的固定摘要，复用 `m0_native_check.verify` 重新测量八条筋、八个孔壁、单位、体积和质量。仅在成功时新建 `geometry.json`。M0 默认仍核验原生成器，M3 显式指定同目录的 `m3_solidcraft.mjs`，不允许自定义路径或替换为旧生成器。

## 本机实测与联调

2026-12-19 在 `E:\VibeCAE\tmp\ce-m3\w01` 执行。Node 24.15.0、Chromium 159.0.8154.6、SolidCraft `0.64.0-4eaee762965508a4`、Python 3.12.10、Gmsh 4.15.2。首次启动遇到浏览器缓存路径问题，改用已有本机缓存后，编辑与导出用时 27.92 秒。

| 独立回读或预检 | R04 | R05 |
| --- | ---: | ---: |
| 筋厚 mm | 4 | 5 |
| 体积 mm³ | 66955.322106881 | 68011.322106881 |
| 示例铝质量 kg | 0.180779369689 | 0.183630569689 |
| STEP 字节 | 119204 | 117195 |
| 安装位置 | 8/8 | 8/8 |
| 节点 / C3D10 单元 | 10650 / 5258 | 10647 / 5264 |
| 支承角点 / 中间节点 | 396 / 1012 | 396 / 1012 |

R04 源与重开导出件逐字节相同。两版的原生件与 STEP 均符合固定公开摘要。示例铝密度 2700 kg/m³，本次增量 1056 mm³、2.8512 g。质量检查返回 `pending_publication`，尚未计入预算。

- [改参记录](E:/VibeCAE/tmp/ce-m3/w01/native/native.json) 和 [独立回读清单](E:/VibeCAE/tmp/ce-m3/w01/native/geometry.json) 来自同一次导出。清单 SHA-256 为 `742288604d472a4cbe284e33f934adf2c3ba6a1cf11fe257487af039cb989524`，每次导出的时间不同，清单摘要会变化。
- 另用 CE 后端 `Bridge.edit` 从指定 R04 开始独立改参，调用 `stage` 保存草稿并用 `read_draft` 重新读取。记录一致，状态为 `draft`，未生成发布目录。
- 用本次两个 STEP 各自运行 `m0_mesh.py --case nominal`，经 `m0_modal.py prepare` 和 `m0_audit.py` 核对。两版网格和有效 INP 摘要均与各自固定标准相符。详见 [R04 审计](E:/VibeCAE/tmp/ce-m3/w01/audit-R04.json) 和 [R05 审计](E:/VibeCAE/tmp/ce-m3/w01/audit-R05.json)。两个独立目录均停在 `pending_review`，没有签署、票据或求解结果。
- M0 原入口另行只读回验历史包，重建到临时目录的几何清单与历史清单 SHA-256 均为 `2db23effc919bd05a44ab0f9e4531572c5c8b68b645bbb86a9c816e656c0b49b`。后续若使用 `m0_reference_request.py`，应在新隔离环境用同一份 M3 清单分别准备两版输入，该脚本会核对两个来源的生成器。

### 第二轮只读验收 · P0001 的原生件、材料与运行归属

2026-12-19 核对 [P0001 状态第 10 版](E:/VibeCAE/tmp/ce-m3/live1/proposals/P0001/state.json)、[R05 发布记录](E:/VibeCAE/tmp/ce-m3/live1/proposals/P0001/cad/R05/record.json) 和 [新运行 R01w3zf7t](E:/VibeCAE/tmp/ce-m3/live1/proposals/P0001/jobs/d017c3e760cbc3ec/review/result.json)。基线取自 [R04 原运行 Rztnykz9i](E:/VibeCAE/outputs/Vibe-Engineering-CE/M0-20261219-Rztnykz9i/review/result.json)。本轮只读取既有产物，未启动编辑器、签署、提交或求解。

**同源性核对通过。** 提案事件依次记录草稿、发布、八孔采用、预检、模拟确认、提交和完成。编辑输出、草稿与发布目录中的六份 CAD 文件逐字节相同。R04 原生件和 STEP 与基线原包相同。R05 原生件仅改变标题和 `ribThickness` 表达式，13 个特征均启用，`Rib.width` 仍引用该参数，八筋阵列与 H01–H08 切孔保留。两版保存与重开记录一致。用 Gmsh 4.15.2 只读导入基线 STEP、发布目录两版 STEP 和新运行冻结 STEP，实测值与清单逐项相符，均为毫米制单实体、52 面。

| 核对项 | R04 · Rztnykz9i | R05 · R01w3zf7t |
| --- | ---: | ---: |
| CAD 设计质量 g | 180.779370 | 183.630570 |
| 网格体积按同密度折算质量 g | 181.039865 | 183.891065 |
| 网格相对 CAD 的偏差 | +0.144096% | +0.141858% |

R05 发布材料为示例铝 `sample-aluminum-v1`。两版执行文件均将 `EXAMPLE_AL` 唯一赋给整个 `COVER`，弹性模量 70000 MPa、泊松比 0.33、密度 2.70 × 10⁻⁹ t/mm³，与 2700 kg/m³ 一致。逐一比对 FRD 与 INP，R04 的 5258 个、R05 的 5264 个 C3D10 单元连接均相符，材料号全部指向 `EXAMPLE_AL`。

设计增重 2.8512 g。R05 网格比 CAD 多 0.260495 g，按实测网格体积可复算。设计预算取 CAD 质量，DAT 的有效模态质量仅用于模态分析。

两版均从各自冻结来源在内存重建 INP，逐一核对六份 INP 及各自结果清单的八个文件摘要。新运行的几何清单摘要为 `ce545b892eab2f1ae2ebf1b197726efe359526da115ef6e07cb26d397b998b72`，与发布记录、[冻结输入](E:/VibeCAE/tmp/ce-m3/live1/proposals/P0001/jobs/d017c3e760cbc3ec/review/review.json) 和实跑 INP 中的引用相符。该清单与上文 w01 预检件分别归档。

**仍有三处证据限制。**

1. 两个隔离包的作业号和票据号相同。新作业仍标为 `M0-public-fixture`，分支、分析项为空，运行包未直接记录提案号与发布 ID。跨包需同时核对提案、运行号和复核摘要。
2. 冻结来源保留 STEP、几何清单和原生件摘要，原生文件另存在 CAD 目录。材料版本号保存在 R05 发布记录中，冻结输入仅携带物性，R04 基线也未附材料版本号。物性一致可验，单独归档运行目录无法还原完整原生件和材料版本关系。
3. 两次确认均标为 `PYTEST-SIMULATION-ONLY`。尚无工程师签署、独立参照模型和预先约定的工程容差。本次结论限于文件、几何与物性一致性。

## 专项回归

沿用上方新建的 `$work`。单测覆盖非公开来源、错误或重复参数、拒绝覆盖、生成器混用、换件后重算摘要、截图错配和回读途中变化。实测单独启用，来源目录只放 R04 原件，中文及空格路径下改参、重开、重新划网并在内存核验两版模态输入。实测不启动求解器。

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -B -X utf8 -m pytest -q -p no:cacheprovider --basetemp "$work\unit" tests/unit/m3_native_test.py tests/unit/test_m0_native_check.py
$env:VE_CE_TEST_M3_NATIVE = '1'
& $py -B -X utf8 -m pytest -s -q -p no:cacheprovider --basetemp "$work\live" tests/live/m3_native.py
```

本机通过 22 项 M3 单测，连同原生件、几何、模态输入、审计、网格、设计摘要与 CAD 质量相关回归共 144 项。另有 1 项显式实测通过。Node 语法、Ruff 格式和静态检查、mypy 严格检查均通过。

本模块未验收界面操作、提案正式发布和 CAE 采用、人工签署、实际求解、频率和振型或独立工程参照。
