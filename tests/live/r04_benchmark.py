"""显式运行的实机回归，测试夹具模拟界面确认，无工程师签署或可发布结果。"""

import json
import os
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = "PYTEST-SIMULATION-ONLY (no engineer sign-off)"


@pytest.mark.skipif(os.environ.get("VE_CE_TEST_R04") != "1", reason="仅手动实机回归")
def test_new_public_r04_only(tmp_path: Path) -> None:
    _exercise_public(tmp_path, "R04", 10650, 5258)


@pytest.mark.skipif(os.environ.get("VE_CE_TEST_R05") != "1", reason="仅手动实机回归")
def test_new_public_r05_only(tmp_path: Path) -> None:
    _exercise_public(tmp_path, "R05", 10647, 5264)


def _exercise_public(tmp_path: Path, revision: str, nodes: int, elements: int) -> None:
    """同参考薄板基准，仅在 pytest 新建的未使用临时目录中模拟复核。"""
    out = tmp_path / "fixture"
    assert not out.exists()
    backend = Path(os.environ["VE_CE_TEST_BACKEND"]).resolve(strict=True)
    env = dict(
        os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1", PYTHONPATH=str(backend)
    )
    py = ROOT.parent / "Vibe-CAE/.venv/Scripts/python.exe"
    review = out / "review"
    scripts = ROOT / "scripts"

    def run(*argv: str | Path, ok: bool = True) -> str:
        proc = subprocess.run(
            argv,
            cwd=ROOT,
            env=env,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=240,
            check=False,
        )
        if ok and proc.returncode:
            pytest.fail((proc.stderr or proc.stdout)[-1200:])
        if not ok:
            assert proc.returncode != 0
            return proc.stderr
        return proc.stdout

    run(
        sys.executable,
        scripts / "m0_replay.py",
        "--backend",
        backend,
        "--out",
        out,
        "--revision",
        revision,
    )
    print("新建隔离回归目录", out)
    (out / "TEST-ONLY.txt").write_text(
        FIXTURE + "\n只用于开发回归，不得作为人工签署或正式工程依据。", encoding="utf-8"
    )
    replay = json.loads((out / "replay.json").read_bytes())
    assert replay["state"] == "pending_review"
    assert replay["revision"] == revision
    model = json.loads((review / "review.json").read_bytes())
    assert model["revision"] == revision
    assert model["rib_mm"] == int(revision[-1])
    assert model["mesh"]["nodes"] == nodes
    assert model["mesh"]["elements"] == elements
    assert set(model["source_sha256"]) == {
        f"{revision}.inp",
        f"{revision}.step",
        "mesh.json",
        "geometry.json",
    }
    reference = ("--review", review, "--sha256", replay["review_sha256"])
    audit = run(py, scripts / "m0_audit.py", *reference)
    (out / "audit.json").write_text(audit, encoding="utf-8")
    data = json.loads(audit)
    assert data["units"] == "mm-N-MPa"
    assert data["materials"] == {
        "E_MPa": 70000,
        "nu": 0.33,
        "rho_kg_m3": 2700,
        "rho_t_mm3": 2.7e-9,
    }
    assert data["loads"] == "无外加载荷"
    assert len(data["constraints"]) == 8
    assert sum(h["midpoints"] for h in data["constraints"].values()) == 1012
    assert abs(data["mesh_volume_delta_percent"]) < 0.2  # 仅限锁定的测试网格
    assert data["conversion"]["submitted"] == {
        "model.inp": data["source_sha256"][f"{revision}.inp"]
    }
    modal = scripts / "m0_modal.py"
    assert "人工签署" in run(py, modal, "run", *reference, ok=False)
    assert not (review / "ticket.json").exists()
    # 模拟基准测试角色。无用户姓名、既有工程路径或自定义 INP 参数。
    run(
        py,
        modal,
        "confirm",
        *reference,
        "--reviewer",
        FIXTURE,
        "--checklist",
        "units",
        "materials",
        "loads",
        "constraints",
        "mesh_quality",
        "conversion",
    )
    assert not (review / "ticket.json").exists()
    assert not list((review / "jobs").glob("J*/run/*"))
    run(py, modal, "run", *reference)
    result = json.loads((review / "result.json").read_bytes())
    assert result["signoff"]["confirmation"]["reviewer"] == FIXTURE
    rid = result["run_id"]
    assert len(result["fields"]) == 6
    assert all(f["covered_nodes"] == nodes for f in result["fields"])
    assert len(list((review / "jobs/queue/tickets").glob("Q*.json"))) == 1
    assert len(list((review / "jobs").glob("J*/run/*"))) == 1
    before = {
        p: sha256(p.read_bytes()).digest() for p in review.rglob("*") if p.is_file()
    }
    read = json.loads(run(py, modal, "readback", *reference, "--run-id", rid))
    assert result == read
    assert "指定运行" in run(
        py, modal, "readback", *reference, "--run-id", "Rwrong", ok=False
    )
    run(
        py,
        scripts / "m0_view.py",
        *reference,
        "--run-id",
        rid,
        "--out",
        out / "modes.html",
    )
    assert before == {
        p: sha256(p.read_bytes()).digest() for p in review.rglob("*") if p.is_file()
    }
    print("TEST ONLY", rid, [(row["mode"], row["dat_hz"]) for row in result["fields"]])
