# Vibe Engineering CE

面向个人工程师的本地工程管理与 CAD / CAE 工作台，当前为 **V1 开发预览**。用项目组织系统，在 VibeFlow 里把零件、设计版本、仿真、需求和报告关联起来，追溯每次计算用的设计和条件。

[快速开始 · Windows 从安装到 Codex 支架复算](docs/quickstart.md) · [开发指南](docs/development.md) · [当前进度与原型核对](docs/progress.md) · [后续计划](docs/roadmap.md)

## 本地启动

准备 Python 3.12、uv、Node.js 24 或更高版本和 npm。在仓库根目录运行，macOS 与 Windows 使用相同命令。

```sh
uv sync --locked --no-dev
npm --prefix frontend ci
npm --prefix frontend run build
uv run --locked --no-dev vibe-ce-api --workspace ./workspace/preview
```

打开 [本机工作台](http://127.0.0.1:8765/)。首次启动进入发动机示例。浏览项目、建节点、切换方案无需安装 CAD、求解器或外部助手。

已安装 Xcode 命令行工具的 Mac 还可在前端构建后用下方命令启动菜单栏工作台。同一工作区选一个启动方式即可。

```sh
uv run --locked --no-dev python -I -B scripts/start_macos.py --workspace ./workspace/preview
```

关闭窗口会收起到菜单栏。要结束本机服务，请在菜单栏选择「退出」，先处理未保存的编辑和运行中的作业。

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
