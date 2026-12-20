# M0 工作台频率回读与原始 DAT 核对

依据 `E:\VibeCAE\vibe-engineering-docs` 中《MVP 开发计划》§6.2 第 1–2 项、《产品需求文档》§3.2、§5 及《第一版开工终审》§2–3。这里只核对工作台能否准确显示指定运行的原始频率。[两版振型对比](m0-compare.md)另行记录。两个公开样件采用测试夹具模拟复核，无工程师签署，尚未完成独立工程参照及正式发布验收。

## 2026-12-19 实测

最终交付的 [8769 工作台](http://127.0.0.1:8769/) 已于服务启动后重新通过同一脚本核验。[最终报告](E:/VibeCAE/outputs/Vibe-Engineering-CE/Workbench-R04-R05/roundtrip.json) 的 SHA-256 为 `ed9ae45dbf373a204b97edf99187ad459c191ba5c4e1a48a0aa3ba3d7a042a68`。以下 18771 端口记录为临时预览复验。

使用中控隔离预览副本、Node.js 24.15.0、Playwright 1.65.2 和 Chromium 159.0.8154.6。从首页点击「版本对比」，先打开「查看 R04」，返回对比后再打开「查看 R05」。逐阶点击结果按钮，读取可见的阶号、频率、视口运行号和 Hz 单位，另读版本对比表的运行号、冻结输入完整摘要与分组频率。12 个阶次共核对 36 处显示，均与各自的 DAT 在数值上完全一致。

| 阶次 | R04 原文 | R04 显示 Hz | R05 原文 | R05 显示 Hz | 原始末位 Hz | 两版最大绝对误差 Hz |
| --- | --- | ---: | --- | ---: | ---: | ---: |
| 1 | 0.5778733E+04 | 5778.733 | 0.5723870E+04 | 5723.870 | 0.001 | 0 |
| 2 | 0.1040807E+05 | 10408.070 | 0.1037379E+05 | 10373.790 | 0.01 | 0 |
| 3 | 0.1040934E+05 | 10409.340 | 0.1038307E+05 | 10383.070 | 0.01 | 0 |
| 4 | 0.1688987E+05 | 16889.870 | 0.1682791E+05 | 16827.910 | 0.01 | 0 |
| 5 | 0.1689249E+05 | 16892.490 | 0.1683420E+05 | 16834.200 | 0.01 | 0 |
| 6 | 0.1949490E+05 | 19494.900 | 0.1948316E+05 | 19483.160 | 0.01 | 0 |

脚本独立读取 `jobs/<job_id>/run/<run_id>/ccx/model.dat` 的唯一特征值表第四列 `CYCLES/TIME`。取 10 的「指数减尾数小数位数」次方为末位步长，保留尾零。将原文和页面值换算为相同十进制位数的整数再比较，绝对误差不得超过一个原始末位步长。原始值不从 API、提取结果或对比报告取数。表中按各自原始阶次列出，未据此判断跨版振型对应。

| 版本及运行 | 文件 | SHA-256 |
| --- | --- | --- |
| R04 `Rztnykz9i` | model.inp | `09306cf0723c3ac92dbe1e964e2728e43e2d011131e60170d6a896185a30877f` |
| R04 `Rztnykz9i` | model.dat | `96899bb4e63c33a7ca6a12d107936153f8f2f90f946458c5e0e678d7a3a50af6` |
| R05 `Rc5fj00ri` | model.inp | `98aa7ed59f2044779e77c6b114c277d2e88bd8d7ee2284877e13589ff6f6eaba` |
| R05 `Rc5fj00ri` | model.dat | `08a53eaea67f6ab34c6c23f21040638f95faff67c507252ee82d4e9e86462fbd` |

[逐阶 JSON](E:/VibeCAE/tmp/ce-r05/rt/roundtrip-02.json) 的 SHA-256 为 `0b76af25c2d30e10d540d6cb567480fb9f8a6048823405de6a48b30db1a8a7b4`。两次通过。分别将 [R04](E:/VibeCAE/tmp/ce-r05/rt/wrong-run-01.json) 和 [R05](E:/VibeCAE/tmp/ce-r05/rt/wrong-run-02.json) 的运行号换成另一版后，均在浏览器启动前拒绝，退出码 1。最终复测前后两个原包及只读归档共 119 个文件摘要未变，临时服务已退出，18771 无监听。

## 本机复现

使用现有 `preview` 副本、只读归档和空闲的 18771 端口。第一窗口只启动临时服务，若端口已占用则停止此次复测，保留既有进程。

```powershell
$base = 'E:\VibeCAE\tmp\ce-r05'
$py = 'E:\VibeCAE\Vibe-Engineering-CE\.venv\Scripts\python.exe'
$archive = 'E:\VibeCAE\outputs\Vibe-Engineering-CE\M0-20261219-Rztnykz9i-Rc5fj00ri'
Set-Location "$base\preview"
$env:PYTHONPATH = "$base\preview\backend"
$ws = Join-Path "$base\rt" ([guid]::NewGuid().ToString('N'))
& $py -B -X utf8 -m vibe_engineering.api.server --workspace $ws --modal-archive $archive --port 18771
```

第二窗口从 CE 根目录执行 [modal_roundtrip.mjs](../tests/live/modal_roundtrip.mjs)。仅允许该本机地址的 GET 请求，使用已安装的浏览器和 `frontend/node_modules/playwright`。输出只允许新文件。

```powershell
Set-Location 'E:\VibeCAE\Vibe-Engineering-CE'
$env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $env:LOCALAPPDATA 'ms-playwright'
$packs = 'E:\VibeCAE\outputs\Vibe-Engineering-CE'
$r04 = "$packs\M0-20261219-Rztnykz9i\review"
$r05 = "$packs\M0-20261219-Rc5fj00ri\review"
$out = 'E:\VibeCAE\tmp\ce-r05\rt\' + [guid]::NewGuid().ToString('N') + '.json'
node --check tests/live/modal_roundtrip.mjs
node tests/live/modal_roundtrip.mjs --url http://127.0.0.1:18771 --r04 $r04 --run04 Rztnykz9i --r05 $r05 --run05 Rc5fj00ri --out $out
```

测试结束后仅在第一窗口按 Ctrl+C 关闭本次预览。若运行号、输入摘要、频率或阶次不符，保留失败报告，回查同次原始材料及预览归档。重复检查应指定新报告文件，无需重算、签署、修改 Flow 或回写任一包。
