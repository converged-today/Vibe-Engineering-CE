"""以完整连通实体为单位，复核装配支承的实例配对和面归属。"""

from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from .assembly_mapping_geometry import Transform, body_regions, transforms
from .connector_geometry import Edge, _edge
from .freeform import Evidence, Verified
from .model_input import InvalidModel, Vector
from .topology_mapping import MappingInput, Surface, _digest
from .topology_mapping_geometry import Region

type Record = dict[str, Any]


@dataclass
class Body:
    number: int
    patches: list[Region]
    center: Vector
    adjacency: set[Edge]
    complete: bool


def _center(surface: Surface, points: set[int]) -> Vector:
    def midpoint(k: int) -> float:
        values = [surface.points[n][k] for n in points]
        return (min(values) + max(values)) / 2

    return midpoint(0), midpoint(1), midpoint(2)


def _bodies(surface: Surface, verified: dict[int, list[Region]]) -> dict[int, Body]:
    faces: dict[int, list[int]] = defaultdict(list)
    for face in surface.faces.values():
        faces[face.body].append(face.id)
    bodies = {}
    for number, ids in sorted(faces.items()):
        group = verified.get(number) or body_regions(
            {i: surface.faces[i] for i in ids}, surface.points
        )
        # 未识别的曲面也属于实例。不得只拿两个实体的公共部分证明一致。
        owner = {i: r.ids[0] for r in group for i in r.ids}
        complete = owner.keys() == set(ids)
        edges: dict[Edge, int] = {}
        adjacency: set[Edge] = set()
        points: set[int] = set()
        for i in ids:
            for tri in surface.faces[i].triangles.values():
                points.update(tri[:3])
                if complete:
                    for j in range(3):
                        key = _edge(tri[j], tri[(j + 1) % 3])
                        other = edges.setdefault(key, owner[i])
                        if other != owner[i]:
                            adjacency.add(_edge(other, owner[i]))

        bodies[number] = Body(
            number, group, _center(surface, points), adjacency, complete
        )
    return bodies


def _coverage(graph: dict[int, set[int]]) -> int:
    # 两个重复件各有候选，也可能只剩同一个目标。增广路只用于计数，不替人配对。
    owners: dict[int, int] = {}

    def assign(body: int, used: set[int]) -> bool:
        for other in sorted(graph[body]):
            if other in used:
                continue
            used.add(other)
            if other not in owners or assign(owners[other], used):
                owners[other] = body
                return True
        return False

    return sum(assign(body, set()) for body in graph)


def _options(
    old: Body, new: Body, chosen: list[Region], binding: str, cad: Evidence
) -> list[tuple[Record, Transform]]:
    if not old.complete or not new.complete:
        return []
    options = []
    if old.number in cad.source or new.number in cad.target:
        candidates = cad.poses.get((old.number, new.number), [])
    else:
        candidates = transforms(old.patches, new.patches)
    for transform in candidates:
        mapped = transform.mapping
        links = {_edge(mapped[a].ids[0], mapped[b].ids[0]) for a, b in old.adjacency}
        if links != new.adjacency:
            continue
        option: Record = {
            "target_body": new.number,
            "center_mm": new.center,
            "rotation": transform.rotation,
            "translation_mm": transform.translation_mm,
            "ids": sorted(i for r in chosen for i in mapped[r.ids[0]].ids),
        }
        # 即使两个对称方向落在同一片支承面上，也不能重用另一个方向的确认。
        correspondence = [(r.ids, mapped[r.ids[0]].ids) for r in old.patches]
        if isinstance(transform, Verified):
            option["occ_faces"] = len(transform.proof)
            option["occ_sha256"] = _digest(
                [m.model_dump() for m in transform.proof.values()]
            )
        option["transform_sha256"] = _digest(
            [binding, old.number, option, correspondence, sorted(links)]
        )
        options.append((option, transform))
    return options


def pair_instances(
    src: Surface,
    dst: Surface,
    spec: MappingInput,
    cad: Evidence,
) -> tuple[Record, list[Record]]:
    source = _bodies(src, cad.source)
    target = _bodies(dst, cad.target)
    wanted = set(spec.ids)
    selection: dict[int, list[Region]] = defaultdict(list)
    for key, instance in source.items():
        for r in instance.patches:
            if wanted.intersection(r.ids):
                selection[key].append(r)
    if wanted != {i for group in selection.values() for r in group for i in r.ids}:
        raise InvalidModel("源支承的实体、完整孔壁或平面无法核实，请检查缺失和拆面。")
    pairs = {p.source_body: p for p in spec.pairs or []}
    if spec.pairs and (
        pairs.keys() != selection.keys()
        or len(pairs) != len(spec.pairs)
        or len({p.target_body for p in spec.pairs}) != len(pairs)
    ):
        raise InvalidModel("请逐一配对所有支承实例，来源和目标均不可重复。")
    binding = _digest(
        [spec.source.model_dump(), spec.target.model_dump(), spec.selection_sha256]
    )
    instances = []
    rows: list[Record] = []
    graph: dict[int, set[int]] = {}
    count = 0
    for number, group in sorted(selection.items()):
        body = source[number]
        pair = pairs.get(number)
        pose = None
        options = []
        for new in target.values():
            for item, transform in _options(body, new, group, binding, cad):
                count += 1
                if count > 8192:
                    raise InvalidModel("装配方向候选过多，请缩小支承选区。")
                options.append(item)
                if (
                    pair
                    and pair.target_body == new.number
                    and pair.transform_sha256 == item["transform_sha256"]
                ):
                    pose = transform
        if pair and not pose:
            raise InvalidModel(f"实体 {number} 的配对、方向或网格已变化，旧确认失效。")
        graph[number] = {option["target_body"] for option in options}
        instances.append(
            {
                "source_body": number,
                "center_mm": body.center,
                "ids": sorted(i for r in group for i in r.ids),
                "regions": len(body.patches),
                "adjacencies": len(body.adjacency),
                "complete": body.complete,
                **({"occ": True} if number in cad.source else {}),
                "options": options,
            }
        )
        for region in group:
            found = pose.mapping[region.ids[0]] if pose else None
            status = "待配对" if options else "缺失"
            row: Record = {
                "label": f"B{number}·{region.label}",
                "source": {
                    "body": number,
                    **region.describe(),
                    **src.evidence(region.ids),
                },
                "target": None,
                "alternatives": [],
            }
            if found and pair:
                if isinstance(pose, Verified):
                    row["occ"] = pose.proof[region.ids[0]].evidence()
                row["target"] = {
                    "body": pair.target_body,
                    **found.describe(),
                    **dst.evidence(found.ids),
                }
                if len(found.ids) > len(region.ids):
                    status = "拆分"
                elif len(found.ids) < len(region.ids):
                    status = "合并"
                else:
                    status = "歧义" if len(options) > 1 else "唯一匹配"
            row["status"] = status
            rows.append(row)
    capacity = _coverage(graph)
    if spec.review and not pairs:
        raise InvalidModel(
            f"装配实例最多配对 {capacity}/{len(graph)}，请先核对实例和方向。"
        )
    return {
        "instances": instances,
        "instance_coverage": f"{capacity}/{len(graph)}",
        "pairs": [pairs[k].model_dump() for k in sorted(pairs)],
    }, rows
