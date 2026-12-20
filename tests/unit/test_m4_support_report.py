"""支承对照回归。仅显式启用时读取已归档的两次公开端盖实跑。"""

import json
import os
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from types import ModuleType

import pytest

HOLES = tuple(f"H{i:02}" for i in range(1, 9))
NSETS = "".join(f"*Nset, nset={h}\n{i},{i + 10}\n" for i, h in enumerate(HOLES, 1))
HEAD = NSETS + "*Elastic\n70000.,0.33\n*Step\n*Frequency\n6,\n"
END = "*Node File\nU\n*End Step\n"
EIGHT = (HEAD + "*Boundary\n" + "".join(f"{h},1,3\n" for h in HOLES) + END).encode()
FOUR = (HEAD + "*Boundary\nH01,1,3\nH03,1,3\nH05,1,3\nH07,1,3\n" + END).encode()


@pytest.fixture
def report(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    return import_module("m4_support_report")


def test_boundary_only_proof(report: ModuleType) -> None:
    assert report.compare_decks(EIGHT, FOUR) == {
        "only_boundary_changed": True,
        "removed_rows": ["H02,1,3", "H04,1,3", "H06,1,3", "H08,1,3"],
        "non_boundary_sha256": sha256((HEAD + END).encode()).hexdigest(),
    }
    assert (
        report._nsets(EIGHT)
        == report._nsets(FOUR)
        == {h: {i, i + 10} for i, h in enumerate(HOLES, 1)}
    )


@pytest.mark.parametrize(
    ("needle", "bad"),
    [
        (b"70000.", b"70001."),
        (b"2,12\n", b"2\n"),
        (b"U\n", b"U,RF\n"),
        (b"H03,1,3", b"H02,1,3"),
        (b"H03,1,3", b"H03,1,2"),
        (b"H03,1,3", b"H03,1,3\nH03,1,3"),
        (b"*End Step", b"*BOUNDARY\nH08,1,3\n*End Step"),
    ],
)
def test_other_changes_rejected(report: ModuleType, needle: bytes, bad: bytes) -> None:
    with pytest.raises(ValueError, match="INP"):
        report.compare_decks(EIGHT, FOUR.replace(needle, bad))


@pytest.mark.parametrize("bad", [b"2,2\n", b"2,11\n", b"2,12\n*Nset, nset=H02\n19\n"])
def test_ambiguous_nsets(report: ModuleType, bad: bytes) -> None:
    with pytest.raises(ValueError, match="节点重复|NSET"):
        report._nsets(FOUR.replace(b"2,12\n", bad))


type Modes = dict[int, tuple[float, dict[int, tuple[float, ...]]]]
WALLS = {"H01": {11, 101}, "H02": {21, 201}}
LABELS = {11, 101, 21, 201, 900}


@pytest.fixture
def modes() -> Modes:
    # 孔壁峰值在中间节点，模型峰值在孔外。标签不连续，最大分量与向量范数不同。
    return {
        i: (
            100.0 * i,
            {
                201: (3.0, -4.0, 0.0),
                11: (0.0, 0.0, 0.0),
                900: (0.0, 0.0, -10.0 * i),
                101: (0.0, 0.0, 0.0),
                21: (0.0, 1.0, 2.0),
            },
        )
        for i in range(1, 7)
    }


def test_per_mode_all_node_normalization(report: ModuleType, modes: Modes) -> None:
    peaks = report.mode_peaks(modes, LABELS, WALLS, ("H01",))
    assert peaks["fixed_nodes"] == 2
    assert peaks["fixed_dofs"] == 6
    assert peaks["fixed_max_raw_by_mode"] == {"H01": [0] * 6}
    assert peaks["released_max_relative"] == {"H02": [0.5 / i for i in range(1, 7)]}


@pytest.mark.parametrize("label", [11, 101])
def test_nonzero_before_normalization(
    report: ModuleType, modes: Modes, label: int
) -> None:
    modes[6][1][label] = (0.0, 1e-300, 0.0)
    with pytest.raises(ValueError, match="第 6 阶 H01"):
        report.mode_peaks(modes, LABELS, WALLS, ("H01",))


@pytest.mark.parametrize(
    "bad", ["missing_mode", "missing_node", "nan", "short", "zero"]
)
def test_invalid_fields(report: ModuleType, modes: Modes, bad: str) -> None:
    disp = modes[3][1]
    if bad == "missing_mode":
        del modes[3]
    elif bad == "missing_node":
        del disp[201]
    elif bad == "nan":
        disp[21] = (float("nan"), 0.0, 0.0)
    elif bad == "short":
        disp[101] = (0.0, 0.0)
    else:
        disp.update(dict.fromkeys(LABELS, (0.0, 0.0, 0.0)))
    with pytest.raises(ValueError, match="FRD"):
        report.mode_peaks(modes, LABELS, WALLS, ("H01",))


@pytest.mark.skipif(
    os.environ.get("VE_CE_SUPPORT_REGRESSION") != "1",
    reason="指定公开件实跑包和固定参考解释器的只读回归",
)
def test_public_r05_readonly(report: ModuleType) -> None:
    import numpy as np
    import pyvista as pv

    work = (
        Path(__file__).resolve().parents[3]
        / "outputs/Vibe-Engineering-CE/Fixed-Conditions/candidate"
    )
    eight = work / "proposals/P0001/jobs/d017c3e760cbc3ec/review"
    four = work / "validation/P0001/1962c372e916918f/review"
    data = report.compare(
        eight,
        four,
        "R01w3zf7t",
        "Rfukhnj88",
        "8b0f02b60a44444143d5a80bcf0fefca2df0fbd58fede333319b55d7cf30639f",
        "798f3c0e5533ed996e131566e51345d2a66c4e9208f140d21d73004bb90f79e2",
    )
    assert data["inp_comparison"]["non_boundary_sha256"] == (
        "73caffdf15d32c30749c72f2359a0e9c5feff0a5bee13a1ab6a89a0cc40f1d49"
    )
    assert (data["nodes"], data["elements"]) == (10647, 5264)
    for i, hole in enumerate(HOLES, 1):
        info = data["holes"][hole]
        assert info["cad_faces"] == [44 + i]
        assert (info["corners"], info["midpoints"], info["side_count"]) == (
            (49, 125, 76) if i in (1, 3, 4, 6) else (50, 128, 78)
        )
    for key, fixed, count in (("eight", HOLES, 1408), ("four", HOLES[::2], 704)):
        case = data[key]
        assert (case["fixed_nodes"], case["fixed_dofs"]) == (count, 3 * count)
        assert case["fixed_max_raw_by_mode"] == {h: [0] * 6 for h in fixed}
    assert data["eight"]["released_max_relative"] == {}
    reference = {
        "H02": [
            0.175915057362,
            0.811854209857,
            0.156758046226,
            0.831596156122,
            0.791498582703,
            0.341772926715,
        ],
        "H04": [
            0.182258669324,
            0.832285821224,
            0.828700176581,
            0.157426130689,
            0.783960217258,
            0.521395831751,
        ],
        "H06": [
            0.178577292074,
            0.827896639690,
            0.172819282090,
            0.825210384789,
            0.785821341235,
            0.342533489825,
        ],
        "H08": [
            0.178117924817,
            0.809749334070,
            0.832474263020,
            0.171416278904,
            0.794512296441,
            0.527901665240,
        ],
    }
    # 独立以归一化 VTU 场、冻结网格中的节点标签交叉检验 FRD 峰值。
    supports = json.loads((four / "source/mesh.json").read_bytes())["supports"]
    (path,) = (four / "jobs/J20261219-001/results").glob("*.vtu")
    grid = pv.read(path)
    actual = data["four"]["released_max_relative"]
    assert actual.keys() == reference.keys()
    for hole, golden in reference.items():
        mask = np.isin(grid.point_data["node_label"], supports[hole])
        vtu = [
            np.linalg.norm(grid.point_data[f"MODE_{mode}"][mask], axis=1).max()
            for mode in range(1, 7)
        ]
        assert actual[hole] == pytest.approx(golden, abs=1e-12)
        assert actual[hole] == pytest.approx(vtu, abs=1e-12)
