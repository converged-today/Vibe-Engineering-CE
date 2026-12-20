"""合成四孔输入、复核包、视口和振型。无实机预检、签署或求解。"""

import argparse
import json
import sys
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any
from unittest.mock import Mock

import pytest

type Record = dict[str, Any]
ALL = tuple(f"H{i:02}" for i in range(1, 9))
FIXED = ("H01", "H03", "H05", "H07")
JOB = "J20261219-001"


@pytest.fixture
def modal(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    return import_module("m0_modal")


@pytest.fixture
def files(modal: ModuleType, monkeypatch: pytest.MonkeyPatch) -> dict[str, bytes]:
    # 用一个合成单元代替实体划网，四孔构造器和摘要重建使用实际实现。
    supports = {hole: [i] for i, hole in enumerate(ALL, 1)}
    supports["H01"].append(9)
    mesh = {
        "nodes": [[i, i, 0, 0] for i in range(10, 0, -1)],
        "elements": [[101, *range(1, 11)]],
        "supports": supports,
        "gmsh_version": "synthetic",
        "quality": {},
    }
    sets = "".join(
        f"*Nset, nset={h}\n{','.join(map(str, ids))}\n" for h, ids in supports.items()
    )
    boundary = "".join(f"{h},1,3\n" for h in ALL)
    deck = f"{sets}*Boundary\n{boundary}*Node File\nU\n*End Step\n".encode()
    counts = {"holes": {h: {"node_count": len(ids)} for h, ids in supports.items()}}
    monkeypatch.setattr(modal, "build", Mock(return_value=(deck, counts)))
    return {
        "geometry.json": json.dumps(
            {
                "source": "synthetic",
                "revisions": {"R05": {"volume_mm3": 1, "mass_kg": 2.7e-6}},
            }
        ).encode(),
        "R05.step": b"synthetic",
        "mesh.json": json.dumps(mesh).encode(),
    }


def test_default_eight_and_four_share_mesh_only(
    modal: ModuleType, files: dict[str, bytes], monkeypatch: pytest.MonkeyPatch
) -> None:
    original = files.copy()
    four, record = modal.inputs(files, "R05", "four")
    # 保证八孔旧包可在缺少 M4 模块的环境独立重建。
    monkeypatch.setitem(sys.modules, "m4_input", None)
    eight, old = modal.inputs(files, "R05")
    assert (eight, old) == modal.inputs(files, "R05", "eight")
    assert files == original and "condition" not in old
    assert record["condition"] == "four"
    assert tuple(old["mesh"]["holes"]) == ALL
    assert tuple(record["mesh"]["holes"]) == FIXED
    assert four.partition(b"*Boundary")[0] == eight.partition(b"*Boundary")[0]
    assert four.count(b"*Nset") == 8
    assert four.split(b"*Boundary\n")[1].split(b"*Node File")[0].splitlines() == [
        f"{name},1,3".encode() for name in FIXED
    ]
    assert record["source_sha256"]["R05.inp"] == sha256(four).hexdigest()
    assert old["source_sha256"]["R05.inp"] != record["source_sha256"]["R05.inp"]
    assert old["source_sha256"]["mesh.json"] == record["source_sha256"]["mesh.json"]


@pytest.mark.parametrize("bad", ["", "seven", "FOUR", None, ["four"]])
def test_unknown_condition_is_never_eight(
    modal: ModuleType, files: dict[str, bytes], tmp_path: Path, bad: object
) -> None:
    with pytest.raises(ValueError, match="工况"):
        modal.inputs(files, "R05", bad)
    path = tmp_path / "review.json"
    modal.save(path, {"revision": "R05", "condition": bad})
    with pytest.raises(ValueError, match="工况"):
        modal.load_review(tmp_path, modal.digest(path))


@pytest.mark.parametrize("wrong", ["fingerprint", "review"])
def test_eight_hole_ticket_cannot_be_reused_for_four(
    modal: ModuleType, files: dict[str, bytes], tmp_path: Path, wrong: str
) -> None:
    eight, old = modal.inputs(files, "R05")
    four, record = modal.inputs(files, "R05", "four")
    target = {
        "job_id": JOB,
        "version": "work/v001/R05.inp",
        "fingerprint": sha256(four).hexdigest(),
    }
    record["target"] = target
    modal.save(tmp_path / "review.json", record)
    run = {"job_id": JOB, "run_id": "Rfixture", "solver": "calculix"}
    ticket = {
        **target,
        **run,
        "state": "completed",
        "idempotency_key": modal.digest(tmp_path / "review.json"),
    }
    if wrong == "fingerprint":
        ticket["fingerprint"] = sha256(eight).hexdigest()
    else:
        ticket["idempotency_key"] = sha256(json.dumps(old).encode()).hexdigest()
    modal.save(
        tmp_path / "ticket.json",
        {
            "ticket": ticket,
            "job_status": "succeeded",
            "run": run,
        },
    )
    with pytest.raises(ValueError, match="票据输入|票据未绑定"):
        modal.chain(tmp_path, tmp_path / "jobs", record, run["run_id"])


def test_mesh_selection_rejects_wrong_wall_or_missing_unused_set(
    modal: ModuleType, files: dict[str, bytes]
) -> None:
    results = import_module("m0_modal_results")
    _, record = modal.inputs(files, "R05", "four")
    mesh = json.loads(files["mesh.json"])
    holes = record["mesh"]["holes"]
    holes["H02"] = holes.pop("H01")
    with pytest.raises(ValueError, match="孔位"):
        results.mesh_for_condition(mesh, record)
    holes["H01"] = holes.pop("H02")
    del mesh["supports"]["H02"]
    with pytest.raises(ValueError, match="孔位"):
        results.mesh_for_condition(mesh, record)


@pytest.mark.parametrize("condition", ["four", "eight"])
def test_prepare_and_reload_bind_condition_job_and_frozen_bytes(
    modal: ModuleType,
    files: dict[str, bytes],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    condition: str,
) -> None:
    for name, raw in files.items():
        (tmp_path / name).write_bytes(raw)
    root = tmp_path / "review"
    target = {"job_id": JOB, "version": "work/v001/R05.inp"}
    submission = f"jobs/{JOB}/work/v001/.submission/model.inp"

    def stub(ws: Path, action: str, **params: Any) -> Record:
        if action == "create_job":
            job = ws / JOB
            for part in (
                "input/R05.inp",
                target["version"],
                "work/v001/.submission/model.inp",
            ):
                path = job / part
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(params["source"].read_bytes())
            details = {
                "id": JOB,
                "source_file": "input/R05.inp",
                "name": params["name"],
            }
            modal.save(job / "job.json", details)
            return details
        assert action in {"precheck", "request_review"}
        return {} if action == "precheck" else target

    def review_record(out: Path, summary: Record, reviewed: Record) -> Record:
        return summary | {
            "target": reviewed,
            "submission_path": submission,
            "required_checklist": [],
        }

    monkeypatch.setattr(modal, "command", stub)
    monkeypatch.setattr(modal, "review_record", review_record)
    monkeypatch.setattr(modal, "verified_target", Mock())
    args = argparse.Namespace(
        geometry=tmp_path / "geometry.json",
        step=tmp_path / "R05.step",
        mesh=tmp_path / "mesh.json",
        out=root,
        revision="R05",
    )
    if condition == "four":
        args.condition = "four"
    receipt = modal.prepare(args)
    record = modal.load_review(root, receipt["sha256"])
    assert record.get("condition", "eight") == condition
    assert (root / "source/mesh.json").read_bytes() == files["mesh.json"]
    assert receipt["state"] == "pending_review"
    assert not (root / "ticket.json").exists()
    job = root / "jobs" / JOB / "job.json"
    details = json.loads(job.read_bytes())
    assert details["name"] == f"R05-{condition}"
    other = "eight" if condition == "four" else "four"
    job.write_bytes(json.dumps(details | {"name": f"R05-{other}"}).encode())
    with pytest.raises(ValueError, match="任务记录"):
        modal.load_review(root, receipt["sha256"])
    job.write_bytes(json.dumps(details).encode())
    if condition == "four":
        del record["condition"]
    else:
        record["condition"] = "four"
    path = root / "review.json"
    path.write_bytes(json.dumps(record).encode())
    with pytest.raises(ValueError, match="重建 INP"):
        modal.load_review(root, modal.digest(path))


@pytest.mark.parametrize("run", [None, "Rfixture"])
def test_view_uses_fixed_nodes_with_original_surface_and_labels(
    modal: ModuleType,
    files: dict[str, bytes],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    run: str | None,
) -> None:
    view, result = import_module("m0_view"), import_module("m3_result")
    _, record = modal.inputs(files, "R05", "four")
    record["target"] = {"job_id": JOB}
    root = tmp_path / "review"
    path = root / "source/mesh.json"
    path.parent.mkdir(parents=True)
    path.write_bytes(files["mesh.json"])
    modal.save(root / "review.json", record)
    sha = modal.digest(root / "review.json")
    for module in (view, result):
        monkeypatch.setattr(module, "baseline", Mock())
        monkeypatch.setattr(module, "load_review", Mock(return_value=record))
    fields = [{"mode": i, "vectors": [[0, 0, 0]] * 10} for i in range(1, 7)]
    reader = Mock(return_value={"run": run, "fields": fields})
    monkeypatch.setattr(view, "mode_fields", reader)
    model = result.model_for(root, sha, run)
    assert model["revision"] == "R05"
    assert model["fields"] == (fields if run else [])
    assert reader.call_count == int(run is not None)
    mesh = json.loads(files["mesh.json"])
    assert model["triangles"] == view.surface(mesh)["triangles"]
    assert model["points"] == mesh["nodes"]
    assert {
        h: [model["points"][i][0] for i in rows]
        for h, rows in model["supports"].items()
    } == {h: mesh["supports"][h] for h in FIXED}
    assert path.read_bytes() == files["mesh.json"]
    page = tmp_path / "four.html"
    view.export(root, sha, run, page)
    html = page.read_text(encoding="utf-8")
    assert "R05 · 四孔安装模态" in html and "安装约束　4 / 4" in html
    assert "八孔安装模态" not in html and "安装约束　8 / 8" not in html


def test_field_validation_releases_even_holes_and_checks_fixed_midpoint(
    modal: ModuleType,
    files: dict[str, bytes],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    np = pytest.importorskip("numpy")
    results = import_module("m0_modal_results")
    _, record = modal.inputs(files, "R05", "four")
    mesh = json.loads(files["mesh.json"])
    active = results.mesh_for_condition(mesh, record)
    assert tuple(mesh["supports"]) == ALL
    labels = [row[0] for row in mesh["nodes"]]
    disp = {n: [int(n % 2 == 0), 0, 0] for n in labels}
    modes = {i: (float(i), disp) for i in range(1, 7)}
    data = {"node_label": np.array(labels)}
    for i in modes:
        data[f"MODE_{i}"] = np.array([disp[n] for n in labels])
        data[f"MODE_{i}_valid"] = np.ones(10)
    grid = SimpleNamespace(
        field_data={"job_id": [JOB], "run_id": ["Rfixture"], "units": [modal.UNITS]},
        point_data=data,
        points=np.array([row[1:] for row in mesh["nodes"]]),
        cell_data={"element_label": np.array([101])},
        celltypes=np.array([24]),
        cell_connectivity=np.arange(9, -1, -1),
    )
    monkeypatch.setitem(
        sys.modules,
        "pyvista",
        SimpleNamespace(
            read=Mock(return_value=grid), CellType=SimpleNamespace(QUADRATIC_TETRA=24)
        ),
    )
    monkeypatch.setitem(
        sys.modules,
        "vibecae.solvers.calculix.results",
        SimpleNamespace(
            FRAME_TIME_RTOL=1e-6, _frd_modes=Mock(return_value=(modes, []))
        ),
    )
    args = (
        [str(i) for i in modes],
        tmp_path / "x.frd",
        tmp_path / "x.vtu",
        JOB,
        "Rfixture",
    )
    assert len(results.check_fields(active, *args)) == 6
    with pytest.raises(ValueError, match="固定孔壁有非零位移"):
        results.check_fields(mesh, *args)
    disp[9][0] = 1
    with pytest.raises(ValueError, match="固定孔壁有非零位移"):
        results.check_fields(active, *args)
