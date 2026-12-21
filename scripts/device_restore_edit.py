"""AC-024/071 · 只读核对平面偏移的原网格、法向与逐步体积增量。"""

import math
from typing import Any
from zipfile import ZipFile

from vibe_engineering.workspace.portable import Invalid

type Row = dict[str, Any]


def _check(ok: object) -> None:
    if not ok:
        raise Invalid("直接编辑的源网格、平面选区或偏移量与重放历史不符。")


def edit_steps(archive: ZipFile, data: Row, version: Row) -> list[Row]:
    from vibe_engineering.solver import connector_geometry as geo
    from vibe_engineering.solver import model_input
    from vibe_engineering.solver.step_edit import EditInput, _Selection
    from vibe_engineering.solver.step_topology import MAX_TOPOLOGY
    from vibe_engineering.solver.topology_mapping_geometry import _normal

    spec = EditInput.model_validate(
        {
            "mesh_id": data["mesh_id"],
            "input_sha256": data["input_sha256"],
            "mesh_sha256": data["mesh_sha256"],
            "topology_sha256": data["topology_sha256"],
            "steps": [
                {"face_id": row["face_id"], "offset_mm": row["offset_mm"]}
                for row in data["steps"]
            ],
        }
    )
    _check(
        version["mesh"] == {"blob_sha256": spec.mesh_sha256}
        and version["topology"] == {"blob_sha256": spec.topology_sha256}
    )

    def blob(digest: str, limit: int) -> bytes:
        item = archive.getinfo("blobs/" + digest)
        _check(0 < item.file_size <= limit)
        return archive.read(item)

    raw = blob(spec.mesh_sha256, model_input.MAX_INPUT)
    faces = geo.inspect(
        raw, blob(spec.topology_sha256, MAX_TOPOLOGY), version["solids"]
    )
    model = model_input._Input()
    for _, key, args, rows in model_input._cards(raw.decode("ascii")):
        model.card(key, args, rows)
    shifts: dict[int, float] = {}
    result = []
    for op, row in zip(spec.steps, data["steps"], strict=True):
        f = faces[op.face_id]
        selection = _Selection.model_validate(row["selection"])
        _check(f.kind == "Plane" and f.body == selection.body and f.triangles)
        before, after = row["before"], row["after"]
        delta = after["volume_mm3"] - before["volume_mm3"]
        _check(
            delta * op.offset_mm > 0
            and math.isclose(
                delta, selection.area_mm2 * op.offset_mm, rel_tol=1e-5, abs_tol=1e-7
            )
        )
        _check(row["input_sha256"] != row["output_sha256"])
        # 同一面可多次偏移。面号始终取自原件，平面距离计入此前此面的位移。
        offset = shifts.get(op.face_id, 0.0)
        for side, tri in f.triangles.items():
            normal = _normal(model.nodes, side, tri)
            length = math.hypot(*normal)
            _check(
                length > 0
                and math.dist([x / length for x in normal], selection.normal) <= 1e-6
            )
            point = model.nodes[tri[0]]
            separation = math.sumprod(
                [a - b for a, b in zip(selection.center_mm, point, strict=True)],
                selection.normal,
            )
            _check(abs(separation - offset) <= 1e-5)
        shifts[op.face_id] = offset + op.offset_mm
        result.append(
            {
                "operation": "offset",
                **op.model_dump(),
                "selection": selection.model_dump(),
            }
        )
    return result
