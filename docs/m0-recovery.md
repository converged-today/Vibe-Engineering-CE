# M0 · R04 与 R05 同次原始结果恢复

2026-12-19 在 Windows 参考环境实测，**指定运行的六阶重提取通过**。原始计算来自 [M0 实机回归](m0-native.md)，复核由 pytest 夹具模拟，未取得工程师签署。本轮未重新求解，未做独立参照比对或工程放行。

依据为本地 `E:\VibeCAE\vibe-engineering-docs`《MVP 开发计划》§3、§6.2，《第一版开工终审》§2–4 和《产品需求文档》§3.2、§5。检查范围为同次输入、票据、运行、原始输出与发布结果的对应关系。

## 两版实机后处理复验

2026-12-19，分别在 `E:\VibeCAE\tmp\ce-r05\recovery01` 的两个独立子目录中实测。两包的作业号、票据号相同，测试按原包绝对路径、指定运行号、复核 SHA-256 的固定组合筛选，并核对包内修订、模拟确认回执和测试标识。每次只读取一版的开发回归资料。

| 核对项 | R04 | R05 |
| --- | --- | --- |
| 运行 | `Rztnykz9i` | `Rc5fj00ri` |
| 每阶覆盖节点 | 10,650 | 10,647 |
| 同次第四阶 DAT（Hz） | 16889.87 | 16827.91 |
| 整个原包摘要不变 | 58 个文件 | 57 个文件 |
| 两种恢复路径和原件相同的 `result.json` SHA-256 | `c5860a3ef7a5d1f95b3b76d8495eac0f67f39cd8ae2a1a29b53802dbb459d18a` | `00638ec18b1decca82c6f5c9e55c46c5d0909e11878006060d8d69f3d6b582e7` |
| 逐文件摘要、六阶频率与拒绝原因 | [R04 报告](E:/VibeCAE/tmp/ce-r05/recovery01/recovery-r04/recovery.json) | [R05 报告](E:/VibeCAE/tmp/ce-r05/recovery01/recovery-r05/recovery.json) |

每版分别执行以下两条路径。

1. **发布结果全缺。** 复制原包的复核目录，排除所有 `results` 和 `result.json`，核实没有 VTU。对该副本执行 `recover`，只从同次原始资料重新提取到 `restored`。
2. **仅第四阶发布场缺失。** 另一副本仅移除第四阶向量、模长与有效掩码数组。`readback` 明确拒绝并显示“VTU 缺阶 [4]”。原始 DAT 和 FRD 完整，在 `restored-field` 中重提取成功。原缺场副本保持缺场。

两条路径均在新目录再次运行 `readback`，逐阶核对频率、振型和节点覆盖。R05 同次 DAT 读数依次为 5723.870、10373.79、10383.07、16827.91、16834.20、19483.16 Hz。两版各自的冻结输入、模拟确认、票据、运行日志、原始输出、发布指标和 VTU 均与原包逐字节相同。此项没有跨版振型配对。

测试进程通过 Python 审计钩子阻止子进程。命令注册表只允许每次成功恢复执行一次 `extract_results`，回读和预期失败的调用均不得执行工程命令。每次调用前后比较来源副本摘要。

**不可恢复的情况**　原始 FRD 追加无关字节或整段移除第 4 阶时，恢复因原始结果摘要不符而停止，不产生恢复目录。传入另一版运行号时提交回执不匹配。重复指向已有恢复目录被拒绝，原有结果未覆盖。另对外层脚本执行 [9 项入口保护检查](E:/VibeCAE/tmp/ce-r05/recovery01/guards.json)，包括两版交叉错配路径、运行号或复核摘要，未知运行、以副本冒充原包及复用输出目录。

## 早期 R04 单包记录

- [原始测试包](E:/VibeCAE/outputs/Vibe-Engineering-CE/M0-20261219-Rztnykz9i/TEST-ONLY.txt) 对应任务 `J20261219-001`、票据 `Q000001-J20261219-001`、运行 `Rztnykz9i`，原求解器为 CalculiX 2.24。复核记录 SHA-256 为 `b62c51b08ceca5a8a807c636885c21bbf4ea96c78ee2635d51d0fb8a563fd05e`。
- 只读核对原包标识、模拟复核人、回执和运行归属。复制时排除 `result.json` 和所有 `results` 目录。在来源副本上调用 `scripts/m0_modal.py recover`，将结果提取到全新目录。测试进程通过 Python 审计钩子阻止子进程启动。
- [恢复结果](E:/VibeCAE/tmp/m0next01/recovery-r04-02/restored/result.json) 的 DAT 频率依次为 5778.733、10408.07、10409.34、16889.87、16892.49、19494.90 Hz。六阶场各覆盖 10,650 个节点。原始运行目录、票据、模拟确认回执、任务日志、指标与 VTU 均与原包一致。原版和恢复版 `result.json` 的 SHA-256 均为 `c5860a3ef7a5d1f95b3b76d8495eac0f67f39cd8ae2a1a29b53802dbb459d18a`。
- [恢复检查清单](E:/VibeCAE/tmp/m0next01/recovery-r04-02/recovery.json) 保存逐文件 SHA-256、六阶读数与拒绝原因。原包 **58 个文件** 的相对路径和摘要前后一致。

| 反例 | 实测行为 |
| --- | --- |
| 指向非指定测试夹具 | 拒绝，未创建输出目录 |
| 请求另一运行号 | 运行与票据不符，未产生恢复结果 |
| 对单独副本的 FRD 追加测试字节 | 原始结果摘要不符，未产生恢复结果 |
| 再次使用已恢复目录 | 拒绝覆盖，已有恢复文件的摘要不变 |

## 复跑

从 CE 根目录执行。使用已固定的参考后端 `1ebfc9389911adbdcca30e4f5427ee58e4ec883c` 和本机参考虚拟环境。脚本默认锁定 R04 原始回归包、运行号及摘要。R05 必须显式传入三者。两版均使用 `tmp\ce-r05\recovery01` 下新的 `recovery-` 前缀目录，原 R04 命令仍可使用 `tmp\m0next01`。

```powershell
$base = 'E:\VibeCAE\tmp\ce-r05\recovery01'
[System.IO.Directory]::CreateDirectory($base) | Out-Null
$env:TEMP = $env:TMP = $base
$env:PYTHONPATH = 'E:\VibeCAE\tmp\m0next01\ref\backend'
$env:PYTHONDONTWRITEBYTECODE = '1'
$ref = 'E:\VibeCAE\Vibe-CAE\.venv\Scripts\python.exe'
$r05 = 'E:\VibeCAE\outputs\Vibe-Engineering-CE\M0-20261219-Rc5fj00ri\review'
$sha05 = 'a4192d47831ce52f4cc537c2518cf8d97ef0329f571c7c8976ecb39d89ac2f41'
$tag = [guid]::NewGuid().ToString('N').Substring(0, 8)
& $ref -B -X utf8 tests/live/r04_recovery.py --review $r05 --run-id Rc5fj00ri --sha256 $sha05 --out "$base\recovery-r05-$tag"
if ($LASTEXITCODE -ne 0) { throw 'R05 恢复回归失败' }
& $ref -B -X utf8 tests/live/r04_recovery.py --out "$base\recovery-r04-$tag"
if ($LASTEXITCODE -ne 0) { throw 'R04 恢复回归失败' }
```

复跑失败时保留该次目录，核对错误与原始记录，再另选新目录。故障副本仅用于拒绝检查。待人工复核的输入包未参与本次回归。
