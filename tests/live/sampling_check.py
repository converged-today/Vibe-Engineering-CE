"""用 M0 的 NumPy、PyVista 环境显式执行。无求解器调用。"""

import importlib
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import pyvista as pv


@pytest.fixture
def sampling(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    return importlib.import_module("m0_sampling_check")


def grid() -> Any:
    return pv.UnstructuredGrid(
        np.array([10, *range(10)]),
        np.array([pv.CellType.QUADRATIC_TETRA]),
        np.array(
            [
                [0, 0, 0],
                [4, 0, 0],
                [0, 6, 0],
                [0, 0, 8],
                [2, 0, 0],
                [2, 3, 0],
                [0, 3, 0],
                [0, 0, 4],
                [2, 0, 4],
                [0, 3, 4],
            ],
            dtype=float,
        ),
    )


def polynomial(points: np.ndarray) -> np.ndarray:
    x, y, z = points.T
    values = np.stack((x * x + y * z, 2 * x * y + z * z - 1, x * z + y * y + 3), axis=1)
    return values[:, :, None] * np.arange(1, 7)


def test_lagrange_polynomial(sampling: Any) -> None:
    g = grid()
    sites = np.array([[0.14, 0.05, 0], [0.5, 0.5, 1], [2, 3, 0], [4, 0, 0], [0, 0, 8]])
    np.testing.assert_allclose(
        sampling.volume_sample(g, polynomial(g.points), sites),
        polynomial(sites),
        atol=1e-12,
    )


def test_sites_and_ambiguity(sampling: Any) -> None:
    xyz = sampling.coordinates(0, 0)
    assert len(xyz) == 2264 and len(sampling.coordinates(1, 0)) == 2248
    assert set(map(tuple, xyz)) == set(map(tuple, -xyz))
    g = grid()
    with pytest.raises(ValueError, match="未覆盖"):
        sampling.volume_sample(g, polynomial(g.points), np.array([[0.0, 0.0, -0.0001]]))
    with pytest.raises(ValueError, match="三向六阶"):
        sampling.volume_sample(g, polynomial(g.points)[:, :, :5], xyz)
    g.points[4, 1] += 0.001
    with pytest.raises(ValueError, match="曲边"):
        sampling.volume_sample(g, polynomial(g.points), xyz)
