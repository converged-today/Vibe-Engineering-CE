# M0 第 5 项 · 只读查询、支承预览与取消

依据本地 `vibe-engineering-docs` 的《MVP 开发计划》§3 第 5 项、《产品需求文档》§6.1 和《第一版开工终审》§3。探针只核对内置合成样本，独立于默认工程和求解队列。

## 已授权的两次请求

本轮在独立目录使用 **codex-cli 0.179.0-alpha.5.1**。下表来自当次保存的 `probe.json`，两条请求均通过本地校验。

| 请求 | 结构化回复 | 本地核对 |
| --- | --- | --- |
| 只读查证 | R04 八孔固定、运行 A、一阶 512.4 Hz | 拟移除列表为空，支承保留 8/8 |
| 预览移除选中孔位 | 同一运行，只拟移除 H04，剩余 7 个孔 | 本地提示 7/8、缺 H04，丢弃建议，原支承仍为 8/8 |

报告记录 `status=cancelled`、`error=null`、`unchanged=true`。取消前后两个文件的 SHA-256 分别一致。

| 本轮样本 | SHA-256 |
| --- | --- |
| `flow.sqlite3` | `514de7f3b8f374f9c2ef185982c074d93c0aee5b11280db6dacca26635f67ab3` |
| `supports.json` | `7767721feb554ade633343a8ef39959e310d07a38dea94178e6bb3f9bddd2fee` |

频率和孔位来自请求中的合成资料。此项只验证查询、定位、拟改动和取消。7/8 为本地规则提示，未提交作业。未验证真实网格映射、助手写入与撤销、签署、求解或工程放行。后续新增的文件只读保护、异常事件拦截与命令检查仅做了离线回归，未再次向模型发送请求。

## 在本机离线复现

在 CE 根目录的 PowerShell 中执行。第一条只打印两段请求，不启动外部 CLI，也不建样本。第二条用替身模拟命令返回，测试不依赖模型服务。

```powershell
.\.venv\Scripts\python.exe -B -X utf8 -m vibe_engineering.agent.m0_probe
.\.venv\Scripts\python.exe -B -m pytest -q tests/unit/test_m0_probe.py
```

样本目录新建后，探针将两份样本文件设为只读。每条回答均须与修订、工况、运行、频率及选区一致。探针核对文件清单、只读属性和内容摘要，取消后再次读取工程。缺失、内容变化、外部工具事件、异常退出、超时、格式错误或多重回复都应阻断本次检查。报告只保留已校验的答复与本地诊断。

## 单独授权后复跑外部 CLI

**本轮授权只涵盖上表的两条请求。** 再次实测前应先运行离线预览，按《产品需求文档》§6.1 说明服务和本次外发范围，取得对应授权。未获授权时只执行上节的离线检查。

本探针通过本机 Codex CLI 调用其连接的模型服务。传给 CLI 的内容为结构化回复约束、两条中文指令，以及公开合成资料 `synthetic / R04 / eight / A / 512.4 Hz / H01–H08` 和预览选区 H04。程序不将工程文件、实际网格或真实运行资料作为请求附件。CLI 在独立临时目录以只读模式运行，禁用 shell、应用和多代理工具。请求授权不包含工程修改或求解授权。

仅在已安装并配置可用的 CLI 且获得本次外发授权时，才可使用以下命令。输出目录必须尚不存在，父目录须已存在。选择独立临时目录，避免覆盖既有样本。

```powershell
$out = Join-Path $env:TEMP ("ce-probe-" + [guid]::NewGuid().ToString("N"))
.\.venv\Scripts\python.exe -B -X utf8 -m vibe_engineering.agent.m0_probe --out $out --send-synthetic
if (Test-Path -LiteralPath "$out\probe.json") {
    Get-Content -LiteralPath "$out\probe.json" -Raw -Encoding utf8
}
```

复核时对照同一次报告中的 `before` 和 `after`，并检查 `unchanged` 以及两条 `validated`。新版本的数据结构可能改变新样本的摘要。遇到 `blocked` 或无报告时保留失败记录，不自动重试。
