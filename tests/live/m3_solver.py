"""显式运行。只生成 R05 待复核输入并查阅指定的历史 R04，不签署、不提交。"""

import json
import os
import shutil
from hashlib import sha256
from pathlib import Path

import pytest
from vibe_engineering.cad.solver import Solver

BASE = Path(__file__).resolve().parents[3]
R04 = BASE / "outputs/Vibe-Engineering-CE/M0-20261219-Rztnykz9i/review"
SHA04 = "b62c51b08ceca5a8a807c636885c21bbf4ea96c78ee2635d51d0fb8a563fd05e"


def _files(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): sha256(p.read_bytes()).hexdigest()
        for p in root.rglob("*")
        if p.is_file()
    }


def test_reject_wrong_step_before_meshing(tmp_path: Path) -> None:
    native = Path(os.environ["VE_CE_M3_NATIVE"]).resolve(strict=True)
    copy = tmp_path / "mixed"
    copy.mkdir()
    for name in (
        "geometry.json",
        "native.json",
        "R04.native.json",
        "R05.native.json",
        "R04.step",
    ):
        shutil.copyfile(native / name, copy / name)
    shutil.copyfile(native / "R04.step", copy / "R05.step")
    out = tmp_path / "rejected"
    with pytest.raises(ValueError, match="R05.*摘要"):
        Solver(BASE).prepare(copy, out)
    assert not out.exists()


def test_prepare_r05_and_preview_frozen_mesh(tmp_path: Path) -> None:
    native = Path(os.environ["VE_CE_M3_NATIVE"]).resolve(strict=True)
    source = _files(native)
    out = tmp_path / "独立 预检"
    out.mkdir()
    reader = Solver(BASE)
    summary = reader.prepare(native, out)
    review = out / "review"
    files = _files(review)
    assert summary["revision"] == "R05"
    assert summary["sha256"] == files["review.json"]
    assert summary["inp_sha256"] == files["source/R05.inp"]
    assert summary["step_sha256"] == source["R05.step"] == files["source/R05.step"]
    assert (
        summary["geometry_sha256"]
        == source["geometry.json"]
        == files["source/geometry.json"]
    )
    assert summary["mesh_sha256"] == files["source/mesh.json"]
    assert (summary["nodes"], summary["elements"]) == (10647, 5264)
    assert (summary["fixed_nodes"], summary["midpoints"]) == (1408, 1012)
    assert summary["min_sicn"] > 0 and summary["min_det_jac"] > 0
    assert abs(summary["mesh_volume_delta_percent"]) < 0.2
    assert summary["units"] == "mm-N-MPa"
    assert summary["material"] == {
        "E_MPa": 70000,
        "nu": 0.33,
        "rho_kg_m3": 2700,
        "rho_t_mm3": 2.7e-9,
    }
    geometry = json.loads((native / "geometry.json").read_bytes())
    assert summary["design_mass_kg"] == geometry["revisions"]["R05"]["mass_kg"]
    audit = json.loads((out / "audit.json").read_bytes())
    assert audit["review_sha256"] == summary["sha256"]
    assert audit["conversion"]["submitted"] == {"model.inp": summary["inp_sha256"]}
    assert set(audit["constraints"]) == {f"H{i:02}" for i in range(1, 9)}
    assert not {"confirmation.json", "ticket.json", "result.json"}.intersection(files)
    assert not list((review / "jobs").glob("J*/run/*"))
    assert not list((review / "jobs").glob("queue/tickets/*.json"))

    view = reader.preview(review, summary["sha256"])
    assert view["revision"] == "R05" and view["fields"] == []
    assert "run" not in view and "ticket" not in view
    assert view["hashes"]["review.json"] == summary["sha256"]
    mesh = json.loads((review / "source/mesh.json").read_bytes())
    assert mesh["case"] == "nominal" and mesh["coverage"] == "8/8"
    assert view["triangles"] and view["points"]
    assert view["supports"].keys() == mesh["supports"].keys()
    for hole, ids in mesh["supports"].items():
        assert sorted(view["points"][i][0] for i in view["supports"][hole]) == sorted(
            ids
        )
    with pytest.raises(ValueError, match="摘要"):
        reader.preview(review, "0" * 64)
    assert _files(review) == files
    assert _files(native) == source


def test_read_only_bound_r04_result() -> None:
    files = _files(R04)
    assert files["review.json"] == SHA04
    reader = Solver(BASE)
    model = reader.result(R04, SHA04, "Rztnykz9i")
    assert model["revision"] == "R04" and model["run"] == "Rztnykz9i"
    assert model["hashes"]["review.json"] == SHA04 and model["simulated"] is True
    expected = json.loads((R04 / "result.json").read_bytes())
    assert model["ticket"] == expected["ticket_id"]
    assert model["vtu_sha256"] in expected["sha256"].values()
    assert [f["mode"] for f in model["fields"]] == [1, 2, 3, 4, 5, 6]
    assert [f["dat_hz"] for f in model["fields"]] == [
        f["dat_hz"] for f in expected["fields"]
    ]
    assert all(len(f["vectors"]) == len(model["points"]) > 0 for f in model["fields"])
    with pytest.raises(ValueError, match="本包无指定运行"):
        reader.result(R04, SHA04, "Rwrong")
    with pytest.raises(ValueError, match="摘要"):
        reader.result(R04, "0" * 64, "Rztnykz9i")
    assert _files(R04) == files
