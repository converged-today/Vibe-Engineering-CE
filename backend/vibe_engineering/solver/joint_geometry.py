"""只使用已复核的 B5 网格及 B6 区域，保留实体节点、单元和作用区编号。"""

import math
from collections import defaultdict
from dataclasses import dataclass
from hashlib import sha256
from itertools import combinations

from . import connector as b6
from . import connector_geometry as geom
from . import model_input as inp
from . import step_mesh
from .connector_geometry import Face, _dot, _scale
from .contact_geometry import _cross, _minus
from .joint_schema import Candidate, Conditions, Link, Plane
from .model_input import InvalidModel, Vector
from .step_mesh import MeshSummary
from .step_topology import MAX_TOPOLOGY


@dataclass
class Geometry:
    candidate: Candidate
    model: inp._Input
    faces: dict[int, Face]
    weights: dict[int, dict[int, float]]


def _area(face: Face, pts: geom.Points) -> tuple[Plane, dict[int, float]]:
    weights: dict[int, float] = defaultdict(float)
    for tri in face.triangles.values():
        a, b, c = (pts[i] for i in tri[:3])
        area = math.hypot(*_cross(_minus(b, a), _minus(c, a))) / 2
        # 均布面力的一致节点载荷。直边二阶三角形的角点形函数积分为零。
        for n in tri[-3:]:
            weights[n] += area / 3
    total = math.fsum(weights.values())
    return Plane(
        id=face.id,
        body=face.body,
        side_count=len(face.triangles),
        node_count=len(face.nodes),
        area_mm2=total,
        center_mm=[
            math.fsum(pts[n][i] * w for n, w in weights.items()) / total
            for i in range(3)
        ],
    ), {n: w / total for n, w in weights.items()}


def inspect(
    mesh_id: str, mesh: bytes, topology: bytes, summary: MeshSummary | None = None
) -> Geometry:
    mh, th = sha256(mesh).hexdigest(), sha256(topology).hexdigest()
    try:
        if len(topology) > MAX_TOPOLOGY:
            raise InvalidModel("连接器面拓扑超过限制。")
        if summary and (
            summary.mesh_sha256 != mh
            or summary.topology_sha256 != th
            or summary.mesh_id
            != step_mesh._identity(
                summary.input_sha256,
                summary.requested_size_mm,
                summary.order,
                summary.fineness,
                strategy=summary.strategy,
            )
        ):
            raise InvalidModel("连接器的 STEP、网格或拓扑摘要不符。")
        faces = geom.inspect(mesh, topology, summary.solids if summary else None)
        model = inp._Input()
        for _, key, args, rows in inp._cards(mesh.decode("ascii")):
            model.card(key, args, rows)
        if (
            list(model.nodes) != list(range(1, len(model.nodes) + 1))
            or list(model.elements) != list(range(1, len(model.elements) + 1))
            or summary
            and (
                summary.nodes != len(model.nodes)
                or summary.elements != len(model.elements)
                or summary.element_type != model.elements[1][0]
                or (summary.order, summary.element_type)
                not in ((1, "C3D4"), (2, "C3D10"))
            )
        ):
            raise InvalidModel("连接器网格编号、数量或单元类型不符。")
        planes = []
        weights = {}
        for f in faces.values():
            if f.normal is not None:
                plane, weights[f.id] = _area(f, model.nodes)
                planes.append(plane)
        if not planes:
            raise InvalidModel("找不到可加载的平面。")
        candidate = Candidate(
            mesh_id=mesh_id,
            mesh_sha256=mh,
            topology_sha256=th,
            candidate_sha256=b6._digest(["joint-v1", mesh_id, mh, th]),
            bodies=sorted({f.body for f in faces.values()}),
            faces=planes,
        )
        return Geometry(candidate, model, faces, weights)
    except InvalidModel:
        raise
    except (ValueError, LookupError, TypeError, RecursionError, ArithmeticError) as exc:
        raise InvalidModel("无法复核连接器的网格或拓扑，请重新划分。") from exc


def _pin_k(mode: b6.Motion, value: float | None, scale: float) -> float | None:
    if mode == "free":
        return 0.0
    if mode == "rigid":
        return None
    if value is None or not 1e-6 <= value * scale <= 1e15:
        raise InvalidModel("销弹簧刚度超出可计算范围，请核对单位。")
    return value * scale


def _bolt_k(c: b6.Bolt, length: float) -> list[float | None]:
    # 等截面圆杆的线性 Timoshenko 刚度。在两端中点表达相对运动，
    # 端部平移中已扣除平均转角造成的刚体偏移，弯曲与横剪解耦。
    d, young = c.diameter * 1000, c.young / 1e6
    if not (1e-3 <= d <= 1e4 and 100 <= young <= 1e6 and 0 <= c.poisson <= 0.49):
        raise InvalidModel("请核对螺栓直径、弹性模量和泊松比。")
    shear = young / (2 * (1 + c.poisson))
    area = math.pi * d**2 / 4
    inertia = area * d**2 / 16
    kappa = 6 * (1 + c.poisson) / (7 + 6 * c.poisson)
    kt = 1 / (length**3 / (12 * young * inertia) + length / (kappa * shear * area))
    kb = young * inertia / length
    values = [kt, kt, young * area / length, kb, kb, 2 * shear * inertia / length]
    if not all(1e-6 <= k <= 1e15 for k in values):
        raise InvalidModel("螺栓等效刚度超出可计算范围。")
    return list(values)


def _end(g: Geometry, i: int, edge: int | None) -> tuple[Vector, list[int]]:
    f = g.faces[i]
    if f.cylinder:
        return f.cylinder.center_mm, sorted(f.nodes)
    if edge:
        cylinder = b6._round(g.faces[edge])
        assert f.origin is not None
        delta = _dot(_minus(cylinder.center_mm, f.origin), cylinder.axis)
        return _minus(cylinder.center_mm, _scale(cylinder.axis, delta)), sorted(
            g.faces[edge].rims[i].nodes
        )
    x, y, z = next(p.center_mm for p in g.candidate.faces if p.id == i)
    return (x, y, z), sorted(f.nodes)


def _outward(face: Face) -> Vector:
    assert face.normal
    return _scale(face.normal, -1 if next(iter(face.triangles))[1] in (1, 4) else 1)


def _link(g: Geometry, c: b6.Connector) -> Link:
    if isinstance(c, b6.Pin):
        if len(c.faces) != (1 if c.interaction == "ground" else 2):
            raise InvalidModel("一根销仅支持每体一个完整圆柱面，限单体接地或两体连接。")
        stiffness = [
            None,
            None,
            _pin_k(c.axial, c.stiffness, 0.001),
            None,
            None,
            _pin_k(c.rotation, c.torsion, 1000),
        ]
        f = g.faces[c.faces[0]]
        axis = b6._round(f).axis
        a, first = _end(g, f.id, None)
        if c.interaction == "ground":
            if max(axis, key=abs) < 0:
                axis = _scale(axis, -1.0)
            return Link(
                id=c.id,
                origin_mm=list(a),
                axis=list(axis),
                first=[],
                second=first,
                stiffness=stiffness,
            )
        b, second = _end(g, c.faces[1], None)
    else:
        if c.preload:
            raise InvalidModel("尚未映射螺栓预紧及夹紧接触，请取消预紧。")
        other = c.nut or c.thread
        assert other
        for edge in (c.headEdge, c.nutEdge, c.thread):
            if (
                edge
                and c.diameter * 1000 > 2 * b6._round(g.faces[edge]).radius_mm + 1e-6
            ):
                raise InvalidModel(f"螺栓直径超过所选孔 {edge} 的直径。")
        a, first = _end(g, c.head, c.headEdge)
        b, second = _end(g, other, c.nutEdge)
        axis = _scale(_outward(g.faces[c.head]), -1.0)
        if (
            _dot(axis, _minus(b, a)) <= 0
            or c.nut
            and _dot(_outward(g.faces[c.nut]), axis) < 0.999999
        ):
            raise InvalidModel("螺栓两端须选相背的外端面，请核对头部和螺母方向。")
    diff = _minus(b, a)
    length = math.hypot(*diff)
    if length < 1e-6 or math.hypot(*_cross(axis, diff)) > 1e-6 * length:
        raise InvalidModel("两端作用区中心不同轴或重合，请改选同轴圆边或圆柱面。")
    if isinstance(c, b6.Bolt):
        stiffness = _bolt_k(c, length)
    return Link(
        id=c.id,
        origin_mm=list(_minus(a, _scale(diff, -0.5))),
        axis=list(_scale(diff, 1 / length)),
        first=first,
        second=second,
        stiffness=stiffness,
    )


def _separation(g: Geometry, links: list[Link]) -> None:
    # 仅放行可用全局轴或连接轴证明各体分离的网格，不对穿透或贴合默补接触。
    if len(g.candidate.bodies) == 1:
        return
    groups: dict[int, set[int]] = defaultdict(set)
    for f in g.faces.values():
        groups[f.body].update(f.nodes)
    check_clearance(groups, g.model.nodes, links)


def check_clearance(
    groups: dict[int, set[int]], points: geom.Points, links: list[Link]
) -> None:
    pairs = set(combinations(sorted(groups), 2))
    directions: list[Vector] = [(1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)]
    for link in links:
        x, y, z = link.axis
        directions.append((x, y, z))
    for axis in directions:
        spans = {}
        for body, nodes in groups.items():
            coords = [_dot(points[i], axis) for i in nodes]
            spans[body] = (min(coords), max(coords))
        pairs = {
            (i, j)
            for i, j in pairs
            if max(spans[i][0], spans[j][0]) - min(spans[i][1], spans[j][1]) <= 1e-7
        }
        if not pairs:
            return
    i, j = min(pairs)
    raise InvalidModel(
        f"实体 {i}、{j} 可能贴合或穿透，连接器独立计算仅支持可核实间隙的实体。"
    )


def bindings(g: Geometry, s: Conditions) -> tuple[list[b6.Selection], list[Link]]:
    if (
        s.mesh_id != g.candidate.mesh_id
        or s.candidate_sha256 != g.candidate.candidate_sha256
    ):
        raise InvalidModel("网格或连接器候选已更改，请重新复核。")
    if not s.confirmed:
        raise InvalidModel("请先确认连接器及工况。")
    if (
        s.load_face not in g.weights
        or s.support_face is not None
        and s.support_face not in g.weights
    ):
        raise InvalidModel("支承面或加载面不属于当前候选平面。")
    if not 1e-7 <= math.hypot(*s.force_n) <= 1e10:
        raise InvalidModel("请核对加载合力，模应在 1e-7 至 1e10 N 之间。")
    support = g.faces[s.support_face] if s.support_face else None
    load = g.faces[s.load_face]
    if support and support.body == load.body:
        raise InvalidModel("支承与加载须分属不同实体，使载荷经连接器传递。")
    selections = b6._validate(
        g.faces,
        b6.ConnectorSet(
            mesh_id=s.mesh_id,
            connectors=s.connectors,
            support_ids=[support.id] if support else [],
        ),
    )
    if not 1 <= len(selections) <= 32:
        raise InvalidModel("请启用 1 至 32 个连接器。")
    links = []
    for c in s.connectors:
        if not c.enabled:
            continue
        link = _link(g, c)
        nodes = set(link.first + link.second)
        if (support and nodes & support.nodes) or nodes & load.nodes:
            raise InvalidModel(
                f"「{c.name}」作用区与固定支承或加载面共用节点，请重选。"
            )
        links.append(link)
    if any(not link.first for link in links) != (support is None):
        raise InvalidModel("接地销须选择无额外支承，其余连接必须指定一个固定支承平面。")
    # 多组分别接地的刚体可能都满秩，但仍有与加载路径无关的孤立部件。
    reachable = {load.body}
    for _ in g.candidate.bodies:
        before = len(reachable)
        for region in selections:
            if reachable.intersection(region.bodies):
                reachable.update(region.bodies)
        if before == len(reachable):
            break
    if isolated := set(g.candidate.bodies) - reachable:
        raise InvalidModel(f"实体 {min(isolated)} 与加载路径孤立，请检查启用的连接器。")
    _separation(g, links)
    return selections, links
