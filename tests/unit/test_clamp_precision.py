"""定点位移插值和孔边加密的边界检查，无需本机求解程序。"""

import math
from types import SimpleNamespace

import pytest
from vibe_engineering.solver import clamp_meshing
from vibe_engineering.solver.clamp_precision import _probe
from vibe_engineering.solver.joint_schema import Link
from vibe_engineering.solver.model_input import MAX_NODES, Vector
from vibe_engineering.solver.step_source import InvalidStep


def _link() -> Link:
    return Link(
        id="one",
        origin_mm=[5, -3, 7],
        axis=[0, 0, 1],
        first=[4, 2, 1, 3],
        second=[5, 6, 7, 8],
        stiffness=[1] * 6,
    )


def test_probe_interpolates_components_by_angle_before_norm() -> None:
    # 角度 -30°、60° 跨过 +X。圆边参数的权重为 1/3，与弦或最近点不同。
    angles = [math.radians(t) for t in (-30, 60, 150, 240)]
    points = [(5 + 2 * math.cos(t), -3 + 2 * math.sin(t), 4.0) for t in angles]
    u: dict[int, Vector] = {
        1: (3.0, -2.0, 1.0),
        2: (-3.0, 4.0, -10.0),
        3: (4.0, 2.0, 8.0),
        4: (1.0, 5.0, 3.0),
    }
    vector, detail = _probe(_link(), points, u)
    assert vector == pytest.approx((1, 0, -8 / 3))
    assert "+X" in detail and "(7, -3, 4)" in detail and "节点 1、2" in detail


def test_probe_switches_reference_for_axial_x() -> None:
    link = _link()
    link.axis = [-1.0, 0.0, 0.0]
    points = [
        (9.0, -3.0 + 2 * math.cos(t), 7.0 + 2 * math.sin(t))
        for t in (math.pi, math.pi / 2, 0.0, -math.pi / 2)
    ]
    vector, detail = _probe(link, points, {3: (1.0, -2.0, 3.0)})
    assert vector == (1.0, -2.0, 3.0)
    assert "+Y" in detail and "(9, -1, 7)" in detail and "节点 3 原值" in detail


@pytest.mark.parametrize("bad", ["radius", "height", "direction", "missing", "repeat"])
def test_probe_rejects_wrong_rim(bad: str) -> None:
    link = _link()
    points: list[Vector] = [
        (6.0, -3.0, 4.0),
        (5.0, -2.0, 4.0),
        (4.0, -3.0, 4.0),
        (5.0, -4.0, 4.0),
    ]
    if bad == "radius":
        points[0] = (7.0, -3.0, 4.0)
    elif bad == "height":
        points[3] = (5.0, -4.0, 5.0)
    elif bad == "direction":
        link.axis = [0.0, 0.0, -1.0]
    elif bad == "repeat":
        link.first = [1, 1, 2, 3]
    else:
        link.first = []
    with pytest.raises(ValueError, match="圆边"):
        _probe(link, points, {})


@pytest.mark.parametrize("size", [0.0, -1.0, float("nan"), float("inf")])
def test_invalid_mesh_size_does_not_enter_gmsh(size: float) -> None:
    with pytest.raises(InvalidStep, match="尺寸"):
        clamp_meshing.generate(None, size)


def test_mesher_refuses_node_overrun_before_surface_generation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[int] = []
    mesh = SimpleNamespace(generate=calls.append, getMaxNodeTag=lambda: MAX_NODES + 1)
    api = SimpleNamespace(
        model=SimpleNamespace(mesh=mesh, getEntities=lambda dim: [(dim, 1), (dim, 2)]),
        option=SimpleNamespace(setNumber=lambda *_: None),
    )
    monkeypatch.setattr(clamp_meshing, "_refine", lambda *_: [])
    with pytest.raises(InvalidStep, match="节点预算"):
        clamp_meshing.generate(api, 2.0)
    assert calls == [1]
