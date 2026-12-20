"""合成的对比表与视图。仅替代参考环境的重读，归档与后端读取走实际代码。"""

import json
import sys
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from vibe_engineering.api.modal import ModalArchive

type Record = dict[str, Any]
type Sample = tuple[ModuleType, Record, Record, Record]


@pytest.fixture
def sample(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Sample:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    module = import_module("m0_comparison_archive")
    report: Record = {"pairs": [], "scope": "合成回归"}
    reviews: Record = {}
    models: Record = {}
    argv = ["m0_comparison_archive.py"]
    for i in (4, 5):
        key, rev = f"0{i}", f"R0{i}"
        root = tmp_path / rev
        root.mkdir()
        run, digest = f"Run{i}", str(i) * 64
        source = {f"{rev}.inp": "a" * 64}
        reviews[rev] = {
            "revision": rev,
            "rib_mm": i,
            "volume_mm3": i * 100,
            "material": {"name": "示例铝"},
            "units": "mm-N-MPa",
            "loads": [],
            "constraints": ["fixed"],
            "source_sha256": source,
        }
        models[rev] = {
            "points": [[1, 0, 0, 0]],
            "run": run,
            "job": "J1",
            "ticket": "Q1",
            "simulated": True,
            "mass": 0.18,
            "mesh_mass_g": 180,
            "vtu_sha256": "b" * 64,
            "hashes": source | {"review.json": digest},
            "fields": [
                {
                    "mode": j,
                    "field": f"MODE_{j}",
                    "dat_hz": f"{j}.0E+2",
                    "vectors": [[0, 0, j]],
                }
                for j in range(1, 7)
            ],
        }
        report[rev.lower()] = {
            "revision": rev,
            "run_id": run,
            "job_id": "J1",
            "ticket_id": "Q1",
            "review_sha256": digest,
            "source_sha256": source,
            "result_sha256": {"results/mode.vtu": "b" * 64},
            "frequencies_hz": [float(j * 100) for j in range(1, 7)],
            "dat_hz": [f"{j}.0E+2" for j in range(1, 7)],
            "design_mass_kg": 0.18,
            "mesh_mass_kg": 0.18,
            "nodes": 10,
            "elements": 1,
        }
        argv.extend([f"--r{key}", str(root), f"--sha{key}", digest, f"--run{key}", run])
    monkeypatch.setattr(sys, "argv", [*argv, "--out", str(tmp_path / "归档")])
    monkeypatch.setattr(module, "baseline", lambda: None)
    monkeypatch.setattr(module, "compare", lambda *args: report)
    monkeypatch.setattr(module, "load_review", lambda root, sha: reviews[root.name])
    monkeypatch.setattr(module, "model_data", lambda root, *_: models[root.name])
    return module, report, reviews, models


def test_archive_round_trip(
    sample: Sample, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    module, report, reviews, models = sample
    module.main()
    out = tmp_path / "归档"
    manifest = json.loads((out / "manifest.json").read_bytes())
    assert json.loads(capsys.readouterr().out) == manifest
    assert manifest["sha256"] == {
        name: sha256((out / name).read_bytes()).hexdigest()
        for name in ("comparison.json", "R04.json", "R05.json")
    }
    archive = ModalArchive(out)
    assert json.loads(archive.read(None)) == report
    for rev in ("R04", "R05"):
        summary = report[rev.lower()]
        assert manifest["runs"][rev] == {
            "run_id": summary["run_id"],
            "review_sha256": summary["review_sha256"],
        }
        extra = {k: v for k, v in reviews[rev].items() if k != "source_sha256"}
        assert json.loads(archive.read(rev)) == models[rev] | extra
        assert not list((tmp_path / rev).iterdir())


@pytest.mark.parametrize(
    "fault",
    [
        "run_id",
        "review_sha256",
        "run",
        "vtu_sha256",
        "ticket",
        "mass",
        "mesh_mass_g",
        "wrong_mode",
        "missing_mode",
        "precision",
        "frequency",
        "vectors",
        "nonfinite",
    ],
)
def test_reject_mismatched_second_view_without_partial_archive(
    sample: Sample, tmp_path: Path, fault: str
) -> None:
    module, report, _, models = sample
    view, summary = models["R05"], report["r05"]
    fourth = view["fields"][3]
    if fault in ("run_id", "review_sha256"):
        summary[fault] = report["r04"][fault]
    elif fault in ("run", "vtu_sha256", "ticket"):
        view[fault] = "wrong"
    elif fault in ("mass", "mesh_mass_g"):
        view[fault] *= 2
    elif fault == "wrong_mode":
        fourth["mode"] = 5
    elif fault == "missing_mode":
        view["fields"].pop(3)
    elif fault == "precision":
        fourth["dat_hz"] = summary["dat_hz"][3] = "400.00000000000000001"
    elif fault == "frequency":
        summary["frequencies_hz"][3] = 401.0
    elif fault == "vectors":
        fourth["vectors"].clear()
    else:
        fourth["vectors"][0][0] = float("nan")
    with pytest.raises(SystemExit) as exc:
        module.main()
    assert exc.value.code == 1
    assert {p.name for p in tmp_path.iterdir()} == {"R04", "R05"}


@pytest.mark.parametrize("dest", ["existing", "R04/out", "R05/out", "workspace/out"])
def test_do_not_overwrite_or_write_into_sources(
    sample: Sample, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dest: str
) -> None:
    module, *_ = sample
    monkeypatch.setattr(module, "DEFAULT", tmp_path / "workspace")
    module.DEFAULT.mkdir()
    previous = tmp_path / "existing"
    previous.mkdir()
    (previous / "manifest.json").write_bytes(b"original")
    out = tmp_path / dest
    monkeypatch.setattr(sys, "argv", [*sys.argv[:-1], str(out)])
    with pytest.raises(SystemExit) as exc:
        module.main()
    assert exc.value.code == 1
    assert (previous / "manifest.json").read_bytes() == b"original"
    assert not (out / "comparison.json").exists()
