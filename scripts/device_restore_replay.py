"""AC-024 · 校验通用 STEP 重放历史，不执行几何操作。"""

import math
from typing import Any
from zipfile import ZipFile

from device_restore_edit import edit_steps
from vibe_engineering.workspace.portable import Invalid, checked_digest

type Row = dict[str, Any]
_RECEIPT = {
    "index",
    "status",
    "message",
    "input_sha256",
    "output_sha256",
    "before",
    "after",
    "value_mm",
}


def _check(ok: object) -> None:
    if not ok:
        raise Invalid("STEP 重放记录、步骤顺序或两端网格与工程不符。")


def _validate(node: Row, nodes: dict[str, Row], archive: ZipFile) -> str:
    # 与本机受限工作进程共用输入、单位和几何摘要的数据契约，恢复路径只读。
    from vibe_engineering.solver.step_mesh import GMSH_VERSION
    from vibe_engineering.solver.step_replay import ReplayInput, _State

    edit = "stepEdit" in node
    data = node["stepEdit" if edit else "stepReplay"]
    _check(
        node["type"] == "part"
        and "stepMesh" in node
        and not node.keys()
        & {"nativeRevision", "parametricRevision", "coverReplay", "meshCaseOf"}
        and data.keys()
        == {
            "source_id",
            "mesh_id",
            "input_sha256",
            "kernel",
            "source_unit",
            "status",
            "before",
            "after",
            "steps",
            "step_sha256",
        }
        | ({"mesh_sha256", "topology_sha256"} if edit else set())
        and data["status"] == "completed"
        and data["kernel"] == f"Gmsh {GMSH_VERSION} / OpenCASCADE"
    )
    origin = data["source_id"]
    source = nodes[origin]
    _check(source is not node and source["type"] == "part")
    rows = data["steps"]
    _check(isinstance(rows, list) and 1 <= len(rows) <= 8)
    current = checked_digest(data["input_sha256"])
    record = source["stepMesh"]
    _check(record["source"] == {"blob_sha256": current})
    base = next(
        (v for v in record["versions"] if v["mesh_id"] == data["mesh_id"]), None
    )
    if not base or "topology" not in base or data["source_unit"] != base["source_unit"]:
        raise Invalid("几何准备缺少匹配的源网格。")
    if edit:
        operations = edit_steps(archive, data, base)
        message = "已回读闭合实体并核对移动后的平面。"
    else:
        steps = [{k: v for k, v in row.items() if k not in _RECEIPT} for row in rows]
        spec = ReplayInput.model_validate(
            {"mesh_id": data["mesh_id"], "input_sha256": current, "steps": steps}
        )
        operations = spec.history()
        message = "已重放并回读闭合实体。"
    start = _State(sha256=current, **data["before"])
    _check(
        base
        and start.solids == base["solids"]
        and math.isclose(start.volume_mm3, base["volume_mm3"], rel_tol=1e-7)
    )
    before = start.metrics()
    for index, (raw, op) in enumerate(zip(rows, operations, strict=True), 1):
        digest = checked_digest(raw["output_sha256"])
        end = _State(sha256=digest, **raw["after"])
        after = end.metrics()
        _check(
            type(raw["index"]) is int
            and type(raw["before"]["solids"]) is int
            and all(type(x) in (int, float) for x in raw["before"]["bounds_mm"])
            and type(raw["before"]["volume_mm3"]) in (int, float)
            and ("value_mm" not in op or type(raw["value_mm"]) in (int, float))
            and raw
            == {
                **op,
                "index": index,
                "status": "done",
                "message": message,
                "input_sha256": current,
                "output_sha256": digest,
                "before": before,
                "after": after,
            }
        )
        change = end.solids - before["solids"]
        if op["operation"] == "split":
            axis = "XYZ".index(op["axis"])
            bounds = before["bounds_mm"]
            _check(change > 0 and bounds[axis] < op["value_mm"] < bounds[axis + 3])
        else:
            _check(change == 0)
        if not edit:
            expected = before["volume_mm3"] * math.prod(op.get("factors", []))
            _check(math.isclose(end.volume_mm3, expected, rel_tol=1e-5))
        before, current = after, digest
    target = node["stepMesh"]
    _check(
        _State(sha256=current, **data["after"]).metrics() == before
        and data["step_sha256"] == current
        and target["source"] == {"blob_sha256": current}
        and target["versions"]
    )
    for version in target["versions"]:
        _check(
            "topology" in version
            and version["source_unit"] == "mm"
            and version["solids"] == before["solids"]
            and abs(version["volume_mm3"] / before["volume_mm3"] - 1) < 1e-5
        )
    return str(origin)


def step_replay_source(node: Row, nodes: dict[str, Row], archive: ZipFile) -> str:
    from vibe_engineering.solver.step_mesh import DamagedMesh

    try:
        return _validate(node, nodes, archive)
    except (
        DamagedMesh,
        KeyError,
        TypeError,
        ValueError,
        AttributeError,
        ArithmeticError,
    ) as exc:
        raise Invalid(
            "STEP 重放仅可恢复已完成且来源、单位与几何摘要一致的记录。"
        ) from exc
