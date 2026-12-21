"""检查 step.js 保存的网格引用，仅读数据，不导入 Gmsh 或调用执行器。"""

import json
import math
import re
from hashlib import sha256
from typing import Any
from zipfile import ZipFile

from device_restore_mechanics import MODES, Mechanics
from vibe_engineering.solver import model_input
from vibe_engineering.solver.step_source import MAX_STEP, InvalidStep, inspect_source
from vibe_engineering.solver.step_topology import MAX_TOPOLOGY
from vibe_engineering.workspace.portable import Invalid, checked_digest
from vibe_engineering.workspace.project_state import decode

type Record = dict[str, Any]
type Cells = dict[int, tuple[str, list[int]]]
type Side = tuple[int, int]
_TET_SIDES = ((0, 2, 1), (0, 1, 3), (1, 2, 3), (2, 0, 3))
_TET_EDGES = ((0, 1), (1, 2), (2, 0), (0, 3), (1, 3), (2, 3))
_MAX_SAFE_INTEGER = 2**53 - 1
_SETTINGS = {"order", "fineness", "size_mm"}
_STRATEGIES = {"default", "cone-rings", "local-curvature", "dense-curvature"}
_PROFILE_SCHEMAS = {
    "gap-refined": "step-v4-gap-refined",
    "clamp-refined": "step-v4-clamp-refined",
    "gap-graded": "step-v5-gap-graded",
    "clamp-graded": "step-v5-clamp-graded",
    "clamp-balanced": "step-v6-clamp-balanced",
}
# 只带回工作台摘要。质量诊断按网格重算，不保存诊断报告、确认标志和执行票据。
_METRICS = {
    "size_mm",
    "min_quality",
    "worst_element",
    "volume_mm3",
    "mesh_volume_mm3",
}
_MESH_FIELDS = {
    *_METRICS,
    "mesh_id",
    "mesh",
    "settings",
    "nodes",
    "elements",
    "solids",
    "element_type",
    "source_unit",
    "quality_metric",
    "gmsh_version",
    "input_sha256",
    "mesh_sha256",
}
_TOPOLOGY_FIELDS = _MESH_FIELDS | {
    "topology",
    "topology_sha256",
    "strategy",
    "support",
    *MODES,
    "connectors",
}


def _check(
    condition: object, message: str = "STEP 来源、网格版本、单元连接或设置与记录不符。"
) -> None:
    if not condition:
        raise Invalid(message)


def _mesh(data: bytes) -> tuple[tuple[int, int, str], Cells, float]:
    # 只接受 step_worker 生成的两张数据卡，复用模型预检的编号、数值、上限和几何检查。
    text = data.decode("ascii")
    cards = list(model_input._cards(text))
    _check(len(cards) == 2 and "**" not in text)
    (_, first, options, _), (_, second, parameters, _) = cards
    kind = parameters.get("TYPE", "")
    _check(
        first == "NODE"
        and not options
        and second == "ELEMENT"
        and kind in ("C3D4", "C3D10")
        and parameters == {"TYPE": kind, "ELSET": "SOLID"}
    )
    model = model_input._Input()
    for _, name, args, rows in cards:
        # 前端 Number 不能回读 Fortran D 指数。生成器仅写 E 指数。
        _check(all("D" not in row for row in rows))
        model.card(name, args, rows)
    points, elements = model.nodes, model.elements
    _check(
        list(points) == list(range(1, len(points) + 1))
        and list(elements) == list(range(1, len(elements) + 1))
    )
    used: set[int] = set()
    seen: set[tuple[int, ...]] = set()
    for _, numbers in elements.values():
        corners = tuple(sorted(numbers[:4]))
        _check(corners not in seen and all(i in points for i in numbers))
        seen.add(corners)
        used.update(numbers)
        coords = [points[i] for i in numbers]
        model_input._geometry(kind, coords)
        if kind == "C3D10":
            for (a, b), mid in zip(_TET_EDGES, coords[4:], strict=True):
                start, end = coords[a], coords[b]
                center = tuple((x + y) / 2 for x, y in zip(start, end, strict=True))
                _check(math.dist(center, mid) <= 1e-7 * math.dist(start, end))
    _check(used == points.keys())
    width = max(p[0] for p in points.values()) - min(p[0] for p in points.values())
    return (len(points), len(elements), kind), elements, width


def _boundary(cells: Cells) -> tuple[dict[Side, int], int]:
    """按完整公共三角面连通。贴合但节点独立的两个体不能按坐标焊接。"""
    parents = list(range(len(cells) + 1))

    def root(i: int) -> int:
        while parents[i] != i:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i

    facets: dict[tuple[int, ...], tuple[int, int, bool] | None] = {}
    mids: dict[tuple[int, int], int] = {}
    corners: set[int] = set()
    for label, (kind, nodes) in cells.items():
        corners.update(nodes[:4])
        if kind == "C3D10":
            for (i, j), mid in zip(_TET_EDGES, nodes[4:], strict=True):
                a, b = nodes[i], nodes[j]
                edge = (min(a, b), max(a, b))
                _check(mids.setdefault(edge, mid) == mid)
        for side, (i, j, k) in enumerate(_TET_SIDES, 1):
            a, b, c = nodes[i], nodes[j], nodes[k]
            key = tuple(sorted((a, b, c)))
            positive = a < b < c or b < c < a or c < a < b
            if key not in facets:
                facets[key] = label, side, positive
                continue
            other = facets[key]
            if other is None or other[2] == positive:
                raise Invalid("网格存在非流形面或重复朝向的公共面。")
            parents[root(label)] = root(other[0])
            facets[key] = None
    _check(len(set(mids.values())) == len(mids) and corners.isdisjoint(mids.values()))
    owner: dict[int, int] = {}
    for label, (_, nodes) in cells.items():
        part = root(label)
        _check(
            all(owner.setdefault(n, part) == part for n in nodes),
            "独立实体的网格不能共用节点。",
        )
    return {
        (ref[0], ref[1]): root(ref[0]) for ref in facets.values() if ref is not None
    }, len(set(owner.values()))


def _positive(value: object) -> bool:
    return type(value) is int and 0 < value <= _MAX_SAFE_INTEGER


def _topology(
    data: bytes, digest: str, cells: Cells
) -> tuple[int, dict[int, int], dict[int, int]]:
    """以 INP 单元标签与 CalculiX S1–S4 为准，每个外表面必须恰好登记一次。"""
    obj = decode(data)
    if not isinstance(obj, dict) or obj.keys() != {"schema", "mesh_sha256", "faces"}:
        raise Invalid("STEP 拓扑结构无效。")
    faces = obj["faces"]
    _check(
        type(obj["schema"]) is int
        and obj["schema"] == 1
        and obj["mesh_sha256"] == digest
        and isinstance(faces, list)
        and 0 < len(faces) <= 4 * len(cells),
        "拓扑结构或绑定的网格摘要不符。",
    )
    boundary, count = _boundary(cells)
    _check(1 <= count <= 64)
    bodies: dict[int, int] = {}
    owners: dict[int, int] = {}
    parents: dict[int, int] = {}
    for face in faces:
        _check(face.keys() == {"id", "body", "kind", "sides"})
        number, body, kind, sides = (
            face["id"],
            face["body"],
            face["kind"],
            face["sides"],
        )
        _check(
            _positive(number)
            and number not in owners
            and _positive(body)
            and body <= count
            and isinstance(kind, str)
            and kind.strip()
            and kind.isprintable()
            and "<" not in kind
            and ">" not in kind
            and isinstance(sides, list)
            and sides
        )
        owners[number] = body
        for pair in sides:
            _check(
                isinstance(pair, list) and len(pair) == 2 and all(map(_positive, pair))
            )
            label, side = pair
            component = boundary.pop((label, side), None)
            if component is None:
                raise Invalid("拓扑包含不存在、重复或内部的单元面。")
            _check(
                bodies.setdefault(body, component) == component,
                "拓扑混用了不同实体的面。",
            )
            parents[(label - 1) * 4 + side] = number
    _check(
        not boundary and len(bodies) == len(set(bodies.values())) == count,
        "拓扑未完整覆盖网格外表面或实体归属不符。",
    )
    maximum = max(owners)
    _check(maximum + max(parents) <= _MAX_SAFE_INTEGER)
    return count, owners, {maximum + key: face for key, face in parents.items()}


def _support(version: Record, faces: dict[int, int], sides: dict[int, int]) -> None:
    def selection(ids: object) -> None:
        if not isinstance(ids, list) or not all(map(_positive, ids)):
            raise Invalid("选面列表无效。")
        selected = set(ids)
        _check(len(selected) == len(ids), "选集包含重复面号。")
        # 允许按 CAD 面选中一组或直接选择单元侧，但同一组内不能重复覆盖。
        for number in selected:
            _check(
                number in faces or (number in sides and sides[number] not in selected),
                "面号不属于当前网格或 CAD 面与单元面重叠。",
            )

    support = version["support"]
    _check(
        support.keys() == {"mesh_id", "ids", "sets"}
        and support["mesh_id"] == version["mesh_id"]
        and isinstance(support["sets"], list),
        "固定支承与当前网格版本不符。",
    )
    selection(support["ids"])
    if version["solids"] > 1 and support["ids"]:
        # 装配允许先保存部分实例的支承。求解前另核对每个实体的完整固定面。
        _check(
            not version.keys() & MODES
            and not any(
                c.get("enabled") is True for c in version.get("connectors", [])
            ),
            "多实体固定支承不能叠加已应用的工况或已启用的连接器。",
        )
    names: set[str] = set()
    for group in support["sets"]:
        _check(group.keys() == {"name", "ids"} and group["ids"])
        name = group["name"]
        _check(
            isinstance(name, str)
            and 0 < len(name) <= 48
            and name == name.strip()
            and name == name.strip("\ufeff")
            and not re.search(r"[<>\x00-\x1f\x7f-\x9f]", name)
            and name not in names,
            "选集名称无效或重复。",
        )
        names.add(name)
        selection(group["ids"])


def _contact(
    version: Record, faces: dict[int, int], digest: str, topology: str
) -> None:
    """只允许恢复接触参数。复核、确认与求解仍由工作台重新执行。"""
    contact = version["contact"]
    fields = ("master_face", "support_face", "slave_face", "load_face")
    _check(
        version["solids"] == 2
        and version["element_type"] == "C3D4"
        and contact.keys()
        == {
            *fields,
            "mesh_id",
            "candidate_sha256",
            "guide",
            "young_mpa",
            "poisson",
            "force_n",
        }
        and contact["mesh_id"] == version["mesh_id"]
        and contact["guide"] == "xmin-ymin",
        "接触参数或网格版本不符，只能迁移未确认的双体接触设置。",
    )
    # 与 contact_geometry.inspect 的候选编号一致，不能将另一版的候选摘要挪过来。
    key = f"stack-v1:{version['mesh_id']}:{digest}:{topology}".encode("ascii")
    _check(
        contact["candidate_sha256"] == sha256(key).hexdigest(),
        "接触候选摘要与网格或拓扑不符。",
    )
    ids = [contact[field] for field in fields]
    _check(
        all(_positive(i) and i in faces for i in ids) and len(set(ids)) == 4,
        "接触面号无效或重复。",
    )
    master, support, slave, load = (faces[i] for i in ids)
    _check(
        master == support and slave == load and master != slave,
        "接触面与支承面、载荷面归属不符。",
    )
    young, poisson, force = contact["young_mpa"], contact["poisson"], contact["force_n"]
    _check(
        all(
            type(x) in (float, int) and math.isfinite(x)
            for x in (young, poisson, force)
        )
        and 100 <= young <= 1e6
        and 0 <= poisson <= 0.45
        and force > 0,
        "接触材料或载荷参数超出范围。",
    )


def _version(version: Record, step: str, unit: str, info: tuple[int, int, str]) -> None:
    count, cells, kind = info
    modern = "topology" in version
    _check(
        version.keys() <= (_TOPOLOGY_FIELDS if modern else _MESH_FIELDS),
        "网格版本含未知字段或缺少应用条件所需的面拓扑。",
    )
    _check(
        type(version["nodes"]) is int
        and type(version["elements"]) is int
        and type(version.get("solids", 1)) is int
        and (version["nodes"], version["elements"], version["element_type"]) == info
        and version["source_unit"] == unit
        and isinstance(version["gmsh_version"], str)
        and isinstance(version.get("quality_metric", ""), str)
        and all(type(version[key]) in (int, float) for key in _METRICS & version.keys())
        and version.get("input_sha256", step) == step
        and version.get("mesh_sha256", version["mesh"]["blob_sha256"])
        == version["mesh"]["blob_sha256"]
        and count >= 4
        and cells > 0
    )
    settings = version["settings"]
    _check(isinstance(settings, dict))
    refined = "profile" in settings
    _check(settings.keys() == (_SETTINGS | {"profile"} if refined else _SETTINGS))
    order = 1 if kind == "C3D4" else 2
    _check(
        str(settings["order"]) == str(order)
        and str(settings["fineness"]) in {str(i) for i in range(1, 11)}
        and type(settings["size_mm"]) in (float, int)
        and 0 <= settings["size_mm"] <= 1e9
    )
    # 对应 step_mesh._identity。旧网格保留原始编号，不能挂接新选集或补造拓扑。
    if modern:
        _check(version["gmsh_version"] == "4.15.2")
        _check(
            version.get("quality_metric", "minSICN") == "minSICN"
            and (
                "worst_element" not in version
                or _positive(version["worst_element"])
                and version["worst_element"] <= cells
            )
            and ("min_quality" not in version or 0.01 <= version["min_quality"] <= 1),
            "网格质量摘要或最低质量单元编号无效。",
        )
    schemas: tuple[str, ...]
    if refined:
        profile = settings["profile"]
        _check(
            modern
            and isinstance(profile, str)
            and profile in _PROFILE_SCHEMAS
            and version.get("strategy") == profile
            and version["solids"] == 2
            and order == 1
            and settings["size_mm"] > 0
            and version.get("size_mm", settings["size_mm"]) == settings["size_mm"],
            "局部加密的策略、尺寸、单元阶次或实体数量不符。",
        )
        schemas = (_PROFILE_SCHEMAS[profile],)
    elif modern:
        strategy = version.get("strategy", "default")
        _check(isinstance(strategy, str) and strategy in _STRATEGIES)
        schemas = ("step-v3",)
    else:
        schemas = ("step-v1", "step-v2")
    key = [
        version["gmsh_version"],
        step,
        float(settings["size_mm"]),
        order,
        int(settings["fineness"]),
    ]
    _check(
        any(
            sha256(json.dumps([schema, *key]).encode("ascii")).hexdigest()
            == version["mesh_id"]
            for schema in schemas
        )
    )


def inspect_versions(records: list[Record], archive: ZipFile) -> dict[int, str]:
    # 只登记从系统节点或快照节点精确定位的引用对象。别处的同名键或同摘要不能借用角色。
    roles: dict[int, str] = {}
    units: dict[str, str] = {}
    groups: dict[tuple[str, str | None], list[tuple[str, Record]]] = {}
    identities: dict[str, tuple[str, str | None]] = {}

    def reference(ref: Record, role: str) -> str:
        _check(ref.keys() == {"blob_sha256"})
        roles[id(ref)] = role
        return checked_digest(ref["blob_sha256"])

    def blob(digest: str, limit: int) -> bytes:
        item = archive.getinfo("blobs/" + digest)
        _check(0 < item.file_size <= limit)
        data = archive.read(item)
        _check(sha256(data).hexdigest() == digest)
        return data

    try:
        for record in records:
            _check(record.keys() == {"source", "selected", "versions"})
            selected, versions = record["selected"], record["versions"]
            _check(
                type(selected) is int
                and isinstance(versions, list)
                and 0 <= selected < len(versions)
            )
            source = reference(record["source"], "step")
            if source not in units:
                units[source] = inspect_source(blob(source, MAX_STEP))
            current: set[str] = set()
            for version in versions:
                digest = reference(version["mesh"], "mesh")
                topology = (
                    reference(version["topology"], "topology")
                    if "topology" in version
                    else None
                )
                pair = digest, topology
                if topology is not None:
                    _check(
                        version["mesh_id"] not in current,
                        "同一零件重复登记相同网格版本。",
                    )
                    current.add(version["mesh_id"])
                _check(identities.setdefault(version["mesh_id"], pair) == pair)
                groups.setdefault(pair, []).append((source, version))

        # 同一资源的不同快照可以有各自的选择。一次只保留一版的网格与外表面索引。
        for (digest, topology), versions in groups.items():
            raw_mesh = blob(digest, model_input.MAX_INPUT)
            info, cells, width = _mesh(raw_mesh)
            if topology is not None:
                raw_topology = blob(topology, MAX_TOPOLOGY)
                count, faces, sides = _topology(raw_topology, digest, cells)
                mechanics = Mechanics(raw_mesh, raw_topology, width)
            for source, version in versions:
                _version(version, source, units[source], info)
                if topology is not None:
                    _check(version["solids"] == count)
                    _check(version.get("topology_sha256", topology) == topology)
                    if "support" in version:
                        _support(version, faces, sides)
                    if "contact" in version:
                        _contact(version, faces, digest, topology)
                    mechanics.check(version)
    except (InvalidStep, model_input.InvalidModel) as exc:
        raise Invalid("STEP 或网格没有通过只读输入检查。") from exc
    return roles
