# 快速开始 · 从空目录到第一次支架复算

以下以 **Windows x64、PowerShell 和源码仓库**为例。只想看工作台，完成第 1、2 步即可。要用 Codex 从零建模并实算，继续完成第 3–6 步。macOS 的基础启动见 [README](../README.md#本地启动)，下文的 Gmsh 和 CalculiX 校验针对 Windows 二进制文件。

| 目标 | 准备内容 | 成功标志 |
| --- | --- | --- |
| 浏览项目、创建系统、读写 PDF | Git、Node.js 24、uv 和 Python 3.12 | 能打开工作台，PyMuPDF 导入成功 |
| 原生 CAD、STEP 网格和静力分析 | 再加个人版离线包、Gmsh 和 CalculiX | 服务报告 `kit`、`mesh`、`mechanics-v3` 可用 |
| 用自然语言建立支架、修改筋宽 | 再加已登录的 Codex CLI 和项目插件 | 工程助手出现「核对尺寸并建模」 |

如果只需要基础工作台，且已安装 Python 3.12、uv 和 Node.js 24，可直接按 [README 的四条命令](../README.md#本地启动)启动。下文使用独立的工具目录，方便在新机上复现完整流程。

## 1. 安装基础环境

安装 [Git for Windows](https://git-scm.com/install/windows) 和 [Node.js](https://nodejs.org/en/download/) 的 Windows x64 版本，Node.js 选择 **24.x**，保留 npm。打开新的 PowerShell，进入一个可写的空目录。以下命令把源码、工具和工程数据分别放在并列的 `code`、`ve-tools`、`ve-data` 中。

```powershell
git --version
node --version
npm.cmd --version
curl.exe --version
git clone https://github.com/converged-today/Vibe-Engineering-CE.git code
Set-Location .\code
```

已有仓库可直接进入含 `pyproject.toml` 的目录。**后续所有 PowerShell 命令都从这里执行。** 在同一个窗口按顺序运行，某一步报错时先停下排查。克隆时若提示登录，请使用有仓库读取权限的 GitHub 账号。

为复用网格服务要求的版本，按 [uv 0.14.0 发布页](https://github.com/astral-sh/uv/releases/tag/0.14.0) 和 [CPython 3.12.10 NuGet 包](https://www.nuget.org/packages/python/3.12.10) 安装到本地目录。无需修改系统 Python 或激活虚拟环境。以下下载和解压步骤只做一次。

```powershell
$ErrorActionPreference = 'Stop'
$kit = Join-Path (Resolve-Path ..).Path 've-tools'
New-Item -ItemType Directory -Force -Path $kit | Out-Null

function Get-VeArchive([string]$Url, [string]$Name, [string]$Sha256) {
    $file = Join-Path $kit "$Name.zip"
    if (-not (Test-Path -LiteralPath $file)) {
        curl.exe -fL --retry 3 $Url -o $file
        if ($LASTEXITCODE -ne 0) { throw "下载失败，请检查 $file" }
    }
    if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $Sha256) {
        throw "文件摘要不符，请重新获取 $file"
    }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [IO.Compression.ZipFile]::ExtractToDirectory($file, (Join-Path $kit $Name))
}

Get-VeArchive 'https://github.com/astral-sh/uv/releases/download/0.14.0/uv-x86_64-pc-windows-msvc.zip' 'uv' '4599e5fcab7f4eb1c1524c2ead0a95f825971b5d32015cdc22477193b4b7e27f'
Get-VeArchive 'https://api.nuget.org/v3-flatcontainer/python/3.12.10/python.3.12.10.nupkg' 'python-nuget' '0eb85c2dfccccf1b17352de4c397f69194035b7d37149eacc16f1147d93de3b8'
```

若网络要求通过浏览器下载，可把上述原件分别保存为 `ve-tools\uv.zip` 和 `ve-tools\python-nuget.zip`，再运行对应的 `Get-VeArchive` 行。保留 NuGet 原件内容，只改文件名。该函数复用已下载的文件，校验摘要后解压。已解压成功的目录无需重复创建。

## 2. 构建并首次启动

```powershell
$kit = (Resolve-Path ..\ve-tools).Path
$uv = "$kit\uv\uv.exe"
$py = "$kit\python-nuget\tools\python.exe"
& $uv --version
& $py --version
& $uv sync --locked --no-dev --python $py
if ($LASTEXITCODE) { throw 'Python 依赖安装失败' }
.\.venv\Scripts\python.exe -I -c "import pymupdf, vibe_engineering; print('PyMuPDF', pymupdf.VersionBind)"
npm.cmd --prefix frontend ci
if ($LASTEXITCODE) { throw '前端依赖安装失败' }
npm.cmd --prefix frontend run build
if ($LASTEXITCODE) { throw '前端构建失败' }
.\.venv\Scripts\vibe-ce-api.exe --workspace ..\ve-data\workspace --agent-home ..\ve-data\agent --port 8765
```

看到 PyMuPDF 版本号及服务启动信息后，访问 [本机工作台](http://127.0.0.1:8765/)。首次进入会显示内置项目。PyMuPDF 已列入 [Python 依赖](../pyproject.toml)，无需另外安装。前端由此服务提供，无需单独启动 Vite。

1. 在「项目中心」新建项目，名称填“支架联调”，编号填 `CX-LAB`。
2. 在该项目下添加系统“四孔双筋安装支架”，编号填 `BRK-01`，点「创建并打开」。应看到空白 VibeFlow。
3. 等待界面显示已保存。继续配置时，在服务窗口按 `Ctrl+C` 停止服务，保留该窗口供后面的命令使用。再次指定同一工作区即可找回项目。

## 3. 接入 SolidCraft、Gmsh 和 CalculiX

**原生建模。** 登录 GitHub，打开 [个人版 V1 发布页](https://github.com/converged-today/vibe-engineering-docs/releases/tag/personal-v1)，从 Assets 下载 `Vibe-Engineering-Personal-V1.zip`。将原文件放入 `..\ve-tools\`。GitHub 自动生成的源码包缺少完整编辑器。若发布页返回 404，请确认文档仓库访问权限，也可使用已有的同摘要离线包。

**网格与求解。** 下面在独立环境安装 [Gmsh 4.15.2](https://pypi.org/project/gmsh/4.15.2/)，从 [CalculiX 发布站](https://www.dhondt.de/) 下载 Windows 包。服务只接受其中的 `ccx_i4_static.exe`，将它复制为 `ccx.exe`。保持 `python-nuget` 和 `gmsh` 相邻，移动工具目录后需要重建网格环境。

若已新开窗口，先重新定义第 1 步的 `Get-VeArchive` 函数。若只使用本地 STEP 与求解器，可跳过下面第一段 CAD 解压命令，启动时去掉 `--personal-kit $cad`。没有完整编辑器时，无法从 Codex 建立原生支架。

```powershell
$kit = (Resolve-Path ..\ve-tools).Path
$cadZip = "$kit\Vibe-Engineering-Personal-V1.zip"
if ((Get-FileHash -LiteralPath $cadZip -Algorithm SHA256).Hash -ne '2f6b5d0e6d7f47ff6486dd7e61c54279c6e4667708295ce097c9900d09356616') {
    throw '请核对 personal-v1 发布附件'
}
Add-Type -AssemblyName System.IO.Compression.FileSystem
[IO.Compression.ZipFile]::ExtractToDirectory($cadZip, "$kit\personal")
```

```powershell
$kit = (Resolve-Path ..\ve-tools).Path
& "$kit\uv\uv.exe" venv --python "$kit\python-nuget\tools\python.exe" "$kit\gmsh"
if ($LASTEXITCODE) { throw '创建网格环境失败' }
& "$kit\uv\uv.exe" pip install --python "$kit\gmsh\Scripts\python.exe" --link-mode copy gmsh==4.15.2
if ($LASTEXITCODE) { throw 'Gmsh 安装失败' }

Get-VeArchive 'https://www.dhondt.de/calculix_2.24_4win.zip' 'calculix' '8c22c627a2e134b988121a9028a4b0c20fa9aa834448c94040c5cefadee49905'
Copy-Item -LiteralPath "$kit\calculix\calculix_2.24_4win\ccx_i4_static.exe" -Destination "$kit\ccx.exe"
```

## 4. 配置 Codex CLI

只做手工建模或求解可跳到第 5 步。按 [Codex CLI 官方安装与登录指南](https://developers.openai.com/codex/cli/) 安装 Windows 独立版。本项目在 `codex-cli 0.179.0` 上联调过。先用当前 Windows 用户登录，确认在 PowerShell 能找到真正的 `codex.exe`。

```powershell
codex.exe --version
codex.exe login status
# 仅在尚未登录时执行下面两行
# codex.exe login
# codex.exe login status
```

服务启动时读取 `commands.json`。下面的命令会复制[插件清单](../examples/agent/codex/manifest.json)，把 [CLI 适配器](../scripts/codex_bracket.py) 和已登录的 Codex 主目录登记到工作区之外。文件里只写命令与路径，不要写入令牌或复制登录凭据。

```powershell
$agent = Join-Path (Resolve-Path ..).Path 've-data\agent'
$plugin = Join-Path $agent 'imports\codex'
New-Item -ItemType Directory -Force -Path $plugin | Out-Null
Copy-Item -LiteralPath .\examples\agent\codex\manifest.json -Destination $plugin
$cli = (Get-Command codex.exe -CommandType Application -ErrorAction Stop).Source
$cliHome = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $HOME '.codex' }
$config = Join-Path $agent 'commands.json'
$cmd = @(
    (Resolve-Path .\.venv\Scripts\python.exe).Path
    '-I', '-B', '-X', 'utf8'
    (Resolve-Path .\scripts\codex_bracket.py).Path
    $cli
    (Resolve-Path $cliHome).Path
)
$json = @{ 'ce.codex.bracket' = $cmd } | ConvertTo-Json -Depth 4
if (Test-Path -LiteralPath $config) {
    $json
    throw "已保留原配置。请将上面的插件项合并到 $config"
}
[IO.File]::WriteAllText($config, $json, [Text.UTF8Encoding]::new($false))
```

## 5. 启动完整工作台并检查连接

以后从仓库根目录运行这一段即可。保留同一个 `--workspace` 和 `--agent-home`，先停掉占用该工作区的旧服务。每次修改前端源码后重新运行 `npm.cmd --prefix frontend run build`。

```powershell
$kit = (Resolve-Path ..\ve-tools).Path
$cad = Join-Path $kit 'personal\Vibe-Engineering-开源个人版V1文档'
.\.venv\Scripts\vibe-ce-api.exe --port 8778 `
    --workspace ..\ve-data\workspace --agent-home ..\ve-data\agent `
    --personal-kit $cad --gmsh-env "$kit\gmsh" --ccx "$kit\ccx.exe"
```

打开 [完整工作台](http://127.0.0.1:8778/)。在另一个 PowerShell 窗口检查服务，配置齐全时四项都应显示 `True`。这里的 `assistant` 表示助手接口已开放，CLI 登录和项目连接还要在界面中测试。

```powershell
$features = (Invoke-RestMethod 'http://127.0.0.1:8778/api/personal/capabilities').features
'kit', 'mesh', 'mechanics-v3', 'assistant' | ForEach-Object {
    [pscustomobject]@{ Name = $_; Available = $features.$_.available }
}
```

若已完成第 4 步，打开 `CX-LAB` 下的 `BRK-01`，按以下步骤把 Codex 设为项目默认助手。

1. 在「插件 → 添加插件」选择「本地目录」，相对路径填 `codex`。点「检查清单」，核对只读咨询和联网权限后安装。已安装时可直接打开「Codex · 支架设计」。
2. 依次点「测试连接」「连接到项目」「设为默认」，按界面提示确认。点「打开 Agent」回到工作台，输入框上方应显示 **CLI · Codex · 支架设计**。
3. 刷新页面、新建会话或切换系统时，助手自动选中对应项目已连接且测试通过的默认 CLI。同项目的系统共享默认项。其他项目须分别连接并设为默认。

仅刷新浏览器无需重新测试。**重启后端服务**后若显示「CLI · 待测试」，进入「插件 → Codex · 支架设计 → 测试连接」。临时切换时，点击输入框上方的 CLI 按钮，可选择其他服务或「使用离线规则演示」。默认项不会自动发送问题或授予写入权限。

## 6. 用支架验证完整流程

在自建系统的工程助手中输入下面的测试要求。在发送前确认本次外发内容。适配器将本次问题交给 Codex，工作台在本地根据参数创建几何，保存设计和提交计算都需要单独确认。

> 建立四孔双筋安装支架。底板长 200、宽 120、厚 10 mm，四角通孔直径 12 mm，孔中心距相邻边 18 mm。顶面两条对称 X 向加强筋，长 150、宽 8、高 20 mm，中心距 50 mm。全部尺寸单位为 mm。

1. **建立 R01**　点「核对尺寸并建模 → 创建原生草稿」。确认 1 个闭合实体、7 个特征、体积约 283,476 mm³，保存设计并点「使用此 STEP」。
2. **划分网格**　选择标准四面体、二次 C3D10、手动尺寸，目标边长输入 **`0.012` m**，即 12 mm。生成网格后将零件「加入 Flow」，选择当前系统根节点。
3. **设置静力条件**　打开对应网格的「静力分析工作页」。试算取弹性模量 70,000 MPa、泊松比 0.33。固定四个孔的圆柱内壁。在同一个力载荷里选中两个筋顶面，填入 XYZ 分量 `0, 0, -1000` N，两个面合计 −1,000 N。
4. **核对和求解**　逐项检查材料、支承、受力面与合力，点「应用并保存 → 预检查」。核对冻结输入后再确认运行。从「本机作业」打开结果，查看位移和等效应力，导出计算报告，点「在 Flow 关联本次运行」。
5. **修改并复算**　再问“把两条筋的宽度从 8 mm 改为 10 mm，其余尺寸不变”。核对原值，带入试改值，试改并另存为 R02。重新划分网格并按实际几何核对选面，不沿用旧面号。要查看原生历史，点顶部「＋ → 打开本地 STEP → 打开原生模型」。

本机参考结果为 R01 最大位移约 0.00829 mm，R02 约 0.00754 mm，Z 向支反力均约 +1,000 N。这里只核对联调流程，未做网格收敛或强度验收。当前自然语言建模限四孔双直筋支架和两条筋同步改宽。详见[开发指南](development.md#工程助手与插件)。

## 7. 给自己的项目启用脚本复盘（RSI）

按第 5 步启动带 `--agent-home` 的本机服务。新建项目与系统，打开 Flow 右侧的「工程助手 → 脚本复盘」。内置演示不收集记录。复盘按工程、目录项目、系统分别保存，未接入模型时也能使用。

1. 展开「脚本目录与周期设置」，复制目录。将常用脚本放进该目录，后续在这里改版即可。也可以选择「导入脚本快照」一次性核对单个文件。快照通过本机服务提取摘要，不会跟踪原文件的后续修改。
2. 默认每 **5 条新记录或 7 天** 总结一次，先满足的条件生效。计时从第一条待总结记录开始。保存后、页面切回时及当前页面可见期间每分钟检查一次。关页期间到期的记录会在下次打开该系统时补查。可设 1–100 条、1–90 天，也可暂停自动总结并保留记录，随时点「立即总结」。
3. 查看本批要点、前后版本、需复核的脚本和来源。工作台已保存的 SolidCraft、Gmsh、CalculiX 记录只表示工程关联。Codex 支架咨询只登记调用状态与版本标识。需要读取真实文件时，按下文运行本机工具。
4. 选择「整理为工程记忆」，填写适用条件、依据、验证过的做法，确认后才启用。记忆沿用项目级存储，同项目的其他系统可按对象召回。也可以从报告或召回结果「带入提问草稿」，先编辑内容，发送前检查外发范围。复盘不会自动外发、修改脚本、提交作业或批准结论。

目录仅扫描本层最多 64 个脚本，单个不超过 512 KiB。Python 使用静态语法树识别部分工程调用，JS、MJS、PowerShell 记录版本与行数。脚本名称和来源相同、内容未变时去重。静态识别无法证明代码已执行。目录里的文件由你管理，复盘数据库只记录元数据和摘要，不保存脚本正文。请勿将敏感信息写入文件名。

### 把命令行检查归入当前系统

在「脚本目录与周期设置」点「复制 CLI 项目路径」，回到仓库根目录的 PowerShell。刚更新代码时先按前文重新同步 Python 环境、构建前端并重启服务。

```powershell
$project = Get-Clipboard -Raw
$env:PYTHONUTF8 = '1'
$tool = (Resolve-Path .\.venv\Scripts\vibe-tools.exe).Path
& $tool --project $project scan
& $tool --project $project inspect .\case.inp
& $tool --project $project inspect .\case.dat
& $tool --project $project inspect .\spec.pdf
& $tool --project $project review
& $tool --project $project export | Set-Content -Encoding UTF8 .\review.md
```

将示例文件名替换为自己的文件，按需选用命令。INP 仅盘点显式节点行和单元类型。DAT 支持单增量、各打印一组位移和节点力的 Abaqus 或 CalculiX 文本。PDF 通过 PyMuPDF 提取页数和字符数。ODB 需要本机 Abaqus 启动器，示例见[拉伸回归算例](../examples/rsi/README.md)。读取结果沿用原输入单位，必须核对模型、工况和输出集。

- `settings --batch 8 --days 14` 设定周期，追加 `--pause` 暂停自动总结。手动 `review` 不会生成空报告。
- `watch` 在终端保持打开时每分钟检查一次脚本目录与已有待总结记录，按 Ctrl+C 结束。它不读取工作台未保存的修改。结果文件需显式执行 `inspect`。
- `export --report 2` 导出指定编号。面板显示最近 30 份报告，每组最多显示最新 100 条来源，导出包含该报告的所有来源。
- 也可把 `--project` 指到独立的可写目录。该目录会包含 `scripts` 和 `reviews.sqlite3`。工作台的复盘库在本机助手目录下，不随工程 ZIP 迁移，迁移前按需另存 Markdown 和原脚本。

## 常见问题

| 现象 | 处理方法 |
| --- | --- |
| Node 版本偏低或 PowerShell 拦截 `npm.ps1` | 用 `Get-Command node.exe -All` 检查实际路径，重新打开终端，确认 Node 24 或更高，使用 `npm.cmd`。 |
| 找不到 `Get-VeArchive` 或下载摘要不符 | 新窗口需重新定义函数。检查网络和下载来源，重新获取失败的 ZIP，保留摘要校验。 |
| 服务提示缺少 personal-v1 | `$cad` 须指向同时包含 `SolidCraft\embed.js` 和 `02-开发文档.html` 的那层目录。 |
| Gmsh 或 CalculiX 校验失败 | 检查 uv 0.14.0、NuGet Python 3.12.10、Gmsh 4.15.2 的目录布局，以及 `ccx.exe` 是否来自 `ccx_i4_static.exe`。普通系统 Python 创建的网格环境可能无法通过校验。 |
| 工程助手只显示演示 | 先核对端口、项目及 `--agent-home`，再检查 `codex.exe login status`。修改 `commands.json` 后需重启服务。连接测试通过后，在对应项目设为默认。 |
| 端口占用或打开了其他工程 | 先核对启动窗口中的工作区和端口。需要时改用空闲端口，并同步修改浏览器和检查命令中的地址。 |
| 换机器后找不到结果 | Git 只保存源码和配置示例。用「本地存储 → 导出备份」保存工程 ZIP，另存原始求解输入输出。对话、实机作业和执行授权不会随工程 ZIP 迁移。 |
