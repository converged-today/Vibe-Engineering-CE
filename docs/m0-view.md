# M0 · R04、R05 六阶离线查看与单文件工作台回归

2026-12-19，Windows，本机 Node.js 24.15.0、Playwright 1.65.2、Chromium 159.0.8154.6。依据 `E:\VibeCAE\vibe-engineering-docs` 中《两阶段开发路线》§2、《MVP 开发计划》§3、§6.2、《第一版开工终审》§2–4 和《产品需求文档》§5。

**两版单独查看页与双版本工作台的断网查看均通过。** R04、R05 分别使用公开实机回归包的运行 `Rztnykz9i` 和 `Rc5fj00ri`。两次计算均由 pytest 夹具模拟复核，无工程师签署。本轮只读已有文件，未重新求解、签署、采信或发布。

## 复跑

在 CE 根目录使用已安装的 `frontend/node_modules` 和本机 Playwright Chromium。两个脚本都直接打开本地页面，无需服务。第二个参数指定临时父目录，每轮新建独立子目录，写入截图与 `report.json`。原包只读。

- [r04_view.mjs](../tests/live/r04_view.mjs) 沿用原文件名，支持两份登记过的回归包。第一个参数是含 `review/`、`modes.html` 的包目录，可用第三个参数明确指定预期修订。省略修订时读取结果记录，再按内置的两份摘要和运行号核对。无参数仍默认检查 R04。
- [workbench_offline.mjs](../tests/live/workbench_offline.mjs) 第一个参数直接指向导出的 HTML。只需这一个工程文件，脚本中预期频率来自本轮两份原始 DAT。测试不会读取旁边的运行包或访问本机服务器。更换测试运行后需先核实原始输出和复核摘要，再更新对应基准。

```powershell
$base = 'E:\VibeCAE\outputs\Vibe-Engineering-CE'
$out = 'E:\VibeCAE\tmp\ce-r05\view03'
$env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $env:LOCALAPPDATA 'ms-playwright'
node tests/live/r04_view.mjs "$base\M0-20261219-Rztnykz9i" "$out" R04
node tests/live/r04_view.mjs "$base\M0-20261219-Rc5fj00ri" "$out" R05
node tests/live/workbench_offline.mjs "$base\Workbench-R04-R05\Workbench.html" "$out"
```

## 双版本单文件

[正式工作台](E:/VibeCAE/outputs/Vibe-Engineering-CE/Workbench-R04-R05/Workbench.html) 本轮 SHA-256 为 `782bfa0faeb0951d4f7a77c2cffea293705240c5041af55906c754b29a703ff2`。浏览器使用离线上下文并禁用 Service Worker。打开至关闭仅观察到一次 GET，目标为该 HTML 的本地文件地址。没有外部请求、其他页面、WebSocket 或浏览器错误。查看前后文件摘要一致。[断网报告](E:/VibeCAE/tmp/ce-r05/view03/workbench-SyQW97/report.json)

- 初始只有 Flow，显示「离线快照 · 只读」。左侧导航、[工作页菜单](E:/VibeCAE/tmp/ce-r05/view03/workbench-SyQW97/menu.png)与项目中心没有合成验证入口。
- 分别打开 R04 和 R05 安装模态，逐阶核对六阶频率、运行号、覆盖节点和振型画布。打开运行证据核对复核包及 VTU 摘要。从 CAE 打开同修订的设计页，再进入 CAE，复用原标签和第四阶。
- 两版设计、两版分析、[版本对比](E:/VibeCAE/tmp/ce-r05/view03/workbench-SyQW97/comparison.png)和 Flow 共六个按需打开的标签。查看对比后，[R05 第四阶](E:/VibeCAE/tmp/ce-r05/view03/workbench-SyQW97/R05-mode4.png)仍为 16827.910 Hz。关闭该分析页后，[R04 第四阶](E:/VibeCAE/tmp/ce-r05/view03/workbench-SyQW97/R04-mode4.png)仍为 16889.870 Hz。

## 单独查看页的归属与数值

两个测试工程的任务号、票据号相同，分别为 `J20261219-001` 和 `Q000001-J20261219-001`。脚本按修订锁定运行号、复核摘要、原始 DAT 和 VTU 摘要，核对冻结输入、模拟复核身份、页面来源摘要和每阶显示。以下频率单位为 Hz，按各自 DAT 阶次列出。未作跨版振型配对。

| 修订与报告 | 节点 / 单元 | 一至六阶 |
| --- | --- | --- |
| [R04 · Rztnykz9i](E:/VibeCAE/tmp/ce-r05/view03/R04-j9gBPa/report.json) | 10,650 / 5,258 | 5778.733、10408.07、10409.34、16889.87、16892.49、19494.90 |
| [R05 · Rc5fj00ri](E:/VibeCAE/tmp/ce-r05/view03/R05-v7iGgu/report.json) | 10,647 / 5,264 | 5723.870、10373.79、10383.07、16827.91、16834.20、19483.16 |

R04 复核摘要为 `b62c51b08ceca5a8a807c636885c21bbf4ea96c78ee2635d51d0fb8a563fd05e`，R05 为 `a4192d47831ce52f4cc537c2518cf8d97ef0329f571c7c8976ecb39d89ac2f41`。指定 R04 却传入 R05 包会在启动浏览器前拒绝。在独立临时副本中让 R05 记录配上 R04 页面，运行号不匹配也被拒绝。[两项反例记录](E:/VibeCAE/tmp/ce-r05/view03/negative-AM5u2Q/rejection.txt)

R05 的 `modes.html` SHA-256 为 `f68f83953e311d3148773f17d8d83412100f75027e2a34dbc678687f15e44abb`。六阶画面均非空且各异，每阶显示覆盖 10,647 个节点，八孔支承共 1,408 个节点。[第四阶定位 H04](E:/VibeCAE/tmp/ce-r05/view03/R05-v7iGgu/mode4-h04.png) 对应 CAD 面 48、76 个单元侧、174 个节点。切换[俯视与单元边](E:/VibeCAE/tmp/ce-r05/view03/R05-v7iGgu/top-wire.png)后可恢复轴测，滚轮放大时非透明像素由 156,561 增至 197,572，反向恢复。390、360、[320 像素](E:/VibeCAE/tmp/ce-r05/view03/R05-v7iGgu/mobile-320.png)均无横向溢出。

## R04 首轮记录

[本次报告](E:/VibeCAE/tmp/m0next01/view03-rmN04B/report.json) 记录每阶的画布像素摘要。页面显示的复核包及 VTU 摘要与文件一致，原始 DAT 摘要与同次 `result.json` 一致。查看前后 `modes.html` 的 SHA-256 均为 `38d9952face00df1c9edb0525af33c65a74fe0bcee65504bd6ad9640122938fa`。

| 界面操作 | 本次观察 |
| --- | --- |
| 依次选 2、3、4、5、6、1 阶 | 六幅画面非空且像素摘要各异。按阶号对照 DAT 的 cycles/time 列，分别为一至六阶 5778.733、10408.07、10409.34、16889.87、16892.49、19494.90 Hz。第六阶显示 19,494.9 Hz，数值相同。每阶显示 10,650 个节点，与回读记录和网格总数一致。振幅标为归一化相对量，无量纲。 |
| [第四阶选 H04](E:/VibeCAE/tmp/m0next01/view03-rmN04B/mode4-h04.png) | 约束 8/8，支承节点共 1,408 个。H04 高亮，显示 CAD 面 48、76 个单元侧、174 个节点，含中间节点。 |
| [俯视并显示单元边](E:/VibeCAE/tmp/m0next01/view03-rmN04B/top-wire.png) | 切换俯视、开启单元边各有画面变化。关闭单元边、返回轴测分别恢复原画面。滚轮放大后非透明像素从 156,509 增至 197,550，反向滚轮恢复。 |
| [手机宽度](E:/VibeCAE/tmp/m0next01/view03-rmN04B/mobile-320.png) | 展开文件摘要，390、360、320 CSS 像素宽度均未出现横向溢出。检查使用桌面 Chromium 调整视口，未测手机硬件或触控。 |

页面无脚本错误，未发出额外资源请求。此项核验静态快照显示与交互。逐节点比对见[首轮实机记录](m0-native.md)。[后续两版验收](r05-validation.md)另行核对了 R05 实算、跨版振型配对与读回。人工签署和独立工程参照仍待完成。
