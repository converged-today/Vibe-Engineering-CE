"""AC-034 夹紧过渡加密。固定反例、分层尺度、合计预算及原始位移。"""

import json
import math
from hashlib import sha256
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_clamp import _native, _settings, _solve
from test_clamp_graded import _flange
from vibe_engineering.solver import clamp
from vibe_engineering.solver import clamp_balanced as balanced
from vibe_engineering.solver.clamp_graded import _profile
from vibe_engineering.solver.model_input import MAX_ELEMENTS, MAX_NODES
from vibe_engineering.solver.step_source import InvalidStep


@pytest.mark.parametrize("size", [0.0, -1.0, math.inf, math.nan])
def test_requires_positive_finite_size(size: float) -> None:
    with pytest.raises(InvalidStep, match="尺寸"):
        balanced.generate(None, size)


@pytest.mark.parametrize("tags", [[], [7], [7, 8, 9]])
def test_requires_exactly_two_bodies(tags: list[int]) -> None:
    model = SimpleNamespace(getEntities=lambda dim: [(dim, tag) for tag in tags])
    with pytest.raises(InvalidStep, match="两个独立实体"):
        balanced.generate(SimpleNamespace(model=model), 2.0)


@pytest.mark.parametrize("eccentric", [True, False])
def test_rejects_eccentric_bore_or_shared_faces(eccentric: bool) -> None:
    model = _flange(eccentric)
    model.getEntities = lambda dim: [(dim, 7), (dim, 8)]
    with pytest.raises(InvalidStep, match="同轴" if eccentric else "共用面"):
        balanced.generate(SimpleNamespace(model=model), 1.0)


@pytest.mark.parametrize("h", [0.37, 0.93, 1.75, 4.0, 12.0])
def test_contact_and_bore_layers_on_short_and_long_spans(h: float) -> None:
    p = _profile(_flange(), 7)
    g = balanced._grid(p, h)
    assert g.sectors >= 18 and g.sectors % 2 == 0
    assert math.tau * p.inner / g.sectors <= h / 2.75
    assert math.tau * p.outer / g.sectors <= 2 * h
    r, z = g.radial, g.axial
    assert (r[0], r[g.hub], r[-1]) == (p.inner, p.hub, p.outer)
    assert (z[0], z[g.shoulder], z[-1]) == (0, p.shoulder, p.height)
    for layers, count, first in (
        (r[: g.hub + 1], 4, h / 3),
        (z[: g.shoulder + 1], 3, h / 3),
        (r[g.hub :], 4, 0.75 * h),
        (z[: g.shoulder - 1 : -1], 4, 0.75 * h),
    ):
        widths = [abs(b - a) for a, b in pairwise(layers)]
        assert len(widths) >= count and min(widths) > 0
        span = abs(layers[-1] - layers[0])
        assert sum(widths) == pytest.approx(span)
        assert widths[0] == pytest.approx(min(first, span / count))
        assert sum(widths[1:]) / (len(widths) - 1) <= 1.5 * h + 1e-10


def test_count_transition_does_not_move_the_first_layer_abruptly() -> None:
    span = 11.0
    # 过渡区恰好放下五层。减小 h 后在首层以外新增一层。
    h = span / (0.75 + 5 * 1.5)
    coarse, fine = [
        balanced._layers(span, size, first=0.75 * size, minimum=4)
        for size in (h, h - 1e-6)
    ]
    assert len(fine) == len(coarse) + 1
    assert coarse[1] - fine[1] == pytest.approx(0.75e-6)
    assert coarse[-1] == fine[-1] == span


def test_dimensionless_grading_scales_with_the_geometry() -> None:
    p = _profile(_flange(), 7)
    q = p._replace(inner=20, hub=50, outer=90, shoulder=20, height=60)
    a, b = balanced._grid(p, 0.73), balanced._grid(q, 7.3)
    assert (a.nodes, a.elements, a.sectors) == (b.nodes, b.elements, b.sectors)
    assert b.radial == pytest.approx([r * 10 for r in a.radial])
    assert b.axial == pytest.approx([z * 10 for z in a.axial])


@pytest.mark.parametrize("budget", ["MAX_NODES", "MAX_ELEMENTS"])
def test_rejects_combined_budget_before_writing_either_solid(
    monkeypatch: pytest.MonkeyPatch, budget: str
) -> None:
    p = _profile(_flange(), 7)
    q = p._replace(solid=8, height=7.5, cylinders=(31, 32, 33), planes=(34, 35, 36))
    model = SimpleNamespace(getEntities=lambda dim: [(dim, 7), (dim, 8)])
    monkeypatch.setattr(balanced, "_profile", lambda model, tag: p if tag == 7 else q)
    grids = [balanced._grid(profile, 1.0) for profile in (p, q)]
    count = sum(g.nodes if budget == "MAX_NODES" else g.elements for g in grids)
    monkeypatch.setattr(balanced, budget, count - 1)
    with pytest.raises(InvalidStep, match="预算"):
        balanced.generate(SimpleNamespace(model=model), 1.0)


def test_tiny_sizes_fail_before_allocating_layers() -> None:
    with pytest.raises(InvalidStep, match="预算"):
        balanced._grid(_profile(_flange(), 7), math.ulp(0.0))
    with pytest.raises(InvalidStep, match="预算"):
        balanced._layers(1e7, 0.1, first=0.075, minimum=4)


def test_worker_never_falls_back_or_replaces_prior_mesh(tmp_path: Path) -> None:
    with pytest.raises(InvalidStep, match="法兰"):
        _native(tmp_path, "clamp-pads", profile="clamp-balanced")
    with pytest.raises(InvalidStep, match="预算"):
        _native(tmp_path, size=1.15, profile="clamp-balanced")
    old = _native(tmp_path, size=1.6, profile="clamp-graded")
    new = _native(tmp_path, size=1.6, profile="clamp-balanced")
    assert old[0].mesh_id != new[0].mesh_id and old[1] != new[1]
    assert _native(tmp_path, size=1.6, profile="clamp-graded") == old


@pytest.mark.parametrize("sizes", [(2.0, 1.8, 1.6), (1.4, 1.3, 1.2)])
def test_b9r2_clamp_flange_counterexamples(
    tmp_path: Path, sizes: tuple[float, float, float]
) -> None:
    """原 STEP、原工况、原区域和门限，两步真实求解。"""
    previous: dict[str, float] = {}
    nodes = elements = sectors = 0
    for size in sizes:
        mesh = _native(tmp_path, size=size, profile="clamp-balanced")
        summary = mesh[0]
        assert summary.strategy == "clamp-balanced"
        assert summary.requested_size_mm == summary.size_mm == size
        identity = [
            "step-v6-clamp-balanced",
            summary.gmsh_version,
            summary.input_sha256,
            size,
            1,
            5,
        ]
        assert (
            summary.mesh_id == sha256(json.dumps(identity).encode("ascii")).hexdigest()
        )
        assert nodes < summary.nodes <= MAX_NODES
        assert elements < summary.elements <= MAX_ELEMENTS
        nodes, elements = summary.nodes, summary.elements
        assert summary.min_quality >= 0.01 and summary.min_det_jac > 0
        assert 1 <= summary.worst_element <= elements
        candidate = clamp.detect(*mesh)
        assert [(pair.master_face, pair.slave_face) for pair in candidate.pairs] == [
            (3, 9)
        ]
        work = tmp_path / summary.mesh_id
        work.mkdir()
        run = _solve(work, mesh, _settings(candidate))
        link = run.model.links[0]
        assert sectors < len(link.first) == len(link.second)
        sectors = len(link.first)
        (probe,) = [
            n
            for n in link.first
            if math.dist(run.deck.points[n - 1], (3.2, 0, 9)) < 1e-8
        ]
        assert sum(probe in cell for _, cell in run.deck.cells) == 4
        report = clamp.precision(run.path, run.model, run.deck)
        assert f"节点 {probe} 原值" in str(report["details"])
        metrics = report["metrics"]
        assert isinstance(metrics, list)
        current = {m["key"]: m["value"] for m in metrics}
        assert current["peak"] == run.result.max_displacement_mm
        assert max(run.result.preload.balance_error, run.result.balance_error) <= 0.001
        if previous:
            for key in ("peak", "head_peak", "probe", "area", "contact", "axial"):
                limit = 0.01 if key in ("contact", "axial") else 0.05
                assert abs(previous[key] - current[key]) <= limit * current[key]
            delta = [
                current[key] - previous[key]
                for key in ("probe_x", "probe_y", "probe_z")
            ]
            assert math.hypot(*delta) <= 0.05 * current["probe"]
        previous = current
