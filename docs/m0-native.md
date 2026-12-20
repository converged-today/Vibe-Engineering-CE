# M0 端盖实机联调与验收记录

本页保留首轮 R04 记录和当时的工时估算。后续已完成 R05 的实机回归、两版振型配对和工作台逐阶回读。详见 [R05 与两版联调](r05-validation.md)。

2026-12-19，Windows 11，本地工作区。开发依据为 `E:\VibeCAE\vibe-engineering-docs` 中《两阶段开发路线》§2、《MVP 开发计划》§3、§4、§6、《产品需求文档》§3.2、§5、§6.1 和《第一版开工终审》§2–4。参考代码固定到 Vibe-CAE `1ebfc9389911adbdcca30e4f5427ee58e4ec883c`。

**结论**　可以继续 M1/M2a 内部联调。已实测从原生件到六阶场的技术链。第 4 项的回归由 pytest 模拟确认操作，人工签署仍待完成。未取得独立工程师建立的参照、工程容差约定或正式发布结论。查看结果不会采信到 Flow。

- [打开本次六阶查看页](E:/VibeCAE/outputs/Vibe-Engineering-CE/M0-20261219-Rztnykz9i/modes.html) 可选阶次、核对支承、旋转和缩放。形变比例只用于显示。离线页保存导出时的数据，不会追踪目录变化。
- [本次实机结果与完整来源](E:/VibeCAE/outputs/Vibe-Engineering-CE/M0-20261219-Rztnykz9i/review/result.json) 和 [测试专用声明](E:/VibeCAE/outputs/Vibe-Engineering-CE/M0-20261219-Rztnykz9i/TEST-ONLY.txt) 一同保存。
- [另存的待签输入](E:/VibeCAE/tmp/m0next01/native-review/review.json) 与 [技术检查](E:/VibeCAE/tmp/m0next01/audit-r04.json) 对应摘要 `a191ee7adf7b…`。此包无确认、票据或运行。下列实算材料属于独立回归包，不能拿来填补待签包。

## 六项试验

| 顺序 | 结果 | 证据与限制 |
|---|---|---|
| 1 既有基线 | 通过 | [参考仓基准](m0-baseline.md) 112 项，含 CalculiX 2.24 薄板与 Gmsh 4.15.2 支架 |
| 2 改参、重开和交换 | 通过 | SolidCraft Web 0.64.0 两份原生文档，13 个有效特征，重开参数、闭合实体、体积与独立 STEP 回读一致 |
| 3 八孔固定区 | 通过 | 两版共 12 份实测，正常、同名、拆 H01 均 8/8。丢失左右方向信息时 2/8，六个待选。填平 H04 及拆面后漏选 H04 各 7/8，拒绝导出可供提交的网格 |
| 4 R04 实算 | 技术回归通过，人工环节待办 | 公开合成几何由测试重新生成。真实预检、任务队列、ccx、DAT/FRD、结果发布与回读。测试身份为 PYTEST-SIMULATION-ONLY，仅模拟复核交互，无人工签署 |
| 5 助手 | 查询、预览与取消通过 | [授权实测](m0-probe.md) 使用两条合成请求，取消前后 SQLite 和支承文件摘要不变。受控写入未开放 |
| 6 风险与工时 | 已记录 | 见下方剩余工作和收缩方案。仍限内部试用 |

## 公开样件与工具

文档没有给出完整制造图。以下尺寸由本轮为可重放性选定，不能外推到实际产品。圆盘外径 120、厚 6、中心孔径 24 mm，8 个直径 8 mm 的通孔均布在直径 100 mm 的分布圆上。H01 在 +Y，沿顺时针编号。八条径向加强筋从半径 18 到 40 mm，高 6 mm，位于相邻两孔之间。示例铝的弹性模量为 70,000 MPa，泊松比 0.33，密度 2,700 kg/m³。无外载，固定八孔整孔壁的三个平移自由度。

通过本机 SolidCraft 离线编辑器构建模板，保存 R04，将其重开为独立 R05 草稿，仅改 `ribThickness`。分别在全新浏览器上下文重新导入原生文档，核对参数与闭合体积。依照 [SolidCraft 浏览器接口](https://github.com/tangency-labs/solidcraft/blob/v0.64.0/docs/browser-api.md) 在编辑器内导出 STEP。导出文件保存在页内虚拟卷，通过临时副本非链接导入取回原文字节，核对内核返回的 SHA-256、字节数与落盘内容。随后运行独立 Gmsh Python 重新导入。只使用本地编辑器，不分发其二进制或字体。

| 项目 | R04 | R05 |
|---|---:|---:|
| 参数与实测筋宽 mm | 4 | 5 |
| STEP 实体数 | 1 | 1 |
| 体积 mm³ | 66,955.322107 | 68,011.322107 |
| 设计质量 g | 180.779370 | 183.630570 |
| 节点 / C3D10 单元 | 10,650 / 5,258 | 10,647 / 5,264 |
| 支承节点 / 其中二次中间节点 | 1,408 / 1,012 | 1,408 / 1,012 |
| 最小 SICN | 0.227679 | 0.176556 |
| 最小雅可比行列式 | 3.971252 | 3.812659 |

几何解析体积为 `19968π + 1056 × 筋宽` mm³。R04 的体网格为直边二次四面体，网格体积 67,051.801864 mm³，网格积分质量 181.039865 g，比 CAD 设计质量高 0.144096%。质量预算使用发布 CAD 与设计材料，本次两版未发布。网格质量仅用于核对求解输入。

对称歧义需人工确认 H02/H08、H03/H07、H04/H06 的方向配对。两个缺孔反例均定位 H04，中心在 (35.355, −35.355) mm。首批 Gmsh OCC 替代件的[几何](m0-geometry.md)和[网格](m0-mesh.md)记录单独保留，禁止跨来源混用。

## 本次实算

Python 3.12.10、Chromium 159.0.8154.6、SolidCraft `0.64.0-4eaee762965508a4`、Gmsh 4.15.2、CalculiX 2.24。作业 `J20261219-001`，票据 `Q000001-J20261219-001`，运行 `Rztnykz9i`，无求解器警告。作业号仅在该测试工作区内唯一。下表逐项对照同一次原始 DAT。FRD 位移先核对频率和节点号，再逐点比对 VTU 归一化向量。六阶的 1,408 个固定节点三向位移均为零。

| 阶 | 同次 DAT 与结果表 Hz | FRD 帧 Hz | VTU 有效节点 |
|---:|---:|---:|---:|
| 1 | 5778.733 | 5778.732833 | 10650 |
| 2 | 10408.07 | 10408.06574 | 10650 |
| 3 | 10409.34 | 10409.34083 | 10650 |
| 4 | 16889.87 | 16889.87465 | 10650 |
| 5 | 16892.49 | 16892.48512 | 10650 |
| 6 | 19494.90 | 19494.90133 | 10650 |

本次执行仅校核程序链和同次文件的一致性。二三阶、四五阶频率接近，正式参照应在计算前约定振型配对方法，包括近重根处理。不可按阶号直接配对或套用薄板的误差限。合成示例 512.4 Hz、534.4 Hz 继续用于产品逻辑测试。

| SHA-256 | 本次回归包 |
|---|---|
| R04 原生件 | `78c23af60eb371e5fedc1af54e87915d61d9b86b5f89644ee9d005d5017ef429` |
| R04 STEP | `fee62ccb2a84cd143eaf54515682b0da2bac02edb36b434b6445f312a194ebe9` |
| R04 网格 | `78ae717e581896f4614862a4b8dc3b2c823443db0b56ef34c85778dd22a69536` |
| 复核包 | `b62c51b08ceca5a8a807c636885c21bbf4ea96c78ee2635d51d0fb8a563fd05e` |
| 冻结 INP 和执行 model.inp | `09306cf0723c3ac92dbe1e964e2728e43e2d011131e60170d6a896185a30877f` |
| 六阶 VTU | `8d96207994a377d838fe377a3e3d75248f8ebd3c9e9f838830f17443269f8c40` |

首轮待签包和测试包 STEP、网格摘要相同。生成时间和原生标题保存在各自几何清单中，其摘要也进入 INP 注释。两包的 INP 原始摘要不同。技术检查另外比对剔除这行注释后的数据，无法由该比较转移签署或运行归属。待签首批原生件保留编辑器自动标题，后续生成器已固定 R04 和 R05 标题，并在回读时校验。

## 复验

在 CE 根目录的新 PowerShell 会话执行。固定源码由 [M0 基线复跑](m0-baseline.md) 中的 git archive 产生。固定副本缺失时按该页重建并改用对应路径。

```powershell
$base = 'E:\VibeCAE\tmp\m0next01'
$dir = 'E:\VibeCAE\outputs\Vibe-Engineering-CE\M0-20261219-Rztnykz9i'
$env:PYTHONPATH = "$base\ref\backend"
$env:PYTHONUTF8 = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$ref = 'E:\VibeCAE\Vibe-CAE\.venv\Scripts\python.exe'
$sha = 'b62c51b08ceca5a8a807c636885c21bbf4ea96c78ee2635d51d0fb8a563fd05e'
.\.venv\Scripts\python.exe -B scripts/m0_check_mesh.py --native "$dir\native" --mesh "$dir\mesh"
& $ref scripts/m0_audit.py --review "$dir\review" --sha256 $sha
& $ref scripts/m0_modal.py readback --review "$dir\review" --sha256 $sha --run-id Rztnykz9i
```

如需重新建模、重开、划网、验证反例与预检，使用下列命令。工具独占新目录，停止在待签状态。输出 `mesh.html` 与 `replay.json`。本机曾在含空格中文路径重放，未改写已有包。原生件与网格生成依赖本机已安装的独立环境及 Playwright Chromium。

```powershell
$new = Join-Path $base ('复跑 ' + [guid]::NewGuid().ToString('N').Substring(0,8))
.\.venv\Scripts\python.exe -B scripts/m0_replay.py --backend "$base\ref\backend" --out $new
```

实际人工复核、另行提交、重提取与只读回查操作见[模态入口](m0-modal.md)。开发测试可以显式运行 `tests/live/r04_benchmark.py`。测试内部从零建模，不接收任何外部工程或复核包，仅允许与已核验的 STEP、网格和有效求解内容摘要完全一致的合成件。按照参考薄板测试模拟操作角色，确认回执中的复核人固定为 `PYTEST-SIMULATION-ONLY (no engineer sign-off)`，不会替用户签署。默认 pytest 不启动实机计算。

```powershell
$env:VE_CE_TEST_BACKEND = "$base\ref\backend"
$env:VE_CE_TEST_R04 = '1'
.\.venv\Scripts\python.exe -B -m pytest -s -q tests/live/r04_benchmark.py
```

## 故障、移位与回归包

| 复验 | 结论 |
|---|---|
| [错运行号、缺第四阶、提交物变化](m0-negative.md) | 6 个反例分别被拒绝。含删帧、删数组、重新命名场文件、删索引，原包及 DAT 未改变 |
| [同次重新提取](m0-recovery.md) | 禁用启动子进程，恢复副本的发布文件逐字节一致。错误运行号、损坏原件和复用恢复目录均被拒绝 |
| [含空格及中文路径迁移](m0-relocation.md) | 网格、待发布质量、六阶和技术检查均通过。原目录 58 个文件及移位子集 53 个文件的摘要分别保持不变 |
| [离线浏览](m0-view.md) | 六个阶次、俯视与轴测、H04、单元边、缩放和手机宽度均通过。场图仅展示实际外表面节点 |

另把两个 STEP 分别复制为 `前端盖 R04.step` 和 `前端盖 R05.step`，在 `E:\VibeCAE\tmp\m0next01\中文 文件名与空格` 下从头调用独立 Gmsh 划网。两版均为 8/8，生成的两份 `mesh.json` 与归档内对应版本的 SHA-256 逐份一致。此项只验证本机的 STEP 文件名和路径兼容性。

[本地压缩包](E:/VibeCAE/outputs/Vibe-Engineering-CE/M0-20261219-Rztnykz9i.zip) 包含 53 份回归资料及 `manifest.json`。保留运行记录中的本机程序路径和操作系统用户名，仅用于本机复验。压缩包排除锁文件、编辑器宿主页和另行记录的 CLI、故障报告。解压后用浏览器打开 `modes.html`。本次解压到新目录后，重新核对同次六阶、独立几何回读和质量来源均通过。

只检查归档完整性时，在 CE 根目录用 Python 3.12 标准库执行下列命令。核对整包摘要、运行号、回归标记、逐文件摘要与结果清单，无需启动浏览器或安装 CAD/CAE。

```powershell
$zip = 'E:\VibeCAE\outputs\Vibe-Engineering-CE\M0-20261219-Rztnykz9i.zip'
$zipSha = '3b0be2cfab17da635cb4ec73b9c97ddbb32b83f25b07e7c479d778b4a5ab51a7'
.\.venv\Scripts\python.exe -B -S scripts/m0_verify_bundle.py $zip --sha256 $zipSha --run-id Rztnykz9i
```

在上文已设置固定参考环境后，用下列命令重新检查输入与结果并导出到新位置。每次压缩有独立文件时间，需单独记录整包摘要。

```powershell
$out = Join-Path $base ('evidence-' + [guid]::NewGuid().ToString('N') + '.zip')
& $ref scripts/m0_bundle.py --root $dir --run-id Rztnykz9i --sha256 $sha --out $out
```

## 工时与收缩范围

2026-12-19 08:54 的 CE 联调回归中，296 项常规 Python 测试与 10 项工作台 Playwright 测试通过。Ruff、mypy、TypeScript 与 Vite 生产构建通过。实机计算、恢复、移位和离线查看均为显式运行，单独留证，不计入这 296 项。当前合成预览使用 8768 端口和独立样本。

本轮 M0 集中开发与首轮实测从当地 08:14 左右到 08:41，约 27 分钟墙钟时间。故障、重提取、移位和打包复验持续至 08:52，约 11 分钟，与 M1/M2a 并行。独立回归从零建模至预检和网格页为 46.754 秒，包含一次真实计算的完整 pytest 为 60.15 秒。未取得各人实际人时，不能将并行墙钟时间抵扣原 48–64 人时预算。

- M0 还需约 2–4 人时复核冻结输入、人工签署、单次提交及逐阶复验，另预留 1–2 人时归档和交接。若需修改网格或材料，原签署不得沿用，另加约 4–8 人时。以上为本轮估算。
- 首轮对 §6.2 的估算为 12–24 人时，包含当时尚未执行的 R05。两版实机开发回归现已完成。独立工程师参照、工程容差与配对协议、人工签署和干净 Windows 安装仍待验收，未取得参照前不承诺发布日期。
- 编辑器不可用时只用已核验 STEP 继续网格联调。歧义或缺孔时只显示待选位置，恢复 8/8 后再生成新输入。未签署时只开放离线回归与历史查看。模型服务未授权时仅执行本地测试或显示待发送的样例。以上路径均不开放真实工程自动写入或发布。
