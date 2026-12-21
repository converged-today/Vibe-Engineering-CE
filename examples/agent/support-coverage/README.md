# 安装孔支承只读检查

对应第 07 章 PL-03、第 10 章 AC-068。将此目录作为工程插件导入，单独导入同级的 `skill` 目录可阅读检查方法。两个目录都不含可执行脚本。宿主将 `inspect.supportCoverage` 路由到固定检查函数。

## 公开输入与复现

同级的 `complete.json` 和 `missing-h04.json` 为本仓自建的合成摘要。每片孔壁仅用一个二次四面体侧演示数据关系。H01 两片面共享一条边。第二份保留 H04 的预期位置，实际没有对应面。它们仅用于回归，不能证明真实网格覆盖、约束有效或求解可用。

在仓库根目录的开发环境中运行以下代码，可将固定格式的 JSON 输出到标准输出。

```python
import json
from pathlib import Path
from vibe_engineering.agent.coverage import export_coverage

for name in ("complete.json", "missing-h04.json"):
    payload = json.loads((Path("examples/agent") / name).read_bytes())
    print(export_coverage(payload).decode("utf-8"))
```

执行 `python -m pytest -q tests/unit/test_agent_coverage.py` 核对两份固定输出和原输入摘要。歧义用例为 H04 增加第二组候选并按顺序重建测试引用。自由模态用例改用独立工况、`free_modal` 和空支承列表。

## 输入与证据

- `expected` 给出单一装配实例、实体、设计修订和装配坐标系下的预期孔心，单位为 mm。每孔的 `candidates` 为空表示缺面，单组内的面须共同覆盖，多组表示待确认。
- `mesh` 引用 `expected_sha256`。每条记录给出 CAD 面、孔心、单元号、S1 至 S4 侧号和按 CalculiX 顺序排列的 C3D4 或 C3D10 完整单元连接。孔心按输入值直接核对，不做自动吸附。
- `constraints` 引用 `mesh_revision` 和 `mesh_sha256`，只传生效的零位移固定选区。每侧的自由度作用于列出的全部节点。只有所有面、单元侧、节点和三个平移自由度齐全才计一个孔。
- `inspect_coverage(payload)` 返回量纲为 `1` 的检查结果。`coverage` 显示覆盖分数、待确认或不适用。`location` 定位实例和版本，`holes` 保留逐孔证据。格式、引用或选区冲突抛出 `ValueError`。
- SHA-256 基于 Python 的 `json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")`。`input_sha256` 覆盖三个端口组成的完整对象。`output_sha256` 覆盖检查函数返回值中除该字段自身以外的内容，不含宿主另附的插件信息。摘要只能核对输入间的一致性，原始 CAD 和网格来源需由宿主另行核验。
