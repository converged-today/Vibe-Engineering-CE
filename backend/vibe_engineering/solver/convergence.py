"""冻结工况的网格加密对比。所有原始值由本机作业重新提取。"""

import itertools
from math import dist
from typing import Annotated, Literal

from pydantic import Field, ValidationError, field_validator

from .contact_geometry import Digest, Strict
from .mechanics_jobs import Conflict, MechanicsQueue, Ticket
from .model_input import InvalidModel

type JobID = Annotated[str, Field(pattern=r"^job-[0-9a-f]{32}$")]


class Selection(Strict):
    job_ids: list[JobID] = Field(min_length=1, max_length=3)

    @field_validator("job_ids")
    @classmethod
    def _distinct(cls, ids: list[str]) -> list[str]:
        if len(ids) not in (1, 3) or len(set(ids)) != len(ids):
            raise ValueError("单次或三个不同的作业。")
        return ids


class _Metric(Strict):
    key: str
    value: float
    label: str = Field(min_length=1)
    unit: str


class _Reading(Strict):
    region: str = Field(min_length=1)
    metrics: list[_Metric] = Field(min_length=1)
    details: list[str] = Field(default_factory=list)


class _Archive(Strict):
    job: Ticket
    precision: _Reading
    source_sha256: Digest
    mesh_options: dict[str, object]
    mesh_size_mm: float = Field(gt=0)


# 研发判据，按同一指标、同一定义的连续两档检查，不能代替独立对算。
# 键对应单位、百分比上限。None 为只显示原值或另用绝对判据。
_LIMITS: dict[str, dict[str, tuple[str, float | None]]] = {
    "gap": {
        "local_pressure_mpa": ("MPa", 10),
        "max_pressure_mpa": ("MPa", 10),
        "contact_area_mm2": ("mm²", 5),
        "contact_force_n": ("N", 3),
        "first_closed_step": ("步", None),
    },
    "clamp": {
        "peak": ("mm", 5),
        "head_peak": ("mm", 5),
        "probe": ("mm", 5),
        "probe_x": ("mm", None),
        "probe_y": ("mm", None),
        "probe_z": ("mm", None),
        "axial": ("N", 1),
        "contact": ("N", 1),
        "area": ("mm²", 5),
        "balance": ("%", None),
    },
}
_ZERO = {"mm": 1e-9, "mm²": 1e-6, "N": 1e-4, "MPa": 1e-7, "步": 0, "%": 1e-9}


def _case(record: _Archive) -> dict[str, object]:
    """同一 STEP 同一网格器生成的 CAD 选区。忽略显示名，不忽略选面或刚度。"""
    job = record.job
    settings = job.model["settings"]
    if not isinstance(settings, dict) or not settings.get("confirmed"):
        raise Conflict("缺少已核对的冻结条件。")
    case = {
        k: v for k, v in settings.items() if k not in ("mesh_id", "candidate_sha256")
    }
    if job.kind == "clamp":
        case["connectors"] = [
            {
                k: v
                for k, v in c.items()
                if k not in ("mesh_id", "id", "name", "display")
            }
            for c in settings["connectors"]
            if c["enabled"]
        ]
    return {
        "source": record.source_sha256,
        "mesh": record.mesh_options,
        "kind": job.kind,
        "solver": job.solver_sha256,
        "settings": case,
        "region": record.precision.region,
        "scope": [
            (p["master_body"], p["slave_body"], p["master_face"], p["slave_face"])
            for p in job.model["pairs"]
            if isinstance(p, dict)
        ]
        if isinstance(job.model["pairs"], list)
        else [],
        "definitions": [(m.key, m.label, m.unit) for m in record.precision.metrics],
    }


def _read(queue: MechanicsQueue, job_id: str) -> _Archive:
    try:
        result = _Archive.model_validate(queue.precision(job_id))
    except ValidationError as exc:
        raise Conflict("缺少已核实的局部结果。") from exc
    job = result.job
    if (
        job.job_id != job_id
        or job.kind != queue.kind
        or job.status != "completed"
        or not job.run_id
    ):
        raise Conflict("精度数据与所选作业不一致。")
    limits = _LIMITS[job.kind]
    metrics = result.precision.metrics
    if len(metrics) != len(limits) or {m.key: m.unit for m in metrics} != {
        k: r[0] for k, r in limits.items()
    }:
        raise Conflict("精度指标不完整或单位不一致。")
    return result


def _diffs(values: list[float], unit: str) -> list[dict[str, float | None]]:
    out: list[dict[str, float | None]] = []
    for left, right in itertools.pairwise(values):
        delta = abs(left - right)
        percent = (
            None
            if abs(right) <= _ZERO[unit] or unit in ("步", "%")
            else 100 * delta / abs(right)
        )
        out.append({"absolute": delta, "percent": percent})
    return out


def _rows(data: list[_Archive]) -> list[dict[str, object]]:
    kind = data[0].job.kind
    rows: list[dict[str, object]] = []
    values = {
        m.key: [d.precision.metrics[i].value for d in data]
        for i, m in enumerate(data[0].precision.metrics)
    }
    for m in data[0].precision.metrics:
        series = values[m.key]
        diffs = _diffs(series, m.unit)
        limit = _LIMITS[kind][m.key][1]
        mode = "percent" if limit is not None else "info"
        passed: bool | None = None
        if m.key == "balance":
            mode, limit = "maximum", 0.1
            passed = all(0 <= x <= limit for x in series)
        elif m.key == "first_closed_step":
            mode, limit = "absolute", 0
            passed = all(x["absolute"] == 0 for x in diffs)
        elif (
            limit is not None and diffs and all(d["percent"] is not None for d in diffs)
        ):
            passed = all(
                d["percent"] is not None and d["percent"] <= limit for d in diffs
            )
        rows.append(
            {
                "key": m.key,
                "label": m.label,
                "unit": m.unit,
                "values": series,
                "differences": diffs,
                "mode": mode,
                "limit": limit,
                "passed": passed if diffs else None,
            }
        )
    if kind == "clamp" and len(data) > 1:
        xyz = list(
            zip(values["probe_x"], values["probe_y"], values["probe_z"], strict=True)
        )
        vector_diffs: list[dict[str, float | None]] = []
        for i, (a, b) in enumerate(itertools.pairwise(xyz)):
            delta = dist(a, b)
            ref = values["probe"][i + 1]
            vector_diffs.append(
                {
                    "absolute": delta,
                    "percent": 100 * delta / ref if ref > _ZERO["mm"] else None,
                }
            )
        valid = all(d["percent"] is not None for d in vector_diffs)
        rows.append(
            {
                "key": "vector_change",
                "label": "定点位移矢量差",
                "unit": "mm",
                "values": [],
                "differences": vector_diffs,
                "mode": "percent",
                "limit": 5,
                "passed": all(
                    d["percent"] is not None and d["percent"] <= 5 for d in vector_diffs
                )
                if valid
                else None,
            }
        )
    return rows


def compare(queue: MechanicsQueue, selection: Selection) -> dict[str, object]:
    """只读一档或比较完整三档。网格与区域身份由归档确定，顺序由手动尺寸确定。"""
    if queue.kind not in _LIMITS:
        raise LookupError
    data = sorted(
        (_read(queue, j) for j in selection.job_ids), key=lambda d: -d.mesh_size_mm
    )
    base = data[0]
    if any(_case(r) != _case(base) for r in data[1:]):
        raise InvalidModel(
            "请选择同源 STEP、相同网格设置、工况、接触面与测量区域的运行。"
        )
    runs = [
        {
            "job_id": d.job.job_id,
            "run_id": d.job.run_id,
            "ticket_id": d.job.ticket_id,
            "mesh_id": d.job.mesh_id,
            "input_sha256": d.job.input_sha256,
            "mesh_size_mm": d.mesh_size_mm,
            "elements": d.job.model["elements"],
            "nodes": d.job.model["nodes"],
            "details": d.precision.details,
            "penalty_n_mm3": d.job.model["penalty_n_mm3"],
        }
        for d in data
    ]
    for a, b in itertools.pairwise(data):
        coarse, fine = a.job.model["elements"], b.job.model["elements"]
        if (
            a.mesh_size_mm <= b.mesh_size_mm
            or not isinstance(coarse, int)
            or not isinstance(fine, int)
            or coarse >= fine
        ):
            raise InvalidModel("网格尺寸须逐档减小，实际单元数须逐档增加。")
    if len({d.job.model["mesh_sha256"] for d in data}) != len(data):
        raise InvalidModel("重复网格不能构成三档对比。")
    rows = _rows(data)
    status: Literal["single", "stable", "unstable", "indeterminate"] = "single"
    if len(data) == 3:
        checks = [row["passed"] for row in rows if row["mode"] != "info"]
        status = (
            "unstable"
            if False in checks
            else "indeterminate"
            if None in checks
            else "stable"
        )
    return {
        "kind": queue.kind,
        "source_sha256": base.source_sha256,
        "region": base.precision.region,
        "mesh_options": base.mesh_options,
        "runs": runs,
        "rows": rows,
        "status": status,
    }
