"""四孔独立预检包的合成回归。网格、STEP 和物理输入只在测试中使用微型替身。"""

import json
from collections.abc import Iterator
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import pytest
from vibe_engineering.cad import four_trace, release, trace
from vibe_engineering.cad.solver import Solver

type Record = dict[str, Any]
type Sample = tuple[Path, Record]
JOB = "J20261219-001"
FIXED = ("H01", "H03", "H05", "H07")


def write(path: Path, value: object) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = value if isinstance(value, bytes) else json.dumps(value).encode()
    path.write_bytes(raw)
    return sha256(raw).hexdigest()


@pytest.fixture
def prepared(monkeypatch: pytest.MonkeyPatch) -> Iterator[Sample]:
    with TemporaryDirectory(prefix="f") as folder:
        attempt = "a" * 16
        root = Path(folder).resolve() / "validation" / "P0001" / attempt
        review = root / "review"
        source = review / "source"
        job = review / "jobs" / JOB
        step = write(source / "R05.step", b"STEP")
        monkeypatch.setitem(release._STEPS, "R05", step)
        material = {k: v for k, v in release._ALUMINUM.items() if k != "name"}
        geo = write(
            source / "geometry.json",
            {
                "material": release._ALUMINUM,
                "revisions": {"R05": {"step_sha256": step, "mass_kg": 0.18}},
            },
        )
        groups = {f"H0{i}": [2 * i - 1, 2 * i] for i in range(1, 9)}
        quality = {"minSICN": 0.1, "minDetJac": 4.0}
        mesh = write(
            source / "mesh.json",
            {
                "supports": groups,
                "step_sha256": step,
                "element_type": "C3D10",
                "quality": quality,
                "nodes": list(range(1, 17)),
                "elements": [[1, 1, 3, 5, 7], [2, 9, 11, 13, 15]],
            },
        )
        monkeypatch.setattr(four_trace, "_MESH", mesh)
        deck = "\n".join(
            [
                *(f"*Nset, nset={name}\n{a},{b}" for name, (a, b) in groups.items()),
                "*Boundary",
                *(f"{name},1,3" for name in FIXED),
                "*Node File",
                "U",
                "*End Step",
            ]
        ).encode()
        physical = sha256(deck).hexdigest()
        monkeypatch.setattr(four_trace, "_PHYSICAL", physical)
        inp = b"** geometry.json " + geo.encode() + b"\n" + deck + b"\n"
        inp_sha = write(source / "R05.inp", inp)
        for name in (
            "input/R05.inp",
            "work/v001/R05.inp",
            "work/v001/.submission/model.inp",
        ):
            write(job / name, inp)
        version = "work/v001/R05.inp"
        sets = {key: {"size": 2, "members": members} for key, members in groups.items()}
        pre = write(
            review / "precheck.json",
            {"entry": version, "conversion": {"scopes": {"MODEL": {"nsets": sets}}}},
        )
        files = {
            "R05.step": step,
            "R05.inp": inp_sha,
            "geometry.json": geo,
            "mesh.json": mesh,
        }
        submitted = {"model.inp": inp_sha}
        target = {
            "job_id": JOB,
            "fingerprint": "b" * 64,
            "version": version,
            "submission": {"files": submitted, "sources": {"R05.inp": inp_sha}},
        }
        doc = {
            "condition": "four",
            "revision": "R05",
            "target": target,
            "precheck_sha256": pre,
            "source_sha256": files,
            "submission_path": f"jobs/{JOB}/work/v001/.submission/model.inp",
            "design_mass_kg": 0.18,
            "material": material,
            "loads": "none",
            "units": "mm-N-MPa",
            "constraints": "H01、H03、H05、H07 整孔壁，含中间节点，固定平移 1–3",
            "request": "six modes",
            "required_checklist": trace._CHECKS,
            "mesh": {
                "elements": 2,
                "nodes": 16,
                "element_type": "C3D10",
                "quality": quality,
                "holes": {n: {"node_count": 2} for n in FIXED},
            },
        }
        digest = write(review / "review.json", doc)
        audit = {
            "condition": "four",
            "revision": "R05",
            "physical_digest": physical,
            "review_sha256": digest,
            "source_sha256": files,
            "materials": material,
            "constraints": {n: {"corners": 1, "midpoints": 1} for n in FIXED},
            "loads": "none",
            "units": "mm-N-MPa",
            "mesh_quality": quality,
            "mesh_volume_delta_percent": 0.1,
            "conversion": {"submitted": submitted, "request": "six modes"},
        }
        saved = Solver._summary(root, {"sha256": digest}, doc, audit)
        write(
            job / "job.json",
            {"id": JOB, "name": "R05-four", "status": "pending_review"},
        )
        events = [
            {
                "new_state": b,
                "previous_state": a,
                "input_fingerprint": target["fingerprint"],
            }
            for a, b in [
                (None, "draft"),
                ("draft", "prepared"),
                ("prepared", "pending_review"),
            ]
        ]
        write(job / "log.jsonl", b"\n".join(json.dumps(e).encode() for e in events))
        yield (
            review,
            {
                "phase": "prepared",
                "attempt": attempt,
                "review": saved,
                "result": None,
                "reviewer": None,
                "error": None,
            },
        )


def test_eight_named_sets_but_only_four_fixed(prepared: Sample) -> None:
    review, state = prepared
    proof = four_trace.verify_four(review, state)
    assert proof["job_id"] == JOB and proof["ticket_id"] is proof["run_id"] is None
    assert proof["hashes"]["review.json"] == state["review"]["sha256"]
    assert state["review"]["fixed_nodes"] == 8 and state["review"]["midpoints"] == 4
    with pytest.raises(ValueError):
        trace.verify(review, state)


@pytest.mark.parametrize(
    "fault",
    [
        "revision",
        "condition",
        "job",
        "attempt",
        "release",
        "extra_wall",
        "substitute_wall",
        "missing_midpoint",
        "missing_idle_set",
        "remapped_nodes",
        "wrong_count",
    ],
)
def test_four_refuses_crossed_provenance_even_with_new_review_hash(
    prepared: Sample,
    fault: str,
) -> None:
    review, state = prepared
    doc = json.loads((review / "review.json").read_bytes())
    audit = json.loads((review.parent / "audit.json").read_bytes())
    pre = json.loads((review / "precheck.json").read_bytes())
    sets = pre["conversion"]["scopes"]["MODEL"]["nsets"]
    if fault == "revision":
        doc["revision"] = audit["revision"] = "R04"
    elif fault == "condition":
        doc["condition"] = audit["condition"] = "eight"
    elif fault == "job":
        write(
            review / "jobs" / JOB / "job.json",
            {"id": JOB, "name": "R05-eight", "status": "pending_review"},
        )
    elif fault == "attempt":
        state["attempt"] = "b" * 16
    elif fault == "release":
        state["review"]["step_sha256"] = "0" * 64
    elif fault == "extra_wall":
        doc["mesh"]["holes"]["H02"] = {"node_count": 2}
    elif fault == "substitute_wall":
        doc["mesh"]["holes"]["H02"] = doc["mesh"]["holes"].pop("H01")
    elif fault == "missing_midpoint":
        sets["H05"] = {"members": [9], "size": 1}
    elif fault == "missing_idle_set":
        del sets["H04"]
    elif fault == "remapped_nodes":
        sets["H03"] = sets["H07"]
    elif fault == "wrong_count":
        audit["constraints"]["H05"] = {"corners": 2, "midpoints": 0}
    doc["precheck_sha256"] = write(review / "precheck.json", pre)
    state["review"]["sha256"] = audit["review_sha256"] = write(
        review / "review.json", doc
    )
    write(review.parent / "audit.json", audit)
    with pytest.raises(ValueError):
        four_trace.verify_four(review, state)


def test_eight_path_rejects_four_condition(
    prepared: Sample, monkeypatch: pytest.MonkeyPatch
) -> None:
    review, state = prepared
    # 隔离目录和发布校验，直接测试原八孔入口对复核工况的要求。
    state["release"] = {"revision": "R05"}
    monkeypatch.setattr(trace, "_eight_release", lambda *_: state["release"])
    with pytest.raises(ValueError, match="八孔工况"):
        trace.verify(review, state)


@pytest.mark.parametrize("change", [b"H02,1,3", b"H03,2,3", b"H03,1,3\nH08,1,3"])
def test_actual_boundary_must_match_the_four_declared_walls(
    prepared: Sample, change: bytes
) -> None:
    review, _ = prepared
    doc = json.loads((review / "review.json").read_bytes())
    audit = json.loads((review.parent / "audit.json").read_bytes())
    pre = json.loads((review / "precheck.json").read_bytes())
    sources = {p.name: p.read_bytes() for p in (review / "source").iterdir()}
    # 独立检验约束卡片自身，完整文件的摘要校验由共用入口负责。
    sources["R05.inp"] = sources["R05.inp"].replace(b"H03,1,3", change)
    with pytest.raises(ValueError, match="实际提交物"):
        four_trace._four(doc, audit, pre, sources)


def test_wrong_frozen_input_stops_before_reading_results(prepared: Sample) -> None:
    review, state = prepared
    submitted = review / "jobs" / JOB / "work/v001/.submission/model.inp"
    submitted.write_bytes(submitted.read_bytes().replace(b"H01,1,3", b"H02,1,3"))
    with pytest.raises(ValueError, match="提交输入"):
        four_trace.verify_four(review, state)
