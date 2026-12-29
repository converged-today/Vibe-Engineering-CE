# Vibe Engineering CE

面向个人工程师的本地工程管理与 CAD / CAE 工作台，当前为 **V1 开发预览**。用项目组织系统，在 VibeFlow 里把零件、设计版本、仿真、需求和报告关联起来，追溯每次计算用的设计和条件。

[快速开始 · 桌面工作台与 Codex 支架建模](docs/quickstart.md) · [开发指南](docs/development.md) · [当前进度与原型核对](docs/progress.md) · [后续计划](docs/roadmap.md)

## Windows x64 离线下载

**[下载客户版 windows-x64.zip（699.2 MiB）](https://github.com/converged-today/Vibe-Engineering-CE/releases/download/v0.1.0-preview.1/windows-x64.zip)** · [SHA-256 校验文件](https://github.com/converged-today/Vibe-Engineering-CE/releases/download/v0.1.0-preview.1/windows-x64.zip.sha256) · [发布说明 v0.1.0-preview.1](https://github.com/converged-today/Vibe-Engineering-CE/releases/tag/v0.1.0-preview.1)

完整解压到本地目录，双击 **一键启动.cmd**。启动器先检查本机已有环境，缺少的组件从包内补齐。离线包已包含建模、网格和 CalculiX 求解工具，无需下载源码或另取 CAD 附件。首次使用在线助手时，联网双击 **登录 Codex.cmd**。Abaqus 需另行安装并授权。

这是未做发行签名的预览版，请先按[快速开始](docs/quickstart.md#windows-离线整包一键启动)核对下载文件。应用自带客户使用说明。

## 本地启动

**桌面安装版** 使用 Tauri 2，内含前端、Python 和本机服务。日常打开应用即可，无需启动终端。安装包可按[桌面构建](docs/development.md#tauri-2-桌面构建)生成，目前用于本地验证。

| 系统 | 首次安装 | 重新打开 |
| --- | --- | --- |
| macOS 13+ | 从与芯片匹配的 DMG 把应用拖到「应用程序」 | 打开 Vibe Engineering CE |
| Windows x64 | 运行 `x64-setup.exe` 结尾的安装包，缺少 WebView2 时需联网 | 从开始菜单打开 Vibe Engineering CE |

**Mac 也可以从项目目录启动**　首次双击 [VibeEngineering-Tauri.command](VibeEngineering-Tauri.command)，以后双击同目录的 `Vibe Engineering Tauri.app` 快捷方式即可打开独立窗口。已有安装版时无需构建。未安装时会查找本仓构建，缺少应用时按[桌面构建](docs/development.md#tauri-2-桌面构建)准备环境后可从源码启动。

关窗会收起到 Mac 菜单栏或 Windows 托盘。可查看作业、暂停派发或选「保存并退出」。默认数据保存在当前用户目录内，托盘可直接打开工程、工具和助手目录。旧源码工作区不会自动搬迁。

首次点 **新建项目**，填写项目和系统名称，编号自动生成。保存后可直接工作，或在 **本机配置** 连接已登录的 Codex。缺少工具时，点「如何配置」查看步骤。以后可从底栏帮助重开配置。内置示例由你选择查看。

以下两项供未使用离线整包的用户配置工具。

- **原生建模**　有文档仓库访问权限时，将 [personal-v1 发布附件](https://github.com/converged-today/vibe-engineering-docs/releases/tag/personal-v1) `Vibe-Engineering-Personal-V1.zip` 放入托盘「打开工具目录」所示的目录，退出工作台后重开。启动器校验后提取 SolidCraft 和手册。
- **网格与求解**　当前的 Gmsh 和 CalculiX 适配器需要 Windows。按[快速开始第 3 步](docs/quickstart.md#3-接入-solidcraftgmsh-和-calculix)准备工具，预检查、冻结输入和确认计算分开进行。

**源码兼容入口** 仍保留。准备 [uv](https://docs.astral.sh/uv/)、[Node.js 24+](https://nodejs.org/) 和 npm。Mac 另需 Xcode 命令行工具，双击 `Vibe Engineering.command` 生成依赖源码的 Swift 应用。Windows 双击 `VibeEngineering.cmd` 启动 Edge 应用窗口，保留服务窗口。源码版使用 `kit/` 和 `workspace/preview`。已有工程按[工作区说明](docs/quickstart.md#直接打开工作台)打开。

<details>
<summary>按需使用浏览器</summary>

在仓库根目录执行以下命令。

```sh
uv sync --locked --no-dev
npm --prefix frontend ci
npm --prefix frontend run build
uv run --locked --no-dev vibe-ce-api --workspace ./workspace/preview
```

打开[本机工作台](http://127.0.0.1:8765/)，网页首次进入内置示例。可从底栏「帮助 → 本机配置」新建项目。

</details>

## 从自己的项目开始

1. 点左上角「项目中心 → 新建项目」，填写名称和编号，例如“工装设计”和 `FIXTURE`。
2. 在该项目下「添加系统」，填写“夹紧机构”和 `CLAMP-01`，点「创建并打开」。一个项目可有多个系统。
3. 在 VibeFlow 点「新建节点」，添加零件“顶板”。为顶板新建静力分析，再添加工程需求，设置最大应力上限 150 MPa，绑定该分析。
4. 为顶板添加工程资料，引用分析结果。没有已采信读数时，需求保持待验证。回到项目中心可以按编号搜索、收藏和切换。

新系统从空白装配开始。没有映射几何时可先编辑分析设置，结果留空。「重置演示」只复位已识别的内置系统，自建系统和恢复副本保留。旧工作区已有内容沿用原值。**升级前请备份整个工作区**，首次增量保存会更新保存点索引。

要用小模型核对求解器，可在自建系统的分析页打开「算例实算」。七类力学与热学算例需配置 CalculiX 2.24，内置单轴疲劳计算支持导入 CSV。预检、冻结并确认后，可按运行号回读、对比和导出。独立算例不参与工程采信。详见[配置与复验](docs/development.md#工况与验证算例--第-04061012-章)。

内置的 4 个项目、5 个系统供演练。示例读数、队列和助手回复不能用于工程判断。真实计算需要另行配置本机服务、检查输入并确认运行。[开发指南](docs/development.md)列出原生改型、STEP 直接编辑和外部网格手动绑定的示例。

如需接入本机 CLI、Skill 或 MCP，见[工程助手与插件](docs/development.md#工程助手与插件)。

## 许可与来源

CE 使用 [AGPL-3.0-only](LICENSE)。V1 界面、示例和样式源自个人版原型，CE 接入了本机会话、工程备份和作业服务。保留 [Lucide 许可](frontend/public/Lucide-LICENSE.txt)。SolidCraft 由用户另行提供，保留原包许可和声明。PDF 取文与导出使用 PyMuPDF。

精简源码包保留示例工程、自建入口及插件演练，移除了待核权的样件、预览图、手册正文和站点图标。缺少样件的功能可使用自己的受支持文件。来源和用途见[样件登记](scripts/release-samples.json)，构建与校验见[发布前检查](docs/development.md#迁移与开源检查)。完整仓样件再分发授权仍待核对。
