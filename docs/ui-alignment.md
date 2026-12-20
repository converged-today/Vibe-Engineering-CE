# Flow 工作台与前端盖版本定位

设计依据为本机 `E:\VibeCAE\vibe-engineering-docs` 的《两阶段开发路线》§2、《工程空间与工作页》“在右侧 Agent 中延续同一次对话”、§3–4、§7–8、《产品需求文档》§3.2、§4–5、《MVP 开发计划》§3、§6.2 和《第一版开工终审》的工作页标签、版本与运行追溯要求。以同版 VibeWorks 交互原型和产品文档内嵌截图核对视觉。沿用当前产品名称，工程内容采用公开前端盖。

## 使用路径

1. 进入常驻的 **Flow**。左侧产品结构、关系图和层级表共用前端盖、主线 R04 与提案 R05。资料来自 `GET /api/modal-comparison`，按修订读取本次运行。数据缺失时显示未附，刷新图标只重读归档。此页没有装配采用、发布或采信操作。
2. 点左树对象定位，左树箭头只改变目录。点图中对象图标选中，箭头展开下级。可拖动空白、调整缩放和定位，切换表格或阅读时保留当前对象。双击修订可对比版本，双击安装模态可进对应运行。
3. 初始仅打开 Flow。用标签栏「＋」分别打开 **版本对比**、**安装模态 · R04**、**安装模态 · R05** 或两个修订的 **前端盖设计**。工程树在工具页收为图标栏，仍可展开。重复打开会聚焦原标签，关闭标签只收起对应视图。点 Flow 或返回按钮可回到出发视图，保留选择。
4. 首次打开时，宽度至少 1180 像素默认显示 Agent。拖动分隔线调整宽度，顶栏按钮或 `Ctrl+J` 可收起、重开。右栏跟随当前对象显示归档摘要和本机检索。未连接外部模型，无问答、写入或授权动作。
5. 左侧 **验证** 独立打开合成工作区，保留原采信、退回、重评和指定运行查证。只有进入该页才读取合成工程。实机回归记录不会进入这份需求判定。
6. 顶栏「项目中心」提供只读归档详情，能返回工程或进入合成验证。「产品文档」提供本地说明和可复制的 v2.7 文件路径。浏览器无需访问网络。

## 复跑

在 CE 根目录使用现有 Node.js、Playwright Chromium 和 CE Python 环境。生产构建使用独立目录。

```powershell
$out = Join-Path 'E:\VibeCAE\tmp\ce-r05\ui03' ('build-' + [guid]::NewGuid().ToString('N'))
npm --prefix frontend run build -- --outDir $out
$env:VE_CE_MODAL_ARCHIVE = 'E:\VibeCAE\outputs\Vibe-Engineering-CE\M0-20261219-Rztnykz9i-Rc5fj00ri'
npm --prefix frontend test -- --workers=1
```

自动化用例用独立临时工程和明确标注的合成响应检查导航。实机归档显示另行核对。回归仅模拟复核，未完成工程师签署或独立参照验收。关系图编辑、新建分析、草稿保存、评审合入和外部 Agent 不在本轮范围。

## 2026-12-19 本机联调

TypeScript 与 Vite 独立生产构建通过。设置双版本归档路径后，Playwright 全量 17 项通过，无跳过。其中四项由浏览器读取归档副本响应，另以临时 CE 服务核对真实接口。测试工程、构建和截图保存在 `E:\VibeCAE\tmp\ce-r05\ui03` 下，未更新 `frontend/dist` 或现有工作台服务。

生产构建和临时 CE API 挂载上述只读归档。R04 运行 `Rztnykz9i`，R05 运行 `Rc5fj00ri`。本轮浏览器检查未触发提交、签署、求解或采信。进入合成验证前，工程请求仅对 `/api/modal-comparison` 及其修订路径执行 GET。

| 操作 | 观察 |
| --- | --- |
| [首页](E:/VibeCAE/tmp/ce-r05/ui03/flow.png)与[层级表](E:/VibeCAE/tmp/ce-r05/ui03/flow-table.png) | 1440 × 880 下左树、画布、右栏分别对应同一对象。按[同版截图](E:/VibeCAE/tmp/ce-r05/visual-ref/doc-1-graph.png)核对顶栏和左右分栏。隐藏尚未实现的图编辑及助手写入。 |
| [项目中心](E:/VibeCAE/tmp/ce-r05/ui03/projects.png)与[工作页菜单](E:/VibeCAE/tmp/ce-r05/ui03/plus.png) | 工程与合成验证入口分开。初始只打开 Flow，按需开页。 |
| [R05 设计](E:/VibeCAE/tmp/ce-r05/ui03/cad05.png)、[R05 安装模态](E:/VibeCAE/tmp/ce-r05/ui03/r05.png)、[版本对比](E:/VibeCAE/tmp/ce-r05/ui03/comparison.png) | 在 R05 查看第四阶，转到 R04 第二阶和版本对比后，回到 R05 保留第四阶。从 R05 设计进入 CAE 复用同一标签，打开 CAD 回到 R05。两版设计、两版分析、对比和 Flow 共六个标签。 |
| [1280 × 720](E:/VibeCAE/tmp/ce-r05/ui03/flow-sm.png)与[390 × 844](E:/VibeCAE/tmp/ce-r05/ui03/phone.png) | 初次排版节点未被侧栏遮挡。窄窗口自动收栏，保留恢复入口，关系图改为纵向。使用 Chromium 调整视口，未测手机硬件。 |
