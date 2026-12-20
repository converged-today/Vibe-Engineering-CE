"""只在临时目录构造微型提案，既不签署也不运行外部工具。"""

import json
from collections.abc import Iterator
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest.mock import Mock

import pytest
from vibe_engineering.cad import trace

type Record = dict[str, Any]
type Sample = tuple[Path, Record]
JOB, RUN = "J20261219-001", "R_sample"
TICKET = "Q000001-" + JOB
CHECKS = ["units", "materials", "loads", "constraints", "mesh_quality", "conversion"]
VTU = sha256(b"VTU").hexdigest()[:24] + ".vtu"


def write(path: Path, value: object) -> str:
    data = value if isinstance(value, bytes) else json.dumps(value).encode()
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_bytes(data)
    return sha256(data).hexdigest()


@pytest.fixture
def short_root() -> Iterator[Path]:
    # Windows 受限环境的 pytest 默认测试目录较长，需留出真实的提交目录层级。
    with TemporaryDirectory(prefix="t") as folder:
        yield Path(folder).resolve()


@pytest.fixture
def sample(
    short_root: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> Sample:
    phase = getattr(request, "param", "completed")
    attempt = "a" * 16
    review = short_root / "P0001" / "jobs" / attempt / "review"
    job, source = review / "jobs" / JOB, review / "source"
    geometry = write(source / "geometry.json", {})
    inp = b"** geometry.json " + geometry.encode() + b"\n*Step\n"
    hashes = {
        "geometry.json": geometry,
        "R05.step": write(source / "R05.step", b"STEP"),
        "mesh.json": write(source / "mesh.json", {}),
        "R05.inp": write(source / "R05.inp", inp),
    }
    for name in (
        "input/R05.inp",
        "work/v001/R05.inp",
        "work/v001/.submission/model.inp",
    ):
        write(job / name, inp)
    material = {"rho_kg_m3": 2700}
    design = {
        "id": "release",
        "revision": "R05",
        "geometry_sha256": geometry,
        "step_sha256": hashes["R05.step"],
        "design_mass_kg": 0.18,
        "material": {"name": "示例铝", **material},
    }
    monkeypatch.setattr(trace, "read_release", Mock(return_value=deepcopy(design)))
    version = "work/v001/R05.inp"
    submitted = {"model.inp": hashes["R05.inp"]}
    target = {
        "job_id": JOB,
        "fingerprint": "a" * 64,
        "version": version,
        "submission": {"files": submitted, "sources": {"R05.inp": hashes["R05.inp"]}},
    }
    counts = {"nodes": 100, "elements": 22}
    walls = {f"H0{i}": {"corners": 3, "midpoints": 3} for i in range(1, 9)}
    quality = {"minSICN": 0.15, "minDetJac": 4.0}
    settings = {
        "revision": "R05",
        "units": "mm-N-MPa",
        "design_mass_kg": 0.18,
        "material": material,
        "loads": "none",
        "constraints": "eight",
        "request": "six modes",
    }
    doc = {
        **settings,
        "source_sha256": hashes,
        "required_checklist": CHECKS,
        "target": target,
        "submission_path": f"jobs/{JOB}/work/v001/.submission/model.inp",
        "precheck_sha256": write(review / "precheck.json", {"entry": version}),
        "mesh": {
            **counts,
            "quality": quality,
            "holes": {k: {"node_count": 6} for k in walls},
        },
    }
    digest = write(review / "review.json", doc)
    write(
        review.parent / "audit.json",
        {
            "review_sha256": digest,
            "source_sha256": hashes,
            "constraints": walls,
            "physical_digest": sha256(b"*Step").hexdigest(),
            "mesh_quality": quality,
            "mesh_volume_delta_percent": 0.2,
            "materials": material,
            "units": "mm-N-MPa",
            "loads": "none",
            "conversion": {"submitted": submitted, "request": "six modes"},
        },
    )
    state: Record = {
        "phase": phase,
        "attempt": attempt,
        "id": "P0001",
        "release": design,
        "adopted": True,
        "reviewer": None,
        "result": None,
        "review": {
            **settings,
            **counts,
            "sha256": digest,
            "geometry_sha256": geometry,
            "step_sha256": hashes["R05.step"],
            "mesh_sha256": hashes["mesh.json"],
            "inp_sha256": hashes["R05.inp"],
            "checklist": CHECKS,
            "fixed_nodes": 48,
            "midpoints": 24,
            "min_sicn": 0.15,
            "min_det_jac": 4.0,
            "mesh_volume_delta_percent": 0.2,
        },
    }
    actions = [
        "draft",
        "prepared",
        "pending_review",
        "confirmed",
        "queued",
        "running",
        "succeeded",
    ]
    size = {"prepared": 3, "confirmed": 4, "completed": 7}[phase]
    events: list[Record] = [
        {
            "new_state": step,
            "previous_state": actions[i - 1] if i else None,
            "input_fingerprint": target["fingerprint"],
        }
        for i, step in enumerate(actions[:size])
    ]
    write(job / "job.json", {"id": JOB, "status": actions[size - 1]})
    if phase != "prepared":
        state["reviewer"] = "PYTEST-SIMULATION-ONLY"
        signed = {
            "targets": [target],
            "reviewer": state["reviewer"],
            "checklist": dict.fromkeys(CHECKS, True),
        }
        signoff = {"review_sha256": digest, "confirmation": signed}
        write(review / "confirmation.json", signoff)
        confirm_sha = write(job / "review/confirm-001.json", signed)
        events[3].update(tool="confirm_review", details={"sha256": confirm_sha})
    if phase == "completed":
        events[4]["details"] = {"ticket_id": TICKET}
        events[5]["details"] = {
            "ticket_id": TICKET,
            "run_id": RUN,
            "submission": target["submission"],
        }
        events[6]["details"] = {"run_id": RUN, "status": {"state": "succeeded"}}
    log_sha = write(
        job / "log.jsonl", b"\n".join(json.dumps(e).encode() for e in events)
    )
    if phase != "completed":
        return review, state
    run = {"job_id": JOB, "run_id": RUN, "solver": "calculix"}
    ticket = {
        **run,
        "ticket_id": TICKET,
        "state": "completed",
        "idempotency_key": digest,
        "fingerprint": target["fingerprint"],
        "version": version,
    }
    write(review / "jobs/queue/tickets" / (TICKET + ".json"), ticket)
    write(
        review / "ticket.json",
        {
            "ticket": ticket,
            "job_status": "succeeded",
            "run": run,
            "status": {"state": "succeeded"},
        },
    )
    ccx = job / "run" / RUN / "ccx"
    write(ccx.parent / "R05.inp", inp)
    modes = list(range(1, 7))
    dat = [f"{i}.00E+02" for i in modes]
    table = "(CYCLES/TIME\n" + "".join(f"{i} 1 2 {dat[i - 1]} 0\n" for i in modes)
    raw = {
        "model.dat": write(ccx / "model.dat", table.encode()),
        "model.inp": write(ccx / "model.inp", inp),
        "model.frd": write(ccx / "model.frd", b"FRD"),
        "ccx.log": write(
            ccx / "ccx.log",
            b"secret C:/private/path\nJob finished\nTotal CalculiX Time: 1.25\n",
        ),
    }
    write(review / "raw.json", {"run_id": RUN, "dat_hz": dat, "sha256": raw})
    hz = [i * 100.0 for i in modes]
    metrics = {"frequencies": [{"value": v, "unit": "Hz"} for v in hz]}
    metric_sha = write(
        job / "results/metrics.json",
        {
            **run,
            "metrics": metrics,
            "field_sources": {"modes": modes},
            "vtu": VTU,
        },
    )
    write(
        review / "result.json",
        {
            **run,
            "ticket_id": TICKET,
            "input": doc,
            "review_sha256": digest,
            "signoff": signoff,
            "metrics": metrics,
            "fields": [
                {
                    "mode": i,
                    "dat_hz": dat[i - 1],
                    "field": f"MODE_{i}",
                    "covered_nodes": 100,
                }
                for i in modes
            ],
            "sha256": {
                **{f"run/{RUN}/ccx/{k}": v for k, v in raw.items()},
                "results/" + VTU: write(job / "results" / VTU, b"VTU"),
                "results/metrics.json": metric_sha,
                "review/confirm-001.json": confirm_sha,
                "log.jsonl": log_sha,
            },
        },
    )
    state["result"] = {**counts, "revision": "R05", "run_id": RUN, "frequencies_hz": hz}
    return review, state


@pytest.mark.parametrize(
    "sample", ["prepared", "confirmed", "completed"], indirect=True
)
def test_read_only_phase_and_safe_log(sample: Sample) -> None:
    review, state = sample

    def files() -> dict[Path, bytes]:
        return {p: p.read_bytes() for p in review.parent.rglob("*") if p.is_file()}

    before = files()
    result = trace.verify(review, state)
    assert files() == before
    assert result["job_id"] == JOB
    assert result["simulated"] is (state["phase"] != "prepared")
    if state["phase"] == "completed":
        assert result["run_id"] == RUN and result["ticket_id"] == TICKET
        assert result["log_tail"] == "Job finished\nTotal CalculiX Time: 1.25"
        assert result["hashes"]["model.vtu"] == sha256(b"VTU").hexdigest()
    else:
        assert result["run_id"] is result["ticket_id"] is None
        assert result["log_tail"] == ""


@pytest.mark.parametrize(
    "name",
    [
        "input/R05.inp",
        "work/v001/.submission/model.inp",
        "review/confirm-001.json",
        "results/" + VTU,
        "log.jsonl",
        *(
            f"run/{RUN}/ccx/{k}"
            for k in ("model.dat", "model.frd", "ccx.log", "model.inp")
        ),
    ],
)
def test_changed_file_is_refused(sample: Sample, name: str) -> None:
    review, state = sample
    path = review / "jobs" / JOB / name
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError):
        trace.verify(review, state)


@pytest.mark.parametrize(
    "fault",
    [
        "ticket",
        "vtu",
        "result",
        "reviewer",
        "mesh",
        "mass",
        "release",
        "mode",
        "attempt",
        "run",
        "audit",
    ],
)
def test_mismatched_state_or_receipts(sample: Sample, fault: str) -> None:
    review, state = sample
    if fault in ("ticket", "vtu", "result", "audit"):
        path = {
            "vtu": review / "jobs" / JOB / "results/metrics.json",
            "ticket": review / "ticket.json",
            "result": review / "result.json",
            "audit": review.parent / "audit.json",
        }[fault]
        data = json.loads(path.read_bytes())
        if fault == "vtu":
            data["vtu"] = "../../other.vtu"
        if fault == "ticket":
            data["ticket"]["idempotency_key"] = "0" * 64
        if fault == "result":
            data["sha256"]["../../other.dat"] = "0" * 64
        if fault == "audit":
            data["constraints"].pop("H04")
        write(path, data)
    elif fault == "reviewer":
        state["reviewer"] = "other"
    elif fault == "mesh":
        state["review"]["midpoints"] -= 1
    elif fault == "mass":
        state["review"]["design_mass_kg"] *= 2
    elif fault == "release":
        state["release"]["step_sha256"] = "1" * 64
    elif fault == "mode":
        state["result"]["frequencies_hz"][3] = 0
    elif fault == "attempt":
        state["attempt"] = "../other"
    else:
        state["result"]["run_id"] = "R../elsewhere"
    with pytest.raises(ValueError):
        trace.verify(review, state)
