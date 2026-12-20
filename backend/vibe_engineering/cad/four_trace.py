"""只读查证公开 R05 的独立四孔工况。发布件与提案的关联由工作页核对。"""

import re
from os.path import abspath
from pathlib import Path

from . import release, trace
from .trace import Record, _check, _record

_ALL = {f"H0{i}" for i in range(1, 9)}
_FOUR = ("H01", "H03", "H05", "H07")
# m0_audit 的原始八孔网格及 m4_input 的四孔有效输入。后者只剔除几何清单摘要注释。
_MESH = "6033627a3847bff4fd7069c134248a62a650515483a950e1cc1a0ba002349563"
_PHYSICAL = "7e2ae074b10d22dae34d2b06690639193b340dea2f5b5827e5d066f8491eda87"


def _four(
    doc: Record, audit: Record, precheck: Record, files: dict[str, bytes]
) -> set[str]:
    hashes = doc["source_sha256"]
    _check(
        doc["condition"] == audit["condition"] == "four"
        and audit["revision"] == "R05"
        and doc["constraints"] == "H01、H03、H05、H07 整孔壁，含中间节点，固定平移 1–3"
        and hashes["mesh.json"] == _MESH
        and hashes["R05.step"] == release._STEPS["R05"]
        and audit["physical_digest"] == _PHYSICAL,
        "四孔工况、R05 几何、原始网格或有效输入不符",
    )
    geometry = _record(files["geometry.json"])
    design = geometry["revisions"]["R05"]
    mesh = _record(files["mesh.json"])
    summary = doc["mesh"]
    _check(
        design["step_sha256"] == mesh["step_sha256"] == hashes["R05.step"]
        and design["mass_kg"] == doc["design_mass_kg"]
        and geometry["material"]
        == {"name": "示例铝", **doc["material"]}
        == release._ALUMINUM
        and mesh["element_type"] == summary["element_type"] == "C3D10"
        and mesh["quality"] == summary["quality"]
        and all(len(mesh[key]) == summary[key] for key in ("nodes", "elements")),
        "四孔工况的材料、设计质量或网格与本次 R05 不符",
    )
    # 八个安装位置仍保留为 NSET。节点集存在并不代表施加了约束。
    sets = precheck["conversion"]["scopes"]["MODEL"]["nsets"]
    supports = mesh["supports"]
    _check(sets.keys() == supports.keys() == _ALL, "四孔预检必须保留完整八组节点集")
    corners = {n for row in mesh["elements"] for n in row[1:5]}
    for name, group in sets.items():
        nodes = set(supports[name])
        _check(
            len(nodes) == len(group["members"]) == group["size"] > 0
            and nodes == set(group["members"]),
            f"{name} 节点集与原始网格不符",
        )
        if name in _FOUR:
            _check(
                audit["constraints"][name]
                == {"corners": len(nodes & corners), "midpoints": len(nodes - corners)},
                f"{name} 角点或中间节点数不符",
            )
    deck = files["R05.inp"].splitlines()
    _check(
        deck.count(b"*Boundary") == 1
        and deck[deck.index(b"*Boundary") + 1 :]
        == [
            *(f"{name},1,3".encode() for name in _FOUR),
            b"*Node File",
            b"U",
            b"*End Step",
        ],
        "实际提交物的固定孔位、自由度或请求不符",
    )
    return set(_FOUR)


def verify_four(review: Path, state: Record) -> Record:
    path = Path(abspath(review))
    attempt = state.get("attempt")
    _check(
        isinstance(attempt, str)
        and re.fullmatch("[a-f0-9]{16}", attempt)
        and path.name == "review"
        and path.parent.name == attempt
        and re.fullmatch("P[0-9]{4,8}", path.parent.parent.name)
        and path.parent.parent.parent.name == "validation"
        and state.get("error") is None,
        "四孔验证目录、尝试编号或状态不符",
    )
    return trace._verify_condition(path, state, _four)
