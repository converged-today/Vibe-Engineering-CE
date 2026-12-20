"""将 OCC 实体面上的三角形逐一对应到本次 INP 的四面体单元侧。"""

import json
from hashlib import sha256
from itertools import batched
from typing import Any

from .step_source import InvalidStep

MAX_TOPOLOGY = 4 * 1024**2

# CalculiX S1..S4，各行前三个为角点，后三个为 C3D10 对应中间节点。
_SIDES = (
    (0, 1, 2, 4, 5, 6),
    (0, 1, 3, 4, 8, 7),
    (1, 2, 3, 5, 9, 8),
    (0, 2, 3, 6, 9, 7),
)


def element_bodies(model: Any, tags: list[int]) -> list[int]:
    owners: dict[int, int] = {}
    for body, solid in enumerate(model.getEntities(3), 1):
        _, groups, _ = model.mesh.getElements(*solid)
        if len(groups) != 1 or not groups[0]:
            raise InvalidStep(f"实体 {body} 未成功划分。")
        for tag in groups[0]:
            if tag in owners:
                raise InvalidStep("单元重复归属多个实体。")
            owners[tag] = body
    if owners.keys() != set(tags):
        raise InvalidStep("单元与实体归属不完整。")
    return [owners[tag] for tag in tags]


def topology_bytes(
    model: Any,
    order: int,
    bodies: list[int],
    cells: list[list[int]],
    mesh: bytes,
) -> bytes:
    """cells 保留 Gmsh 节点标签，顺序与导出单元和 CalculiX 连接一致。"""
    # 以实体与节点标签为键。即使两个实体贴合，界面也各自属于一个外表面。
    width = 3 if order == 1 else 6
    exterior: dict[tuple[int, ...], tuple[int, int]] = {}
    paired: set[tuple[int, ...]] = set()
    for label, (body, nodes) in enumerate(zip(bodies, cells, strict=True), 1):
        for side, indices in enumerate(_SIDES, 1):
            key = (body, *sorted(nodes[i] for i in indices[:width]))
            if key in paired:
                raise InvalidStep(f"单元 {label} 的 S{side} 为非流形面。")
            if key in exterior:
                del exterior[key]
                paired.add(key)
            else:
                exterior[key] = label, side

    faces: list[dict[str, Any]] = []
    for body, solid in enumerate(model.getEntities(3), 1):
        for dim, tag in sorted(model.getBoundary([solid], oriented=False)):
            kinds, labels, conn = model.mesh.getElements(dim, tag)
            if (
                list(kinds) != [2 if order == 1 else 9]
                or not labels[0]
                or len(conn[0]) != width * len(labels[0])
            ):
                raise InvalidStep(f"实体 {body} 的面 {tag} 缺少完整三角形网格。")
            sides = []
            for tri in batched(conn[0], width):
                match = exterior.pop((body, *sorted(tri)), None)
                if match is None:
                    raise InvalidStep(f"实体 {body} 的面 {tag} 与单元外表面不一致。")
                sides.append(match)
            faces.append(
                {
                    "id": len(faces) + 1,
                    "body": body,
                    "kind": model.getType(dim, tag),
                    "sides": sorted(sides),
                }
            )
    if exterior or not faces:
        raise InvalidStep("存在未归属几何面的单元外表面。")
    data = json.dumps(
        {"schema": 1, "mesh_sha256": sha256(mesh).hexdigest(), "faces": faces},
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    if len(data) > MAX_TOPOLOGY:
        raise InvalidStep("面拓扑超过可存储上限，请简化模型。")
    return data
