"""仅检验 M0 固定件规则。OCC 导出、回读由独立 Gmsh Python 实测。"""

import importlib.util
import math
import sys
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "m0_geometry.py"
MM = (
    b"#3 = GLOBAL_UNIT_ASSIGNED_CONTEXT((#4,#5,#6));\n"
    b"#4 = ( LENGTH_UNIT() NAMED_UNIT(*) SI_UNIT(.MILLI.,.METRE.) );"
)


@pytest.fixture(scope="module")
def geometry() -> ModuleType:
    initial = sys.modules.get("gmsh")
    spec = importlib.util.spec_from_file_location("m0_geometry", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert sys.modules.get("gmsh") is initial
    return module


def test_nominal_volume_and_mass(geometry: ModuleType) -> None:
    assert geometry.REVISIONS == {"R04": 4, "R05": 5}
    a, b = (geometry.theoretical_volume(w) for w in (4, 5))
    assert a == pytest.approx(66955.322106881, abs=1e-7)
    assert b == pytest.approx(68011.322106881, abs=1e-7)
    assert b - a == pytest.approx(1056)
    assert (b - a) * geometry.DENSITY / 1e9 == pytest.approx(0.0028512)


def test_clockwise_from_positive_y(geometry: ModuleType) -> None:
    assert geometry.axis(0) == pytest.approx((0, 1))
    assert geometry.axis(2) == pytest.approx((1, 0))
    h04 = tuple(50 * c for c in geometry.axis(3))
    assert h04 == pytest.approx((35.3553390593, -35.3553390593))


def test_mm_declaration_must_be_referenced_and_unambiguous(
    geometry: ModuleType,
) -> None:
    assert geometry.check_step_unit(MM) == "mm"
    for payload in (
        b"",
        MM.replace(b".MILLI.", b"$"),
        MM.replace(b"(#4,", b"(#40,"),
        MM + b"#7=(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT($,.METRE.));",
    ):
        with pytest.raises(ValueError, match="单位"):
            geometry.check_step_unit(payload)


def corners(index: int, width: int) -> list[tuple[float, float, float]]:
    angle = math.radians(67.5 - 45 * index)
    direction = complex(math.cos(angle), math.sin(angle))
    vertices = [
        direction * complex(radius, side)
        for radius in (18, 40)
        for side in (-width / 2, width / 2)
    ]
    return [(p.real, p.imag, 12.0) for p in reversed(vertices)]


@pytest.mark.parametrize("width", [4, 5])
def test_recover_all_rib_positions_and_widths(geometry: ModuleType, width: int) -> None:
    for i in range(8):
        index, measured = geometry.measure_rib(corners(i, width), width)
        assert index == i
        assert measured == pytest.approx(width, abs=1e-10)


def test_reject_wrong_revision_missing_corner_or_height(geometry: ModuleType) -> None:
    points = corners(7, 4)
    x, y, _ = points[0]
    for malformed in (
        corners(7, 5),
        points[:-1],
        [points[1], *points[1:]],
        [(x, y, 11.9), *points[1:]],
        [(x + 0.1, y, 12), *points[1:]],
    ):
        with pytest.raises(ValueError):
            geometry.measure_rib(malformed, 4)


def test_reject_existing_output_before_loading_gmsh(
    geometry: ModuleType, tmp_path: Path
) -> None:
    output = tmp_path / "端盖 旧版"
    output.mkdir()
    step = output / "R04.step"
    step.write_bytes(b"keep")
    with pytest.raises(FileExistsError):
        geometry.generate(output)
    assert step.read_bytes() == b"keep"
    assert list(output.iterdir()) == [step]


def test_guard_default_workspace(
    geometry: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(geometry, "SCRIPT", tmp_path / "scripts" / SCRIPT.name)
    with pytest.raises(ValueError, match="工作区"):
        geometry.generate(tmp_path / "workspace" / "mock")
    assert not (tmp_path / "workspace").exists()
