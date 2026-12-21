"""用同一网格分别复核完整接触面、B6 选区及其交集。"""

import math
from dataclasses import dataclass

from . import connector as b6
from . import joint_geometry as joint
from . import spatial_geometry as spatial
from .clamp_schema import Candidate, Conditions
from .contact_geometry import _SIDES, _cross, _minus
from .joint_schema import Link
from .model_input import InvalidModel
from .step_mesh import MeshSummary


@dataclass
class Assembly:
    candidate: Candidate
    geometry: joint.Geometry
    size: float


def inspect(
    mesh_id: str, mesh: bytes, topology: bytes, summary: MeshSummary | None = None
) -> Assembly:
    g = joint.inspect(mesh_id, mesh, topology, summary)
    if len(g.candidate.bodies) != 2 or g.model.elements[1][0] != "C3D4":
        raise InvalidModel("夹紧接触需要两个独立实体和一次 C3D4 网格。")
    a = spatial.inspect(mesh_id, mesh, topology, summary)
    c = Candidate.model_validate(a.candidate.model_dump())
    if any(p.curved for p in c.pairs):
        raise InvalidModel("夹紧接触只支持初始贴合的平面。")
    # 必须有独立的支承和加载平面。两端建议面不作为用户确认。
    c.faces = [f for f in c.faces if f.face in g.weights]
    by_body: dict[int, int] = {}
    for f in sorted(c.faces, key=lambda x: -x.area_mm2):
        by_body.setdefault(f.body, f.face)
    if len(by_body) != 2:
        raise InvalidModel("两体均须提供与接触区不共节点的独立外平面。")
    c.support_face, c.load_face = (by_body[b] for b in c.bodies)
    c.candidate_sha256 = c.fingerprint()
    return Assembly(c, g, a.size)


def _bore(g: joint.Geometry, i: int, link: Link, diameter: float) -> bool:
    face = g.faces[i]
    bore = face.cylinder
    if not bore or diameter > 2 * bore.radius_mm + 1e-6:
        return False
    x, y, z = link.origin_mm
    u, v, w = link.axis
    if math.hypot(*_cross(bore.axis, (u, v, w))) > 1e-6 or math.hypot(
        *_cross(_minus(bore.center_mm, (x, y, z)), bore.axis)
    ) > max(1e-8, 1e-6 * bore.radius_mm):
        return False
    # B6 的完整圆柱也可能是外圆柱。孔壁实体外法向应指向孔轴。
    e, k = next(iter(face.triangles))
    cell = g.model.elements[e][1]
    a, b, c = (g.model.nodes[cell[j]] for j in _SIDES[k - 1])
    return (
        math.sumprod(_cross(_minus(b, a), _minus(c, a)), _minus(bore.center_mm, a)) > 0
    )


def _check_bolt(g: joint.Geometry, c: b6.Bolt, link: Link, contact: set[int]) -> None:
    for i in contact:
        if abs(math.sumprod(joint._outward(g.faces[i]), link.axis)) < 1 - 1e-8:
            raise InvalidModel(f"螺栓「{c.name}」须垂直接触面 {i}。")
    # 头部/螺母必须通过真实孔壁连到贴合面。整面选取亦复核几何，
    # 不把相背平面中心恰好对齐的两个实心件认作贯穿螺栓。
    diameter = c.diameter * 1000
    ends = [(c.head, c.headEdge)]
    if c.nut:
        ends.append((c.nut, c.nutEdge))
    for plane, edge in ends:
        if not any(
            plane in f.rims
            and contact.intersection(f.rims)
            and (edge is None or edge == i)
            and _bore(g, i, link, diameter)
            for i, f in g.faces.items()
        ):
            raise InvalidModel(
                f"面 {plane} 缺少与螺杆同轴且直径足够的完整通孔，请核对端面和圆边。"
            )
    if c.thread:
        # 直接穿至接触面的螺纹孔与接触共节点，已由作用区检查阻止。
        # 允许经同轴光孔和独立台肩连接的内螺纹段。
        thread = g.faces[c.thread]
        if not _bore(g, c.thread, link, diameter) or not any(
            f.body == thread.body
            and contact.intersection(f.rims)
            and thread.rims.keys() & f.rims.keys()
            and _bore(g, i, link, diameter)
            for i, f in g.faces.items()
        ):
            raise InvalidModel("螺纹端须通过独立台肩与同轴光孔连至接触面。")


def bindings(a: Assembly, s: Conditions) -> tuple[list[b6.Selection], list[Link]]:
    c, g = a.candidate, a.geometry
    if s.mesh_id != c.mesh_id or s.candidate_sha256 != c.candidate_sha256:
        raise InvalidModel("网格或接触候选已变更，请重新检测和复核。")
    if len(s.pairs) != len(c.pairs) or {
        (p.master_face, p.slave_face) for p in s.pairs
    } != {(p.master_face, p.slave_face) for p in c.pairs}:
        raise InvalidModel("主从面漏选、重复或与候选不符。")
    planes = {f.face: f for f in c.faces}
    if s.support_face not in planes or s.load_face not in planes:
        raise InvalidModel("支承与加载须为候选平面，不能与接触面共节点。")
    base, top = g.faces[s.support_face], g.faces[s.load_face]
    if base.body == top.body:
        raise InvalidModel("支承与加载必须分别位于不同的实体。")
    magnitude = math.hypot(*s.force_n)
    if not 1e-7 <= magnitude <= 1e10:
        raise InvalidModel("外载合力模应在 1e-7 至 1e10 N 之间。")
    contact = {i for p in c.pairs for i in (p.master_face, p.slave_face)}
    selections = b6._validate(
        g.faces,
        b6.ConnectorSet(
            mesh_id=s.mesh_id,
            connectors=s.connectors,
            support_ids=[base.id, top.id],
            contact_ids=sorted(contact),
        ),
    )
    if not 1 <= len(selections) <= 32:
        raise InvalidModel("须启用 1 至 32 个连接器。")
    blocked = base.nodes | top.nodes
    for i in contact:
        blocked.update(g.faces[i].nodes)
    links = []
    loaded = False
    for item in s.connectors:
        if not item.enabled:
            continue
        if isinstance(item, b6.Pin) and item.interaction == "ground":
            raise InvalidModel("夹紧已指定固定支承，不支持附加接地销。")
        # B7 的 _link 仅负责无初应变杆件几何和六分量刚度。预紧在
        # clamp 的独立调节自由度上施加，保留原始设置和完整选区。
        elastic = item
        if isinstance(item, b6.Bolt) and item.preload:
            if item.force is None or not 1e-7 <= item.force <= 1e10:
                raise InvalidModel("请核对每根螺栓的预紧力，单位 N。")
            loaded = True
            elastic = b6.Bolt.model_validate(
                item.model_dump(exclude_none=True, exclude={"force", "display"})
                | {"preload": False}
            )
        link = joint._link(g, elastic)
        if blocked.intersection(link.first + link.second):
            raise InvalidModel(f"「{item.name}」作用区与支承、加载或接触面共节点。")
        if isinstance(item, b6.Bolt):
            _check_bolt(g, item, link, contact)
        links.append(link)
    if not loaded:
        raise InvalidModel("夹紧接触至少需要一根启用预紧的螺栓。")
    return selections, links
