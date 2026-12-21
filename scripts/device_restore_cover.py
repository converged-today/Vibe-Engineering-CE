"""公开 A 件随包登记。只读复核 R04/R05 对应的正式文件，不执行 SolidCraft。"""

import math
from typing import Any

from vibe_engineering.workspace.portable import Invalid, checked_digest

type Row = dict[str, Any]

# 与 native-revision-model.js 的受支持原件一致。文件内容由 inspect_state 逐个重算摘要。
_COVERS = {
    "R04": (
        4,
        "78c23af60eb371e5fedc1af54e87915d61d9b86b5f89644ee9d005d5017ef429",
        "fee62ccb2a84cd143eaf54515682b0da2bac02edb36b434b6445f312a194ebe9",
    ),
    "R05": (
        5,
        "d8b890cf430ec0296f7e1c5a4450580d92e2ef5629485fce84b1e23126428340",
        "14d1fcdc13a462ad19a24eb3f6b04b3d4e6d9ec35d4b7384a25868ffb5072804",
    ),
}
_SOURCE = _COVERS["R04"][1]
_R05 = _COVERS["R05"][2]
_SPLIT = "6a48ecd066500cae6533f56fd74f1baacdc48df15fce01efa7d0cb8fe95bab37"
_MISSING = "42cfb42a32a697c3670f7cc21d01a57e040455130b14f7262b9651d91db2bbf8"


def _check(ok: object) -> None:
    if not ok:
        raise Invalid("请检查 A 前端盖的驱动参数、原生版、STEP 来源和重放记录。")


def _metadata(value: Row, rev: str) -> None:
    rib, native, step = _COVERS[rev]
    # 底板扣除中心孔和八个安装孔，再加八条筋。仅复核回执，非重新测量。
    expected = (60**2 - 12**2 - 8 * 4**2) * math.pi * 6 + 8 * 22 * rib * 6
    volume = value.get("volume_mm3", math.nan)
    _check(type(volume) in (int, float) and abs(volume - expected) <= 1e-5)
    _check(
        type(value.get("solids")) is int
        and value
        == {
            "kind": "solidcraft-cover-v1",
            "name": "A 前端盖",
            "rev": rev,
            "rib": rib,
            "units": "mm",
            "size_mm": [120, 120, 12],
            "solids": 1,
            "volume_mm3": volume,
            "build": "0.64.0-4eaee762965508a4",
            "source_sha256": _SOURCE,
            "native_sha256": native,
            "step_sha256": step,
        }
    )


def inspect_cover(state: Row, roles: dict[int, str]) -> None:
    revisions: dict[str, Row] = {}
    if "nativeCover" in state:
        cover = state["nativeCover"]
        _check(isinstance(cover, dict) and cover.keys() == {"records", "draft"})
        records = cover["records"]
        _check(isinstance(records, list) and len(records) <= len(_COVERS))
        if cover["draft"] is not None:
            _check(
                len(records) == 1
                and cover["draft"]
                == {
                    "name": "ribThickness",
                    "expression": "5 mm",
                    "unit": "mm",
                    "source_sha256": _SOURCE,
                }
            )
        for rev, row in zip(_COVERS, records, strict=False):
            _check(
                isinstance(row, dict)
                and row.keys() == {"metadata", "native", "step", "time"}
            )
            _check(isinstance(row["time"], str) and 0 < len(row["time"]) <= 80)
            meta = row["metadata"]
            _check(isinstance(meta, dict))
            _metadata(meta, rev)
            revisions[rev] = meta
            for name, role in (("native", "document"), ("step", "step")):
                _check(row[name] == {"blob_sha256": meta[name + "_sha256"]})
                roles[id(row[name])] = role
    for node in state["nodes"]:
        if "nativeRevision" in node:
            meta = node["nativeRevision"]
            _check(
                node["type"] == "part"
                and "stepMesh" in node
                and isinstance(meta, dict)
                and type(meta.get("solids")) is int
                and isinstance(meta.get("rev"), str)
                and revisions.get(meta["rev"]) == meta
                and node["stepMesh"]["source"] == {"blob_sha256": meta["step_sha256"]}
            )
            # 与导入时的单位、实体数和相对体积容差相同，逐版复核。
            for version in node["stepMesh"]["versions"]:
                volume = version.get("volume_mm3")
                _check(
                    version.get("source_unit") == meta["units"]
                    and version.get("solids") == meta["solids"]
                    and type(volume) in (int, float)
                    and abs(volume / meta["volume_mm3"] - 1) < 1e-5
                )


def _faces(faces: object, count: int, max_tag: int) -> None:
    _check(
        isinstance(faces, list)
        and len(faces) == count
        and all(type(n) is int and 0 < n <= max_tag for n in faces)
        and len(set(faces)) == count
    )


def replay_source(node: Row, nodes: dict[str, Row]) -> str:
    """只核对完成记录与两端工程身份。中间 STEP 不随包，不在恢复时调用几何内核。"""
    record = node["coverReplay"]
    _check(
        node["type"] == "part"
        and "stepMesh" in node
        and "meshCaseOf" not in node
        and "nativeRevision" not in node
        and isinstance(record, dict)
        and record.keys()
        == {"source_id", "mesh_id", "input_sha256", "kernel", "steps", "step_sha256"}
    )
    origin = record["source_id"]
    _check(isinstance(origin, str) and origin in nodes and nodes[origin] is not node)
    source = nodes[origin].get("stepMesh")
    initial = checked_digest(record["input_sha256"])
    mesh = checked_digest(record["mesh_id"])
    _check(
        initial in (_R05, _SPLIT, _MISSING)
        and isinstance(source, dict)
        and source.get("source") == {"blob_sha256": initial}
        and any(v["mesh_id"] == mesh and "topology" in v for v in source["versions"])
        and record["kernel"] == "Gmsh 4.15.2 / OpenCASCADE"
    )
    steps = record["steps"]
    _check(isinstance(steps, list) and len(steps) == 3)
    available = {f"H0{i}" for i in range(1, 9)}
    if initial == _MISSING:
        available.remove("H04")
    current = initial
    max_tag = 53 if initial == _SPLIT else 52
    seen = {initial}
    for i, step in enumerate(steps, 1):
        _check(
            isinstance(step, dict)
            and step.keys()
            == {
                "index",
                "operation",
                "target",
                "z_mm",
                "status",
                "input_sha256",
                "output_sha256",
                "before_faces",
                "after_faces",
            }
        )
        target = step["target"]
        _check(isinstance(target, str) and target in available)
        available.remove(target)
        satisfied = initial != _R05 and target == "H01"
        output = checked_digest(step["output_sha256"])
        _check(
            type(step["index"]) is int
            and step["index"] == i
            and step["operation"] == "split_bore"
            and step["z_mm"] == 3
            and step["status"] == ("satisfied" if satisfied else "done")
            and step["input_sha256"] == current
            and (output == current if satisfied else output not in seen)
        )
        _faces(step["before_faces"], 2 if satisfied else 1, max_tag)
        if satisfied:
            _check(step["before_faces"] == step["after_faces"])
        else:
            max_tag += 1
        _faces(step["after_faces"], 2, max_tag)
        seen.add(output)
        current = output
    _check(
        record["step_sha256"] == current
        and node["stepMesh"]["source"] == {"blob_sha256": current}
    )
    return str(origin)
