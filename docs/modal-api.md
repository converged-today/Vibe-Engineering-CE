# R04 与 R05 模态对比只读接口

本接口对应《MVP 开发计划》§3「按运行查证」和《产品需求文档》§4 的证据要求。服务只读取启动时指定的已生成对比包。查阅不创建工作区，不改变采信、复核或求解状态。

## 检查与启动工作台

先按 [项目说明](../README.md) 安装 CE 依赖并构建界面。在项目根目录打开 PowerShell，指定独立预览工作区和已生成的四文件对比包。以下两行路径可按本机情况调整。

```powershell
$ws = 'D:\Vibe-CE\预览工作区'
$archive = 'D:\Vibe-CE\对比包'
.\.venv\Scripts\python.exe -B scripts/start_workbench.py --workspace $ws --modal-archive $archive --check
```

脚本先校验归档并打印 R04、R05 的运行号，随后检查工作区和前端构建。`--check` 不创建工作区，不监听端口。若提示缺少构建或源码更新，请执行 `npm --prefix frontend run build`，完成后重新检查。构建检查依据 `dist/index.html` 的时间、所引用的脚本和样式，以及 `src`、`public` 和配置文件的时间。复制文件若保留了旧时间戳，建议重新构建。

检查通过后去掉 `--check` 启动服务。

```powershell
.\.venv\Scripts\python.exe -B scripts/start_workbench.py --workspace $ws --modal-archive $archive
```

打开 [本机预览](http://127.0.0.1:8769/)，按 Ctrl+C 停止。端口被占用时可追加 `--port 8770`，脚本不会终止已有服务。预览工作区可在重启时复用，请与 CE 默认的 `workspace` 和对比包分开。预览脚本不会自动重建、打开浏览器或重置数据。工作台原有的合成工程命令仍会按操作保存至指定预览工作区。

## 接口路径

单独运行本机 API 时也可使用原有入口，其默认端口为 8765，启动时不检查前端构建。

```powershell
uv run --locked vibe-ce-api --workspace $ws --modal-archive $archive
```

| GET 路径 | 成功时返回的原始文件 |
| --- | --- |
| `/api/modal-comparison` | `comparison.json`，包含 `r04`、`r05` 和 `pairs` 等对比数据 |
| `/api/modal-comparison/R04` | `R04.json`，对应 R04 指定运行的查看器数据 |
| `/api/modal-comparison/R05` | `R05.json`，对应 R05 指定运行的查看器数据 |

成功响应为原文件的 JSON 字节。修订区分大小写，不支持查询参数或任意文件名。服务仅监听 IPv4 本机回环地址，浏览器需从同源工作台访问。

## 归档与校验

归档内的 `manifest.json` 含两个映射。`sha256` 逐项列出上述三个文件的 SHA-256 小写十六进制摘要。`runs` 按 `R04`、`R05` 保存 `run_id` 和原复核记录的 `review_sha256`。清单不通过接口返回。

首次访问核对两版修订、指定运行、`hashes["review.json"]` 及全部六阶记录。对比表中的 `frequencies_hz` 依次与同版本振型的 `mode` 和 `dat_hz` 对应。跨版本的振型配对来自对比包中的 `pairs`，接口不按阶号推断配对，也不重算判据。

[归档脚本](../scripts/m0_comparison_archive.py) 还写入任务号、票据、输入与 VTU 摘要，接口会对照这些信息检查查证对象。设计质量以 kg 对照，网格质量从 g 换算后单独对照。每阶外表面向量数量须与查看器点数一致。原生件和网格归属的完整检查由 [ZIP 核验脚本](../scripts/m0_verify_bundle.py) 单独完成，可加 `--revision R04` 或 `--revision R05` 限定预期修订。

每次访问都核对启动时的清单原文和三份数据的摘要。首次核验通过后，未请求的文件按流校验，无需再次解析所有振型。请使用来源可信的完整归档。此检查能发现内容变化或归属不一致，无法认证启动前清单的发布者。更换对比包后需重启服务。

| HTTP 状态 | 含义 |
| --- | --- |
| 403 | 主机或浏览器来源不符合本机同源要求 |
| 404 | 未指定对比包或请求的修订不受支持 |
| 409 | 已配置归档缺失、文件或清单变化、运行错配或六阶记录不符。应核对原始归档，不能用最近运行补齐 |
| 422 | 请求带有查询参数 |

## 合成回归

```powershell
uv run --locked pytest -q tests/unit/test_modal_api.py
```

测试使用隔离目录、合成频率和模拟链接属性。通过 FastAPI 进程内客户端核对原文返回、错误处理、启动选项和只读性。实机验收另需核对对应 CAD、输入、原始求解结果及独立参照。
