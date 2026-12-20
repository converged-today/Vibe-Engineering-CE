"""仅构造双块无摩擦法向压紧。未开放用户 INP 的接触卡片。"""

import math
from collections import defaultdict
from hashlib import sha256
from typing import Literal

from pydantic import Field

from .contact_geometry import Candidate, Digest, Pair, Stack
from .model_input import Deck, InvalidModel, _fmt


class Conditions(Pair):
    confirmed: bool
    guide: Literal["xmin-ymin"]
    young_mpa: float = Field(ge=100, le=1e6)
    poisson: float = Field(ge=0, le=0.45)
    force_n: float = Field(gt=0)


class Frozen(Candidate, Conditions):
    model_id: str = Field(pattern="^contact-[a-f0-9]{64}$")
    input_sha256: Digest
    nodes: int
    elements: int
    constrained_dofs: int
    penalty_n_mm3: float


def _confirm(stack: Stack, settings: Conditions) -> None:
    candidate = stack.candidate
    if not settings.confirmed:
        raise InvalidModel("先核对并确认接触对、两体材料、侧向导向、支承和载荷。")
    if (
        settings.mesh_id != candidate.mesh_id
        or settings.candidate_sha256 != candidate.candidate_sha256
    ):
        raise InvalidModel("网格或拓扑已更改，须重新检测并确认。")
    master, slave = settings.master_face, settings.slave_face
    support, load = settings.support_face, settings.load_face
    for face in (master, slave, support, load):
        if face not in stack.regions:
            raise InvalidModel(f"未知面 {face}，请检查网格版本。")
    if master == slave:
        raise InvalidModel(f"接触主从面 {master} 重复。")
    if (master, slave) != (candidate.master_face, candidate.slave_face):
        raise InvalidModel(
            f"面 {master} 与面 {slave} 不符合已检测的主从顺序或接触区域。"
        )
    if support != candidate.support_face or load != candidate.load_face:
        raise InvalidModel(
            f"支承面 {support} 或载荷面 {load} 冲突，须分别为下块底面、上块顶面。"
        )
    if (
        not 1e-7
        <= settings.force_n / (candidate.area_mm2 * settings.young_mpa)
        <= 0.001
    ):
        raise InvalidModel("压紧力超出小变形工况范围，须满足 1e-7 ≤ F/(A E) ≤ 0.001。")


def build(stack: Stack, settings: Conditions) -> tuple[Frozen, Deck]:
    _confirm(stack, settings)
    c = stack.candidate
    # Ux=0、Uy=0 分别只施加在两体的 Xmin、Ymin 侧面，允许泊松横向膨胀。
    fixed = {
        (n, d)
        for d, faces in enumerate(
            (c.guide_x_faces, c.guide_y_faces, [c.support_face]), 1
        )
        for face in faces
        for n in stack.regions[face].nodes
    }
    # 均匀面力在一次三角面上对三个角点的等效结点力各占 1/3。
    top = stack.regions[c.load_face]
    loads: dict[tuple[int, int], float] = defaultdict(float)
    for side, tri in top.triangles.items():
        for n in tri:
            loads[n, 3] -= settings.force_n * top.areas[side] / (3 * c.area_mm2)
    if fixed.intersection(loads) or not math.isclose(
        -math.fsum(loads.values()), settings.force_n, rel_tol=1e-9
    ):
        raise InvalidModel("顶面载荷与约束冲突或合力不一致。")
    # 法向罚刚度取单块单位面积轴向刚度的 100 倍。界面允许分离，无切向摩擦。
    penalty = float(_fmt(100 * settings.young_mpa / stack.height))
    lines = ["*HEADING", "VE personal solid - frictionless stack", "*NODE,NSET=ALL"]
    lines.extend(
        f"{i}," + ",".join(map(_fmt, p)) for i, p in enumerate(stack.points, 1)
    )
    lines.append("*ELEMENT,TYPE=C3D4,ELSET=SOLID")
    lines.extend(
        f"{i}," + ",".join(map(str, cell)) for i, (_, cell) in enumerate(stack.cells, 1)
    )
    lines.extend(
        [
            "*MATERIAL,NAME=ISO",
            "*ELASTIC",
            f"{_fmt(settings.young_mpa)},{_fmt(settings.poisson)}",
            "*SOLID SECTION,ELSET=SOLID,MATERIAL=ISO",
        ]
    )
    for face, name in ((c.master_face, "BASE"), (c.slave_face, "SLAB")):
        lines.append(f"*SURFACE,TYPE=ELEMENT,NAME={name}")
        lines.extend(f"{e},S{s}" for e, s in stack.regions[face].triangles)
    lines.extend(
        [
            "*SURFACE INTERACTION,NAME=LAW",
            "*SURFACE BEHAVIOR,PRESSURE-OVERCLOSURE=LINEAR",
            _fmt(penalty),
            "*CONTACT PAIR,INTERACTION=LAW,TYPE=SURFACE TO SURFACE",
            "SLAB,BASE",
            "*BOUNDARY",
        ]
    )
    lines.extend(f"{n},{d},{d}" for n, d in sorted(fixed))
    lines.extend(["*STEP", "*STATIC", "1.,1.,1.E-5,1.", "*CLOAD"])
    lines.extend(f"{n},3,{_fmt(f)}" for (n, _), f in sorted(loads.items()))
    lines.extend(
        [
            "*NODE PRINT,NSET=ALL",
            "U,RF",
            "*NODE FILE",
            "U",
            "*CONTACT PRINT,SLAVE=SLAB,MASTER=BASE",
            "CSTR,CDIS,CF",
            "*END STEP",
            "",
        ]
    )
    data = "\n".join(lines).encode("ascii")
    deck = Deck(data, "static", 0, stack.points, stack.cells, fixed, dict(loads))
    model_id = (
        "contact-" + sha256(settings.model_dump_json().encode() + data).hexdigest()
    )
    record = Frozen(
        **(c.model_dump() | settings.model_dump()),
        model_id=model_id,
        input_sha256=sha256(data).hexdigest(),
        nodes=len(stack.points),
        elements=len(stack.cells),
        constrained_dofs=len(fixed),
        penalty_n_mm3=penalty,
    )
    return record, deck
