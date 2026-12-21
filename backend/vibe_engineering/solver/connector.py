"""销和螺栓的版本设置与实体复核。此接口只校验作用区，求解前须在连接器静力中预检查。"""

import json
import math
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from . import connector_geometry as geom
from .contact_geometry import MeshRef, Strict, _cross, _minus
from .model_input import MAX_ELEMENTS, InvalidModel
from .step_mesh import MeshSummary

type Id = Annotated[int, Field(gt=0, lt=2**31)]
type Positive = Annotated[float, Field(gt=0)]
type Motion = Literal["free", "rigid", "spring"]

MESSAGE = "设置已复核，尚未转换为求解输入。请在连接器静力或螺栓预紧与接触中复核工况。"

_UNITS: dict[str, dict[str, float]] = {
    "stiffness": {"N/m": 1, "N/mm": 1000},
    "torsion": {"N·m/rad": 1},
    "diameter": {"m": 1, "mm": 1e-3, "cm": 1e-2, "in": 0.0254},
    "young": {"Pa": 1, "kPa": 1e3, "MPa": 1e6, "GPa": 1e9},
    "density": {"kg/m³": 1},
    "poisson": {"": 1},
    "force": {"N": 1, "kN": 1e3, "MN": 1e6},
}


class Display(Strict):
    unit: str = Field(max_length=12)
    text: str = Field(
        max_length=64,
        pattern=r"^-?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?$",
    )


class Common(MeshRef):
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    name: str = Field(min_length=1, max_length=48)
    enabled: bool
    behavior: Literal["RBE3", "RBE2"]
    display: dict[str, Display] | None = None

    @model_validator(mode="after")
    def _check_name(self) -> Self:
        self.require("display", self.display is not None, "显示单位")
        for key, raw in (self.display or {}).items():
            scale = _UNITS.get(key, {}).get(raw.unit)
            value = getattr(self, key, None) if scale else None
            if (
                not scale
                or value is None
                or not math.isclose(float(raw.text) * scale, value, rel_tol=1e-14)
            ):
                raise ValueError("原始输入、显示单位和规范量不一致。")
        if (
            self.name.strip() != self.name
            or not self.name.isprintable()
            or "<" in self.name
            or ">" in self.name
        ):
            raise ValueError("请检查连接器名称，不能包含首尾空白、控制字符或尖括号。")
        return self

    def require(self, field: str, active: bool, label: str) -> None:
        if (field in self.model_fields_set) != active or (
            getattr(self, field) is not None
        ) != active:
            raise ValueError(f"请检查{label}，只提交当前生效的字段。")


class Pin(Common):
    type: Literal["pin"]
    interaction: Literal["ground", "body"]
    rotation: Motion
    torsion: Positive | None = None
    axial: Motion
    stiffness: Positive | None = None
    faces: list[Id] = Field(min_length=1, max_length=256)

    @model_validator(mode="after")
    def _check(self) -> Self:
        self.require("torsion", self.rotation == "spring", "扭转刚度（N·m/rad）")
        self.require("stiffness", self.axial == "spring", "轴向刚度（N/m）")
        if len(self.faces) != len(set(self.faces)):
            raise ValueError("同轴圆柱面不能重复选取。")
        if self.interaction == "body" and len(self.faces) < 2:
            raise ValueError("体与体连接至少需要两个部件的同轴圆柱面。")
        return self


class Bolt(Common):
    type: Literal["bolt"]
    boltType: Literal["nut", "screw"]
    head: Id
    headEdge: Id | None = None
    nut: Id | None = None
    nutEdge: Id | None = None
    thread: Id | None = None
    diameter: Positive
    young: Positive
    poisson: float = Field(gt=-1, lt=0.5)
    density: Positive
    preload: bool
    force: Positive | None = None

    @model_validator(mode="after")
    def _check(self) -> Self:
        self.require("nut", self.boltType == "nut", "螺母面")
        self.require("thread", self.boltType == "screw", "螺纹端圆柱面")
        self.require("headEdge", self.headEdge is not None, "螺栓头边")
        self.require(
            "nutEdge", self.nut is not None and self.nutEdge is not None, "螺母边"
        )
        self.require("force", self.preload, "预紧力（N）")
        return self


type Connector = Annotated[Pin | Bolt, Field(discriminator="type")]


class ConnectorSet(MeshRef):
    connectors: list[Connector] = Field(max_length=256)
    support_ids: list[Id] = Field(default_factory=list, max_length=4 * MAX_ELEMENTS)
    contact_ids: list[Id] = Field(default_factory=list, max_length=4 * MAX_ELEMENTS)

    @model_validator(mode="after")
    def _check(self) -> Self:
        if any(c.mesh_id != self.mesh_id for c in self.connectors):
            raise ValueError("连接器跨网格版本，请重新选择。")
        if len({c.id for c in self.connectors}) != len(self.connectors) or len(
            {c.name for c in self.connectors}
        ) != len(self.connectors):
            raise ValueError("连接器编号或名称重复，请更换名称并重试。")
        return self


class Selection(Strict):
    id: str
    faces: list[int]
    bodies: list[int]
    side_count: int
    node_count: int
    selection_sha256: str


def _digest(data: object) -> str:
    return sha256(
        json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode(
            "ascii"
        )
    ).hexdigest()


def _face(faces: dict[int, geom.Face], i: int) -> geom.Face:
    if i not in faces:
        raise InvalidModel(f"面 {i} 不属于当前网格，请选取完整的 CAD 面。")
    return faces[i]


def _round(f: geom.Face) -> geom.Cylinder:
    if f.cylinder is None:
        raise InvalidModel(f"实体 {f.body} 面 {f.id} 不是完整圆柱面，请重选。")
    return f.cylinder


def _pin(c: Pin, faces: dict[int, geom.Face]) -> dict[int, geom.Rim | None]:
    group = [_face(faces, i) for i in c.faces]
    bodies = {f.body for f in group}
    if c.interaction == "ground" and len(bodies) != 1:
        raise InvalidModel("体与地连接只能选择一个实体的同轴圆柱面。")
    if c.interaction == "body" and len(bodies) < 2:
        raise InvalidModel("体与体连接至少需要两个部件的同轴圆柱面。")
    ref = _round(group[0])
    for f in group[1:]:
        if not geom.coaxial(ref, _round(f)):
            raise InvalidModel(
                f"面 {group[0].id} 与面 {f.id} 不同轴，请重新选择同一根销的圆柱面。"
            )
    return dict.fromkeys(c.faces)


def _bolt(c: Bolt, faces: dict[int, geom.Face]) -> dict[int, geom.Rim | None]:
    head = _face(faces, c.head)
    other_id = c.nut or c.thread
    assert other_id is not None
    other = _face(faces, other_id)
    if head.body == other.body:
        raise InvalidModel("螺栓头与另一端须属于不同体。")
    selected: dict[int, geom.Rim | None] = {}
    axes: list[geom.Cylinder] = []
    for f, edge in ((head, c.headEdge), (other, c.nutEdge)):
        if f.id == c.thread:
            axes.append(_round(f))
            selected[f.id] = None
            continue
        if f.normal is None:
            raise InvalidModel(f"面 {f.id} 不是平面，请选取端部平面或完整圆边。")
        if edge is None:
            selected[f.id] = None
        else:
            cylinder = _face(faces, edge)
            axes.append(_round(cylinder))
            if f.id not in cylinder.rims:
                raise InvalidModel(f"面 {f.id} 与面 {edge} 不形成完整端部圆边。")
            selected[f.id] = cylinder.rims[f.id]
    assert head.normal is not None and head.origin is not None
    axis = other.normal if other.normal is not None else _round(other).axis
    origin = other.origin if other.origin is not None else _round(other).center_mm
    if (
        math.hypot(*_cross(head.normal, axis)) > 1e-6
        or abs(math.sumprod(_minus(head.origin, origin), axis)) < 1e-8
    ):
        raise InvalidModel("螺栓两端方向不符或轴向距离为零，请核对端面。")
    if len(axes) == 2 and not geom.coaxial(*axes):
        raise InvalidModel("螺栓两端不同轴，请核对端部圆边和螺纹端。")
    return selected


def _validate(faces: dict[int, geom.Face], settings: ConnectorSet) -> list[Selection]:
    # 对直接指派的面和真实单元侧核查，避免相邻但作用区域不同的面被误判为复用。
    used: dict[geom.Side, str] = {}
    used_nodes: dict[int, str] = {}
    external = {s for f in faces.values() for s in f.triangles}
    last = max(faces)
    for i in settings.support_ids:
        if i > last:
            e, s = divmod(i - last - 1, 4)
            if (e + 1, s + 1) not in external:
                raise InvalidModel(f"支承单元面 {i} 已失效。")
            used[e + 1, s + 1] = "固定支承"
        else:
            used.update(dict.fromkeys(_face(faces, i).triangles, "固定支承"))
    for i in settings.contact_ids:
        used.update(dict.fromkeys(_face(faces, i).triangles, "接触"))
    active: list[Selection] = []
    for c in settings.connectors:
        group = _pin(c, faces) if isinstance(c, Pin) else _bolt(c, faces)
        if not c.enabled:
            continue
        sides: set[geom.Side] = set()
        nodes: set[int] = set()
        for i, rim in group.items():
            part = rim.sides if rim else set(faces[i].triangles)
            labels = rim.nodes if rim else faces[i].nodes
            conflict = next((used[s] for s in part if s in used), None)
            if not conflict:
                conflict = next(
                    (used_nodes[n] for n in labels if n in used_nodes), None
                )
            if conflict:
                raise InvalidModel(
                    f"「{c.name}」面 {i} 与「{conflict}」重复使用作用区域，请重选或停用。"
                )
            sides.update(part)
            nodes.update(labels)
        used.update(dict.fromkeys(sides, c.name))
        used_nodes.update(dict.fromkeys(nodes, c.name))
        ids = sorted(group)
        active.append(
            Selection(
                id=c.id,
                faces=ids,
                bodies=sorted({faces[i].body for i in ids}),
                side_count=len(sides),
                node_count=len(nodes),
                selection_sha256=_digest([ids, sorted(sides), sorted(nodes)]),
            )
        )
    return active


def validate_mesh(
    mesh_id: str, mesh: bytes, topology: bytes, settings: ConnectorSet
) -> list[Selection]:
    """便携包恢复与本机接口共用校验。调用方负责核验 STEP 和网格版本摘要。"""
    if mesh_id != settings.mesh_id:
        raise InvalidModel("连接器引用了其他网格版本。")
    try:
        return _validate(geom.inspect(mesh, topology), settings)
    except (LookupError, TypeError, ArithmeticError, RecursionError) as exc:
        raise InvalidModel("无法复核连接器引用的网格。") from exc


def _identity(summary: MeshSummary) -> dict[str, object]:
    return {
        k: getattr(summary, k)
        for k in ("mesh_id", "input_sha256", "mesh_sha256", "topology_sha256")
    }


def candidates(workspace: Path, mesh_id: str) -> dict[str, object]:
    summary, faces = geom.read(workspace, mesh_id)
    return _identity(summary) | {
        "faces": [
            {
                "id": f.id,
                "body": f.body,
                "kind": f.kind,
                "side_count": len(f.triangles),
                "node_count": len(f.nodes),
                "cylinder": f.cylinder,
            }
            for f in faces.values()
        ]
    }


def validate(workspace: Path, settings: ConnectorSet) -> dict[str, object]:
    summary, faces = geom.read(workspace, settings.mesh_id)
    active = _validate(faces, settings)
    values = settings.model_dump(exclude_none=True)
    effective = [
        item.model_dump(exclude_none=True, exclude={"display"})
        for item in settings.connectors
        if item.enabled
    ]
    digest = _digest(
        [_identity(summary), effective, [item.model_dump() for item in active]]
    )
    return _identity(summary) | {
        "connectors": values["connectors"],
        "active": active,
        "settings_sha256": digest,
        "solver_ready": False,
        "message": MESSAGE if active else "没有启用的连接器。",
    }
