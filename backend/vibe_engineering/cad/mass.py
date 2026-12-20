"""只按装配清单选定的已发布 CAD 修订重评设计质量。"""

import json
from decimal import Decimal, localcontext
from hashlib import sha256
from typing import Annotated, Literal, Self

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StrictBool,
    field_validator,
    model_validator,
)


def _exact(value: object) -> object:
    if type(value) not in (str, int, Decimal):
        raise ValueError("请使用十进制字符串或精确数值")
    return value


type Key = Annotated[str, Field(min_length=1, max_length=128)]
type Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
type Quantity = Annotated[
    Decimal,
    Field(gt=0, max_digits=32, decimal_places=18, allow_inf_nan=False),
    BeforeValidator(_exact),
]
type Verdict = Literal["passed", "failed", "incomplete"]


class _Record(BaseModel):
    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
        str_strip_whitespace=True,
        revalidate_instances="always",
    )


class PublishedMass(_Record):
    """单个已发布 CAD 零件。保留发布来源分支，数量由装配位置决定。"""

    source: Literal["cad"]
    status: Literal["published"]
    synthetic: StrictBool
    project_id: Key
    source_branch: Key
    part_id: Key
    design_revision: Key
    geometry_revision: Key
    native_sha256: Digest
    step_sha256: Digest
    material_id: Key
    material_revision: Key
    volume: Quantity
    volume_unit: Literal["mm3"]
    density: Quantity
    density_unit: Literal["kg/m3"]
    mass: Quantity
    mass_unit: Literal["kg"]

    @model_validator(mode="after")
    def check_mass(self) -> Self:
        with localcontext() as ctx:
            ctx.prec = 80
            if self.volume * self.density * Decimal("1e-9") != self.mass:
                raise ValueError("CAD 质量与体积、设计材料密度不符")
        return self

    @property
    def digest(self) -> str:
        """稳定绑定发布引用、双文件摘要和未舍入的材料、质量属性。"""
        body = self.model_dump(mode="json")
        with localcontext() as ctx:
            ctx.prec = 80
            for key in ("volume", "density", "mass"):
                body[key] = format(getattr(self, key).normalize(), "f")
        payload = json.dumps(
            body, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        return sha256(payload.encode("utf-8")).hexdigest()


class Position(_Record):
    position: Key
    part_id: Key
    design_revision: Key
    evidence_sha256: Digest | None = None
    limit_kg: Quantity | None = None

    @field_validator("position")
    @classmethod
    def stable_path(cls, value: str) -> str:
        if "\\" in value or any(
            not s or s != s.strip() or s in (".", "..") for s in value.split("/")
        ):
            raise ValueError("装配位置须为稳定的斜线分隔路径")
        return value


class AssemblyBudget(_Record):
    project_id: Key
    branch: Key
    synthetic: StrictBool
    limit_kg: Quantity
    required_positions: tuple[Position, ...] = Field(min_length=1)
    evidence: tuple[PublishedMass, ...] = ()


class MassLine(Position):
    evidence: PublishedMass | None
    margin_kg: Decimal | None
    verdict: Verdict | None


class BudgetSummary(_Record):
    project_id: Key
    branch: Key
    synthetic: StrictBool
    limit_kg: Decimal
    lines: tuple[MassLine, ...]
    missing_positions: tuple[str, ...]
    subtotal_kg: Decimal
    total_kg: Decimal | None
    margin_kg: Decimal | None
    verdict: Verdict
    reason: str


def _index(budget: AssemblyBudget) -> dict[tuple[str, str], PublishedMass]:
    releases: dict[tuple[str, str], PublishedMass] = {}
    densities: dict[tuple[str, str], Decimal] = {}
    geometry: dict[tuple[str, str], tuple[str, str, Decimal]] = {}
    volumes: dict[str, Decimal] = {}
    for item in budget.evidence:
        if item.project_id != budget.project_id or item.synthetic != budget.synthetic:
            raise ValueError("设计预算不得混用工程或混用合成与正式质量来源")
        key = item.part_id, item.design_revision
        if releases.setdefault(key, item) != item:
            raise ValueError(f"{item.part_id} 同一发布修订存在冲突的质量来源")
        material = item.material_id, item.material_revision
        if densities.setdefault(material, item.density) != item.density:
            raise ValueError(f"{item.material_id} 同一材料修订的密度冲突")
        shape = item.part_id, item.geometry_revision
        refs = item.native_sha256, item.step_sha256, item.volume
        if geometry.setdefault(shape, refs) != refs:
            raise ValueError(f"{item.part_id} 同一几何修订的文件摘要或体积冲突")
        if volumes.setdefault(item.step_sha256, item.volume) != item.volume:
            raise ValueError(f"{item.part_id} 同一 STEP 摘要对应的体积冲突")
    return releases


def _verdict(margin: Decimal) -> Verdict:
    return "passed" if margin >= 0 else "failed"


def summarize_budget(budget: AssemblyBudget) -> BudgetSummary:
    """重复引用同一位置只计一次。缺项时只有小计，不产生正式总重和余量。"""
    budget = AssemblyBudget.model_validate(budget)
    releases = _index(budget)
    positions: dict[str, Position] = {}
    for ref in budget.required_positions:
        if positions.setdefault(ref.position, ref) != ref:
            raise ValueError(f"装配位置 {ref.position} 存在冲突的修订、摘要或上限")

    lines = []
    missing = []
    subtotal = Decimal(0)
    with localcontext() as ctx:
        ctx.prec = 80
        for position, ref in positions.items():
            item = releases.get((ref.part_id, ref.design_revision))
            margin = None
            verdict: Verdict | None = None
            if item is None or ref.evidence_sha256 is None:
                item = None
                missing.append(position)
                verdict = "incomplete"
            else:
                if ref.evidence_sha256 != item.digest:
                    raise ValueError(
                        f"装配位置 {position} 与选用的 CAD 质量证据摘要不符"
                    )
                subtotal += item.mass
                if ref.limit_kg is not None:
                    margin = ref.limit_kg - item.mass
                    verdict = _verdict(margin)
            lines.append(
                MassLine(
                    **ref.model_dump(), evidence=item, margin_kg=margin, verdict=verdict
                )
            )
        remaining = budget.limit_kg - subtotal if not missing else None
    return BudgetSummary(
        project_id=budget.project_id,
        branch=budget.branch,
        synthetic=budget.synthetic,
        limit_kg=budget.limit_kg,
        lines=tuple(lines),
        missing_positions=tuple(missing),
        subtotal_kg=subtotal,
        total_kg=None if missing else subtotal,
        margin_kg=remaining,
        verdict="incomplete" if remaining is None else _verdict(remaining),
        reason=(
            "汇总不完整，缺少必需位置的已发布 CAD 质量证据"
            if remaining is None
            else "总成质量达标"
            if remaining >= 0
            else "总成质量超限"
        ),
    )
