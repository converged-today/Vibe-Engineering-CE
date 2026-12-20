"""只读核对公开提案的冻结输入、复核回执及指定运行。无需启动外部工具。"""

import json
import math
import re
from collections.abc import Callable
from decimal import Decimal
from hashlib import sha256
from os.path import abspath
from pathlib import Path
from typing import Any

from .release import read_release

type Record = dict[str, Any]
type Hashes = dict[str, str]
type FourCheck = Callable[[Record, Record, Record, dict[str, bytes]], set[str]]

_STATES = [
    "draft",
    "prepared",
    "pending_review",
    "confirmed",
    "queued",
    "running",
    "succeeded",
]
_END = {"prepared": 3, "confirmed": 4, "completed": 7}
_CHECKS = ["units", "materials", "loads", "constraints", "mesh_quality", "conversion"]
_SOURCE = ("geometry.json", "R05.step", "mesh.json", "R05.inp")
_RAW = ("model.inp", "model.dat", "model.frd", "ccx.log")
_SAFE_LINE = re.compile(
    r"STEP +[0-9]+|Frequency analysis was selected|Job finished|"
    r"Total CalculiX Time: +[0-9.]+|Calculating the eigenvalues and the eigenmodes|"
    r"U\^T\*M\*U=[0-9.]+ for eigenmode [1-6]"
)


def _check(ok: object, message: str) -> None:
    if not ok:
        raise ValueError(message)


def _read(path: Path) -> bytes:
    _check(
        path.resolve(strict=True) == path
        and path.is_file()
        and path.stat().st_nlink == 1,
        "证据文件已重定向或并非独立文件",
    )
    return path.read_bytes()


def _blob(path: Path, hashes: Hashes, name: str | None = None) -> bytes:
    raw = _read(path)
    hashes[name or path.name] = sha256(raw).hexdigest()
    return raw


def _unique(pairs: list[tuple[str, Any]]) -> Record:
    result = dict(pairs)
    _check(len(result) == len(pairs), "证据记录含重复字段")
    return result


def _record(payload: bytes) -> Record:
    data = json.loads(payload, object_pairs_hook=_unique)
    if not isinstance(data, dict):
        raise TypeError("证据记录格式不符")
    return data


def _eight_release(review: Path, state: Record) -> Record:
    folder = review.parents[2]
    _check(
        re.fullmatch(r"[a-f0-9]{16}", state["attempt"])
        and re.fullmatch(r"P[0-9]{4,8}", folder.name)
        and review.resolve(strict=True) == review
        and review == folder / "jobs" / state["attempt"] / "review"
        and folder.name == state["id"]
        and state["adopted"] is True,
        "提案或作业目录不符",
    )
    return read_release(folder, state["release"]["id"])


def _input(
    review: Path, state: Record, hashes: Hashes, four: FourCheck | None
) -> Record:
    design = _eight_release(review, state) if four is None else None
    doc = _record(_blob(review / "review.json", hashes))
    audit = _record(_blob(review.parent / "audit.json", hashes))
    precheck = _record(_blob(review / "precheck.json", hashes))
    files = {name: _blob(review / "source" / name, hashes) for name in _SOURCE}
    lines = files["R05.inp"].splitlines()
    marker = b"** geometry.json " + hashes["geometry.json"].encode()
    _check(lines.count(marker) == 1, "输入未引用本次几何清单")
    lines.remove(marker)
    _check(
        sha256(b"\n".join(lines)).hexdigest() == audit["physical_digest"],
        "有效求解输入已变化",
    )
    source = {name: hashes[name] for name in _SOURCE}
    mesh, target = doc["mesh"], doc["target"]
    job_id = target["job_id"]
    _check(
        re.fullmatch("J[0-9]{8}-[0-9]{3,}", job_id)
        and target["version"] == precheck["entry"] == "work/v001/R05.inp"
        and doc["submission_path"] == f"jobs/{job_id}/work/v001/.submission/model.inp"
        and target["submission"]["files"] == {"model.inp": hashes["R05.inp"]}
        and target["submission"]["sources"] == {"R05.inp": hashes["R05.inp"]}
        and hashes["precheck.json"] == doc["precheck_sha256"]
        and source == doc["source_sha256"] == audit["source_sha256"]
        and hashes["review.json"] == audit["review_sha256"],
        "复核摘要、任务或冻结输入不符",
    )
    _check(
        doc["revision"] == "R05" and doc["required_checklist"] == _CHECKS,
        "修订或复核项不符",
    )
    if four is None:
        _check(
            design is not None
            and design == state["release"]
            and design["revision"] == "R05"
            and doc.get("condition", "eight")
            == audit.get("condition", "eight")
            == "eight"
            and design["step_sha256"] == hashes["R05.step"]
            and design["geometry_sha256"] == hashes["geometry.json"]
            and design["design_mass_kg"] == doc["design_mass_kg"]
            and design["material"] == {"name": "示例铝", **doc["material"]},
            "八孔工况、预检材料或几何与发布件不符",
        )
        selected = {f"H0{i}" for i in range(1, 9)}
    else:
        selected = four(doc, audit, precheck, files)
    walls, quality = audit["constraints"], audit["mesh_quality"]
    _check(
        walls.keys() == mesh["holes"].keys() == selected
        and all(
            w["corners"] > 0
            and w["midpoints"] > 0
            and w["corners"] + w["midpoints"] == mesh["holes"][k]["node_count"]
            for k, w in walls.items()
        )
        and quality == mesh["quality"]
        and audit["materials"] == doc["material"]
        and audit["units"] == doc["units"] == "mm-N-MPa"
        and audit["loads"] == doc["loads"]
        and audit["conversion"]
        == {"submitted": target["submission"]["files"], "request": doc["request"]},
        "技术核验与孔位覆盖、材料、单位或输出请求不符",
    )
    expected = {
        **{
            k: doc[k]
            for k in (
                "revision",
                "design_mass_kg",
                "material",
                "units",
                "loads",
                "constraints",
                "request",
            )
        },
        "sha256": hashes["review.json"],
        "step_sha256": hashes["R05.step"],
        "inp_sha256": hashes["R05.inp"],
        "mesh_sha256": hashes["mesh.json"],
        "geometry_sha256": hashes["geometry.json"],
        "checklist": _CHECKS,
        "nodes": mesh["nodes"],
        "elements": mesh["elements"],
        "fixed_nodes": sum(w["node_count"] for w in mesh["holes"].values()),
        "midpoints": sum(w["midpoints"] for w in walls.values()),
        "min_sicn": quality["minSICN"],
        "min_det_jac": quality["minDetJac"],
        "mesh_volume_delta_percent": audit["mesh_volume_delta_percent"],
    }
    _check(state["review"] == expected, "提案预检摘要与冻结输入不符")
    return doc


def _frequencies(result: Record, saved: Record, raw: Record, dat: bytes) -> None:
    # 只解析 DAT 特征值表中的 cycles/time 列，避免读到后面的参与系数。
    table = (
        dat.decode("ascii")
        .split("(CYCLES/TIME", 1)[1]
        .split("P A R T I C I P A T I O N", 1)[0]
    )
    rows = [line.split() for line in table.splitlines()[1:] if line.strip()]
    metrics = result["metrics"]["frequencies"]
    _check(len(rows) == len(metrics) == 6, "六阶结果缺失")
    for i, (row, metric, field, value, hz) in enumerate(
        zip(
            rows,
            metrics,
            result["fields"],
            saved["frequencies_hz"],
            raw["dat_hz"],
            strict=True,
        ),
        1,
    ):
        _check(
            len(row) == 5
            and row[0] == str(i)
            and row[3] == field["dat_hz"] == hz
            and field["mode"] == i
            and field["field"] == f"MODE_{i}"
            and field["covered_nodes"] == saved["nodes"]
            and type(value) in (int, float)
            and math.isfinite(value)
            and value >= 0
            and metric["unit"] == "Hz"
            and metric["value"] == value
            and Decimal(hz) == Decimal(str(value)),
            f"第 {i} 阶频率或场记录不符",
        )


def _completed(
    review: Path,
    state: Record,
    doc: Record,
    job: Path,
    events: list[Record],
    hashes: Hashes,
    signoff: Record,
) -> Record:
    target, saved = doc["target"], state["result"]
    run = saved["run_id"]
    _check(
        re.fullmatch("R[A-Za-z0-9_-]+", run)
        and all(
            saved[k] == state["review"][k] for k in ("revision", "nodes", "elements")
        ),
        "结果修订、运行号或网格不符",
    )
    receipt = _record(_blob(review / "ticket.json", hashes))
    ticket = receipt["ticket"]
    ticket_id = ticket["ticket_id"]
    _check(
        re.fullmatch(r"Q[0-9]+-" + job.name, ticket_id)
        and ticket["job_id"] == job.name
        and ticket["run_id"] == run
        and ticket["state"] == "completed"
        and ticket["solver"] == "calculix"
        and receipt["job_status"] == "succeeded"
        and receipt["run"] == {"job_id": job.name, "run_id": run, "solver": "calculix"}
        and ticket["idempotency_key"] == hashes["review.json"]
        and all(ticket[k] == target[k] for k in ("version", "fingerprint")),
        "提交票据未绑定本次任务、运行或冻结输入",
    )
    queued, started, finished = [e["details"] for e in events[-3:]]
    queue = review / "jobs/queue/tickets" / (ticket_id + ".json")
    _check(
        _record(_blob(queue, hashes, "queue_ticket.json")) == ticket
        and queued["ticket_id"] == started["ticket_id"] == ticket_id
        and started["run_id"] == finished["run_id"] == run
        and started["submission"] == target["submission"]
        and finished["status"] == receipt["status"],
        "排队、启动或结束记录不符",
    )
    result = _record(_blob(review / "result.json", hashes))
    raw = _record(_blob(review / "raw.json", hashes))
    metrics = _record(_blob(job / "results/metrics.json", hashes))
    vtu = metrics["vtu"]
    _check(
        re.fullmatch(r"[0-9a-f]{24}\.vtu", vtu)
        and result["job_id"] == metrics["job_id"] == job.name
        and result["run_id"] == metrics["run_id"] == raw["run_id"] == run
        and result["input"] == doc
        and result["review_sha256"] == hashes["review.json"]
        and result["ticket_id"] == ticket_id
        and result["metrics"] == metrics["metrics"]
        and result["signoff"] == signoff
        and metrics["field_sources"]["modes"] == [1, 2, 3, 4, 5, 6],
        "结果与运行、票据、复核记录或六阶场不符",
    )
    # 只用校验过的标识和固定文件名定位，绝不按结果清单里的路径读取文件。
    _blob(job / "results" / vtu, hashes, "model.vtu")
    ccx = job / "run" / run / "ccx"
    _blob(ccx.parent / "R05.inp", hashes, "run.inp")
    files = {name: _blob(ccx / name, hashes) for name in _RAW}
    expected = {
        **{f"run/{run}/ccx/{name}": hashes[name] for name in _RAW},
        "log.jsonl": hashes["log.jsonl"],
        "review/confirm-001.json": hashes["confirm-001.json"],
        "results/metrics.json": hashes["metrics.json"],
        "results/" + vtu: hashes["model.vtu"],
    }
    _check(
        result["sha256"] == expected
        and raw["sha256"] == {name: hashes[name] for name in _RAW}
        and hashes["model.inp"] == hashes["run.inp"] == hashes["R05.inp"]
        and hashes["model.vtu"].startswith(vtu[:-4]),
        "求解输入、日志或结果文件摘要不符",
    )
    _frequencies(result, saved, raw, files["model.dat"])
    lines = files["ccx.log"].decode("ascii", "replace").splitlines()
    safe = [
        line.strip()
        for line in lines
        if len(line) <= 100 and _SAFE_LINE.fullmatch(line.strip())
    ]
    return {
        "ticket_id": ticket_id,
        "run_id": run,
        "log_tail": "\n".join(safe[-12:])[-1000:],
    }


def _verify(review: Path, state: Record, four: FourCheck | None) -> Record:
    hashes: Hashes = {}
    phase = state["phase"]
    _check(phase in _END, "当前阶段没有可核对的输入")
    doc = _input(review, state, hashes, four)
    target = doc["target"]
    job = review / "jobs" / target["job_id"]
    for file in (
        "input/R05.inp",
        "work/v001/R05.inp",
        "work/v001/.submission/model.inp",
    ):
        _check(
            sha256(_read(job / file)).hexdigest() == hashes["R05.inp"], "提交输入已变化"
        )
    info = _record(_blob(job / "job.json", hashes))
    events = [_record(line) for line in _blob(job / "log.jsonl", hashes).splitlines()]
    events = [e for e in events if e["new_state"] != e["previous_state"]]
    sequence = _STATES[: _END[phase]]
    _check(
        info["id"] == job.name
        and info.get("name", "R05-eight") == ("R05-four" if four else "R05-eight")
        and info["status"] == sequence[-1]
        and [e["new_state"] for e in events] == sequence
        and [e["previous_state"] for e in events] == [None, *sequence[:-1]]
        and all(e["input_fingerprint"] == target["fingerprint"] for e in events[2:]),
        "任务状态或输入指纹与审计日志不符",
    )
    trace = {
        "job_id": job.name,
        "ticket_id": None,
        "run_id": None,
        "simulated": False,
        "log_tail": "",
        "hashes": hashes,
    }
    if phase == "prepared":
        _check(
            state["reviewer"] is None and state["result"] is None,
            "预检阶段已有复核或结果",
        )
        return trace
    receipt = _record(_blob(review / "confirmation.json", hashes))
    signed = _record(_blob(job / "review/confirm-001.json", hashes))
    reviewer = signed["reviewer"]
    _check(
        receipt == {"review_sha256": hashes["review.json"], "confirmation": signed}
        and signed["targets"] == [target]
        and all(signed["checklist"][k] is True for k in _CHECKS)
        and isinstance(reviewer, str)
        and reviewer.strip()
        and reviewer == state["reviewer"]
        and events[3]["tool"] == "confirm_review"
        and events[3]["details"]["sha256"] == hashes["confirm-001.json"],
        "复核人、签署目标或清单不符",
    )
    trace["simulated"] = reviewer.startswith("PYTEST-SIMULATION-ONLY")
    if phase == "completed":
        trace.update(_completed(review, state, doc, job, events, hashes, receipt))
    else:
        _check(state["result"] is None, "未完成阶段已有运行结果")
    return trace


def _verify_condition(review: Path, state: Record, four: FourCheck | None) -> Record:
    try:
        return _verify(Path(abspath(review)), state, four)
    except (
        OSError,
        TypeError,
        KeyError,
        IndexError,
        ArithmeticError,
        RuntimeError,
        AttributeError,
    ) as exc:
        raise ValueError("提案证据缺失或格式无效") from exc


def verify(review: Path, state: Record) -> Record:
    return _verify_condition(review, state, None)
