"""AC-034 单级凸台法兰的分层、预算、拓扑和固定反例回归。"""

import math
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_clamp import _native, _settings, _solve
from vibe_engineering.solver import clamp
from vibe_engineering.solver import clamp_graded as graded
from vibe_engineering.solver.model_input import MAX_ELEMENTS, MAX_NODES
from vibe_engineering.solver.step_source import InvalidStep


@pytest.mark.parametrize("size", [0.0, -1.0, math.inf, math.nan])
def test_size_checked_before_entering_kernel(size: float) -> None:
    with pytest.raises(InvalidStep, match="尺寸"):
        graded.generate(None, size)


@pytest.mark.parametrize("count", [0, 1, 3])
def test_requires_two_independent_solids(count: int) -> None:
    api = SimpleNamespace(
        model=SimpleNamespace(
            getEntities=lambda dim: [(dim, i + 1) for i in range(count)]
        )
    )
    with pytest.raises(InvalidStep, match="两个独立实体"):
        graded.generate(api, 2.0)


def _flange(eccentric: bool = False) -> SimpleNamespace:
    # 沿 +Y 的异尺寸法兰，实体面序号与 STEP 样件不同。
    planes = {16: (7, 11), 21: (19, 2), 3: (4, 9)}
    walls = {5: (2, 11), 13: (4, 7), 1: (19, 9)}
    radii = {2: 2.0, 11: 2.0, 7: 5.0, 4: 5.0, 19: 9.0, 9: 9.0}
    levels = {16: 0.0, 21: 6.0, 3: 2.0}

    def boundary(
        items: list[tuple[int, int]], **options: bool
    ) -> list[tuple[int, int]]:
        ((dim, tag),) = items
        if dim == 3:
            return [(2, i) for i in (*planes, *walls)]
        if dim == 2:
            if tag in planes:
                return [(1, i) for i in planes[tag]]
            return [(1, i) for i in (*walls[tag], 100 + tag, 100 + tag)]
        return [(0, tag), (0, tag)]

    def kind(dim: int, tag: int) -> str:
        if dim == 2:
            return "Plane" if tag in planes else "Cylinder"
        return "Circle" if tag in radii else "Line"

    def center(dim: int, tag: int) -> tuple[float, float, float]:
        face = (
            tag if dim == 2 else next(i for i, rings in planes.items() if tag in rings)
        )
        dx = 0.1 if eccentric and dim == 1 and tag in (2, 11) else 0.0
        return (6 + dx, 7 + levels[face], 4.0)

    occ = SimpleNamespace(
        getCenterOfMass=center, getMass=lambda dim, tag: math.tau * radii[tag]
    )
    return SimpleNamespace(occ=occ, getBoundary=boundary, getType=kind)


def test_classifies_annuli_by_topology_and_rejects_offset_bore() -> None:
    profile = graded._profile(_flange(), 7)
    assert profile.axis == (0, 1, 0) and profile.origin == (6, 7, 4)
    assert profile.cylinders == (5, 13, 1) and profile.planes == (16, 3, 21)
    assert (profile.inner, profile.hub, profile.outer) == (2, 5, 9)
    with pytest.raises(InvalidStep, match="同轴"):
        graded._profile(_flange(eccentric=True), 7)


@pytest.mark.parametrize("size", [0.7, 1.0, 1.5, 3.0, 6.0])
def test_transition_includes_both_step_boundaries(size: float) -> None:
    p = graded._profile(_flange(), 7)
    g = graded._grid(p, size)
    assert g.sectors % 2 == 0 and g.sectors >= 18
    assert math.tau * p.inner / g.sectors <= size / 2.75
    assert math.tau * p.outer / g.sectors <= 2 * size
    for levels, step, lo, mid, hi in (
        (g.radial, g.hub, p.inner, p.hub, p.outer),
        (g.axial, g.shoulder, 0.0, p.shoulder, p.height),
    ):
        assert (levels[0], levels[step], levels[-1]) == pytest.approx((lo, mid, hi))
        assert all(a < b for a, b in pairwise(levels))
        if mid - lo > 2 * size / 3:
            assert levels[1] - lo == pytest.approx(size / 3)


@pytest.mark.parametrize("budget", ["MAX_ELEMENTS", "MAX_NODES"])
def test_combined_budget_checked_before_writing_first_body(
    monkeypatch: pytest.MonkeyPatch, budget: str
) -> None:
    p = graded._profile(_flange(), 7)
    q = p._replace(solid=8, cylinders=(31, 32, 33), planes=(34, 35, 36))
    api = SimpleNamespace(
        model=SimpleNamespace(getEntities=lambda dim: [(dim, 7), (dim, 8)])
    )
    monkeypatch.setattr(graded, "_profile", lambda model, tag: p if tag == 7 else q)
    g = graded._grid(p, 2.0)
    limit = g.elements if budget == "MAX_ELEMENTS" else g.nodes
    monkeypatch.setattr(graded, budget, 2 * limit - 1)
    with pytest.raises(InvalidStep, match="预算"):
        graded.generate(api, 2.0)


def test_no_implicit_fallback_for_other_shapes_or_over_budget(tmp_path: Path) -> None:
    with pytest.raises(InvalidStep, match="法兰"):
        _native(tmp_path, "clamp-pads", profile="clamp-graded")
    with pytest.raises(InvalidStep, match="预算"):
        _native(tmp_path, size=1.3, profile="clamp-graded")


def test_b9_counterexample_with_graded_solid_mesh(tmp_path: Path) -> None:
    """三次独立实算。同一物理点、两步平衡、未经平滑的原始峰值。"""
    previous: dict[str, float] = {}
    nodes = elements = count = 0
    for size in (1.6, 1.5, 1.4):
        bundle = _native(tmp_path, size=size, profile="clamp-graded")
        summary = bundle[0]
        assert summary.strategy == "clamp-graded"
        assert (
            nodes < summary.nodes <= MAX_NODES
            and elements < summary.elements <= MAX_ELEMENTS
        )
        assert summary.min_quality >= 0.01 and summary.min_det_jac > 0
        assert 1 <= summary.worst_element <= summary.elements
        nodes, elements = summary.nodes, summary.elements
        work = tmp_path / summary.mesh_id
        work.mkdir()
        candidate = clamp.detect(*bundle)
        assert [(p.master_face, p.slave_face) for p in candidate.pairs] == [(3, 9)]
        case = _solve(work, bundle, _settings(candidate))
        link = case.model.links[0]
        assert count < len(link.first) == len(link.second)
        count = len(link.first)
        assert count % 2 == 0
        for rim, z in ((link.first, 9.0), (link.second, -9.0)):
            assert all(
                math.hypot(*case.deck.points[i - 1][:2]) == pytest.approx(3.2)
                and case.deck.points[i - 1][2] == pytest.approx(z)
                for i in rim
            )
        (node,) = [
            i
            for i in link.first
            if math.dist(case.deck.points[i - 1], (3.2, 0.0, 9.0)) < 1e-8
        ]
        assert sum(node in cell for _, cell in case.deck.cells) == 4
        report = clamp.precision(case.path, case.model, case.deck)
        assert f"节点 {node} 原值" in str(report["details"])
        metrics = report["metrics"]
        assert isinstance(metrics, list)
        current = {m["key"]: m["value"] for m in metrics}
        assert current["peak"] == case.result.max_displacement_mm
        assert (
            max(case.result.preload.balance_error, case.result.balance_error) <= 0.001
        )
        if previous:
            for key in ("peak", "head_peak", "probe", "area", "contact", "axial"):
                limit = 0.01 if key in ("contact", "axial") else 0.05
                assert abs(previous[key] - current[key]) <= limit * current[key]
            delta = [
                current["probe_" + axis] - previous["probe_" + axis] for axis in "xyz"
            ]
            assert math.hypot(*delta) <= 0.05 * current["probe"]
        previous = current
