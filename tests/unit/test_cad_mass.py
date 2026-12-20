"""固定发布引用、按位置计重，以及 M0 待发布来源的只读边界。"""

import json
import subprocess
import sys
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from vibe_engineering.cad import (
    AssemblyBudget,
    Position,
    PublishedMass,
    inspect_pending,
    summarize_budget,
)

CLI = Path(__file__).resolve().parents[2] / "scripts" / "cad_mass.py"


def run_cli(folder: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(CLI), *args],
        cwd=folder,
        capture_output=True,
        encoding="utf-8",
        timeout=15,
        check=False,
    )


def cover(**updates: object) -> PublishedMass:
    return PublishedMass.model_validate(
        {
            "source": "cad",
            "status": "published",
            "synthetic": True,
            "project_id": "motor",
            "source_branch": "main",
            "part_id": "cover",
            "design_revision": "R04",
            "geometry_revision": "G04",
            "native_sha256": "1" * 64,
            "step_sha256": "2" * 64,
            "material_id": "M",
            "material_revision": "V1",
            "volume": "608000",
            "volume_unit": "mm3",
            "density": "2500",
            "density_unit": "kg/m3",
            "mass": "1.52",
            "mass_unit": "kg",
        }
        | updates
    )


def position(path: str = "motor/cover") -> Position:
    return Position(
        position=path,
        part_id="cover",
        design_revision="R04",
        evidence_sha256=cover().digest,
        limit_kg=Decimal("1.50"),
    )


def budget(*refs: Position, evidence: tuple[PublishedMass, ...]) -> AssemblyBudget:
    return AssemblyBudget(
        project_id="motor",
        branch="proposal",
        synthetic=True,
        required_positions=refs,
        evidence=evidence,
        limit_kg=Decimal("3.04"),
    )


def test_same_part_twice_but_same_position_once() -> None:
    a, b = position(), position("motor/rear")
    published = cover()
    summary = summarize_budget(budget(a, b, a, evidence=(published, published)))
    assert [line.position for line in summary.lines] == [a.position, b.position]
    assert summary.total_kg == Decimal("3.04")
    assert summary.margin_kg == 0 and summary.verdict == "passed"
    assert summary.lines[0].margin_kg == Decimal("-0.02")
    assert summary.lines[0].verdict == "failed"
    assert summary.lines[0].evidence == published
    assert published.digest == cover(mass="1.52000").digest


def test_unrounded_upper_limit_and_recheck_do_not_mutate_evidence() -> None:
    initial = budget(position(), evidence=(cover(),))
    smaller = initial.model_copy(update={"limit_kg": Decimal("1.519999999999999999")})
    checked = summarize_budget(smaller)
    assert checked.margin_kg == Decimal("-1e-18") and checked.verdict == "failed"
    assert summarize_budget(initial).margin_kg == Decimal("1.52")
    assert checked.lines[0].evidence == cover()


def test_missing_source_missing_digest_and_old_revision_are_incomplete() -> None:
    next_revision = position("motor/next").model_copy(update={"design_revision": "R05"})
    unpinned = position("motor/rear").model_copy(update={"evidence_sha256": None})
    report = summarize_budget(
        budget(position(), next_revision, unpinned, evidence=(cover(),))
    )
    assert report.missing_positions == ("motor/next", "motor/rear")
    assert report.verdict == "incomplete" and "汇总不完整" in report.reason
    assert report.subtotal_kg == Decimal("1.52")
    assert report.total_kg is report.margin_kg is None
    assert report.lines[1].evidence is None
    assert report.lines[1].margin_kg is None
    assert report.lines[1].verdict == "incomplete"
    empty = summarize_budget(budget(position(), evidence=()))
    assert empty.total_kg is None and empty.subtotal_kg == 0
    with pytest.raises(ValueError):
        budget(evidence=())


@pytest.mark.parametrize(
    "wrong",
    [
        {"source": "cae_mesh", "mass": "1.48", "density": "2500", "volume": "592000"},
        {"status": "draft"},
        {"status": "pending_publication"},
        {"cae_mass_kg": "1.48"},
        {"volume": 0},
        {"volume": "Infinity"},
        {"density": -1},
        {"density": True},
        {"density": "NaN"},
        {"density": 2500.0},
        {"mass": "1.48"},
        {"mass": 0},
        {"volume_unit": "m3"},
        {"density_unit": "t/mm3"},
        {"mass_unit": "g"},
        {"material_id": ""},
        {"material_revision": " "},
        {"geometry_revision": ""},
        {"design_revision": ""},
        {"native_sha256": "bad"},
        {"step_sha256": "G" * 64},
    ],
)
def test_refuse_non_cad_or_invalid_properties(wrong: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        cover(**wrong)


@pytest.mark.parametrize(
    "changes",
    [
        {"design_revision": "R05"},
        {"part_id": "other"},
        {"evidence_sha256": "b" * 64},
        {"limit_kg": Decimal("1.40")},
    ],
)
def test_position_conflicts_cannot_be_resolved_by_order(
    changes: dict[str, object],
) -> None:
    a = position()
    b = a.model_copy(update=changes)
    for pair in ((a, b), (b, a)):
        with pytest.raises(ValueError, match="motor/cover"):
            summarize_budget(budget(*pair, evidence=(cover(),)))


@pytest.mark.parametrize(
    "changes",
    [
        {"native_sha256": "a" * 64},
        {"step_sha256": "a" * 64},
        {"material_revision": "V2"},
        {"source_branch": "elsewhere"},
        {"geometry_revision": "G05"},
        {"project_id": "other"},
        {"synthetic": False},
        {"density": "2000", "mass": "1.216"},
    ],
)
def test_pinned_source_rejects_replacements(changes: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        summarize_budget(budget(position(), evidence=(cover(**changes),)))


def test_check_release_material_and_geometry_consistency() -> None:
    original = cover()
    for other in (
        cover(step_sha256="f" * 64),
        cover(design_revision="R05", density="2000", mass="1.216"),
        cover(design_revision="R05", native_sha256="f" * 64),
        cover(
            design_revision="R05", geometry_revision="G05", volume="600000", mass="1.5"
        ),
    ):
        with pytest.raises(ValueError, match="冲突"):
            summarize_budget(budget(position(), evidence=(original, other)))
    forged = original.model_copy(update={"status": "draft"})
    with pytest.raises(ValueError):
        budget(position(), evidence=(forged,))


@pytest.mark.parametrize(
    ("rev", "total", "margin", "part_margin"),
    [
        ("R04", "22.90", "0.20", "0.14"),
        ("R05", "22.958", "0.142", "0.082"),
    ],
)
def test_cli_uses_product_example_and_reads_only(
    tmp_path: Path,
    rev: str,
    total: str,
    margin: str,
    part_margin: str,
) -> None:
    sample = run_cli(tmp_path, "demo", "--request", "--revision", rev)
    assert sample.returncode == 0, sample.stderr
    path = tmp_path / "合成 预算.json"
    path.write_text(sample.stdout, encoding="utf-8")
    before = path.read_bytes()
    completed = run_cli(tmp_path, "budget", str(path))
    assert completed.returncode == 0, completed.stderr
    data = json.loads(completed.stdout)
    assert data["total_kg"] == total and data["margin_kg"] == margin
    assert data["lines"][0]["margin_kg"] == part_margin
    assert data["synthetic"] is True and data["verdict"] == "passed"
    assert path.read_bytes() == before and list(tmp_path.iterdir()) == [path]
    request = json.loads(before)
    request["evidence"].pop()
    path.write_text(json.dumps(request), encoding="utf-8")
    incomplete = run_cli(tmp_path, "budget", str(path))
    assert incomplete.returncode == 1
    assert json.loads(incomplete.stdout)["missing_positions"] == ["motor/rotor"]
    request["evidence"][0]["status"] = "draft"
    path.write_text(json.dumps(request), encoding="utf-8")
    invalid = run_cli(tmp_path, "budget", str(path))
    assert invalid.returncode == 2 and not invalid.stdout


def pending_files(folder: Path) -> Path:
    # 仅用于测试跨文件引用，未调用 CAD 或网格器。
    revisions: dict[str, Any] = {}
    geometry = {}
    for rev, width in (("R04", 4), ("R05", 5)):
        native = json.dumps(
            {
                "format": "solidcraft/91",
                "units": "mm",
                "params": [
                    {
                        "name": "ribThickness",
                        "expr": f"{width} mm",
                        "unit": "mm",
                        "model": False,
                    }
                ],
            }
        ).encode()
        step = b"SI_UNIT(.MILLI.,.METRE.)" + rev.encode()
        (folder / f"{rev}.native.json").write_bytes(native)
        (folder / f"{rev}.step").write_bytes(step)
        refs = {
            "native_sha256": sha256(native).hexdigest(),
            "step_sha256": sha256(step).hexdigest(),
        }
        saved = {
            "volume_mm3": 100000,
            "closed": True,
            "units": "mm",
            "parameter": {
                "value": width,
                "name": "ribThickness",
                "unit": "mm",
                "error": None,
            },
        }
        revisions[rev] = {**refs, "before": saved, "reopened": saved}
        geometry[rev] = {
            **refs,
            "native": f"{rev}.native.json",
            "step": f"{rev}.step",
            "unit": "mm",
            "solids": 1,
            "rib_mm": width,
            "mass_kg": 0.27,
            "volume_mm3": 100000,
        }
    report = json.dumps({"revisions": revisions}).encode()
    (folder / "native.json").write_bytes(report)
    path = folder / "geometry.json"
    path.write_text(
        json.dumps(
            {
                "native_design": json.loads(report),
                "native_report_sha256": sha256(report).hexdigest(),
                "solidcraft_verified": True,
                "revisions": geometry,
                "material": {"name": "样例", "rho_kg_m3": 2700, "rho_t_mm3": 2.7e-9},
            }
        ),
        encoding="utf-8",
    )
    return path


@pytest.mark.parametrize(
    "file", ["R04.native.json", "R05.step", "native.json", "geometry.json"]
)
def test_pending_never_promotes_or_accepts_changed_files(
    tmp_path: Path, file: str
) -> None:
    path = pending_files(tmp_path)
    result = inspect_pending(path)
    assert result["status"] == "pending_publication"
    assert result["budget_eligible"] is False and result["material_revision"] is None
    with pytest.raises(ValueError):
        PublishedMass.model_validate(result)
    if file == "geometry.json":
        doc = json.loads(path.read_bytes())
        doc["revisions"]["R04"]["mass_kg"] = 0.26
        path.write_text(json.dumps(doc), encoding="utf-8")
    else:
        target = tmp_path / file
        target.write_bytes(target.read_bytes() + b" ")
    with pytest.raises(ValueError):
        inspect_pending(path)
