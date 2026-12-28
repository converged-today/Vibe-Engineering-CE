# 拉伸试样的脚本复盘与回归检查

这个小算例独立于支架建模。可以用它验证脚本版本、两种求解器的输出和工程助手中的复盘记录。它只验证一组简单的线弹性边界条件。

## 预期值

试样长 100 mm，截面 10 × 10 mm，弹性模量 200,000 MPa，泊松比 0.3。沿 X 轴划分 10 个 C3D8 单元，共 44 个节点。左端限制轴向位移，附加最少的横向约束以消除刚体运动。右端四个节点分别施加 250 N 轴向拉力。

- 轴向位移应为 FL/(EA) = 0.005 mm，左端 X 向合反力应为 −1,000 N。检查脚本对位移和合反力使用相对容差 0.00001。
- 右端角点存在横向收缩，最大位移模长约为 0.0050045 mm。核对解析解请用 U1。
- 两个输入文件的几何、材料和边界条件相同，输出关键字按求解器分别生成。
- 上一次复盘发现 CalculiX 会自动调整省略的最小增量。当前脚本在 `*STATIC` 显式设置初始增量、步长、最小和最大增量为 `1., 1., 1.E-5, 1.`。换版后重新检查两个日志，确认调整警告已消失且 U1 和合反力保持一致。

## 从空目录复现

按[快速开始](../../docs/quickstart.md)准备 Python 环境、CalculiX 2.24 与本机 Abaqus 2026 学习版。在仓库根目录打开 PowerShell，把下列三个软件路径改为本机路径。只运行已核对的示例脚本。每次用新目录，避免覆盖上轮结果。

```powershell
$py = (Resolve-Path .\.venv\Scripts\python.exe).Path
$tool = (Resolve-Path .\.venv\Scripts\vibe-tools.exe).Path
$ccx = (Resolve-Path ..\ve-tools\ccx.exe).Path
$abaqus = 'D:\Program Files\SIMULIA\Commands\abq2026le.bat'
$launcher = 'D:\Program Files\SIMULIA\CAE\2026LE\win_b64\code\bin\SMALauncherLE.exe'
$run = (New-Item -ItemType Directory -Path (Join-Path $env:TEMP ('coupon-' + [guid]::NewGuid().ToString('N')))).FullName
$project = $run
$env:PYTHONUTF8 = '1'
& $tool --project $project scan | Out-Null
Copy-Item -Path .\examples\rsi\scripts\*.py -Destination (Join-Path $project 'scripts')
Push-Location $run
try {
    & $py -I -B (Join-Path $project 'scripts\build_coupon.py')
    if ($LASTEXITCODE) { throw '生成失败' }
    & $ccx -i coupon_ccx
    if ($LASTEXITCODE) { throw 'CalculiX 求解失败' }
    & $abaqus job=coupon input=coupon.inp interactive
    if ($LASTEXITCODE) { throw 'Abaqus 求解失败' }
    & $py -I -B (Join-Path $project 'scripts\check_coupon.py')
    if ($LASTEXITCODE) { throw '位移或反力回归失败' }
    foreach ($file in 'coupon.dat','coupon_ccx.dat','coupon.odb') {
        $record = & $tool --project $project inspect $file --launcher $launcher | ConvertFrom-Json
        if (-not $record.ok) { throw "读取失败 $file" }
        $record.observation
    }
    & $tool --project $project review | Out-Null
    & $tool --project $project export | Set-Content -Encoding UTF8 .\review.md
    Get-Content .\review.md -Encoding UTF8
} finally {
    Pop-Location
}
$run
```

看到两行 `PASS` 后，检查软件运行日志和 `review.md` 中的来源记录。默认设置下两份脚本和三个结果文件会触发一次自动总结。脚本由上面的 Python 命令显式执行，复盘工具只盘点脚本和读取指定文件。报告不会自动采信终端中的 PASS。

## 在工作台复用

新建一个系统，打开「工程助手 → 脚本复盘 → 脚本目录与周期设置」，点「复制 CLI 项目路径」。把上文的 `$project = $run` 改成 `$project = Get-Clipboard -Raw`，在空白系统首次执行。结束后点击「刷新」。重复试验时保留原来的 `$project`，只更换 `$run`，跳过脚本复制步骤，避免覆盖已改动的版本。

修改脚本后先核对变更，重新求解并检查。将验证过的适用条件和依据整理为工程记忆。若要请 Codex 帮忙分析，先选择当前对象，再将复盘带入提问草稿并核对外发范围。
