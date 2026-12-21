"""AC-034。单元编号、直边质量与面拓扑的只读核验。"""

import json
import math
from hashlib import sha256
from typing import Any

import pytest
from vibe_engineering.solver.mesh_quality import from_inp, from_worker, validate_report

# 非等边直角四面体。在正四面体参考系下 SICN = sqrt(2/3)。
_XYZ = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)]
_Q = math.sqrt(2 / 3)
_NODES = [1, 2, 3, 4]
_COORDS = [x for p in _XYZ for x in p]
_INP = b"""*NODE
1,0,0,0
2,1,0,0
3,0,1,0
4,0,0,1
*ELEMENT,TYPE=C3D4,ELSET=SOLID
1,1,2,3,4
"""


def _mapping(data: bytes, sides: list[tuple[int, int, int]]) -> dict[str, Any]:
    return {
        "schema": 1,
        "mesh_sha256": sha256(data).hexdigest(),
        "faces": [
            {"id": i, "body": body, "kind": "Plane", "sides": [[e, s]]}
            for i, (body, e, s) in enumerate(sides, 1)
        ],
    }


def _top(data: bytes) -> bytes:
    return json.dumps(_mapping(data, [(1, 1, s) for s in range(1, 5)])).encode()


def _unit() -> dict[str, Any]:
    return from_inp(_INP, _top(_INP))


def test_interior_cell_and_coincident_bodies() -> None:
    # 1 号单元不在面映射中，单元 6 与它坐标完全相同但属于另一实体。
    data = b"""*NODE
1,0,0,0
2,1,0,0
3,0,1,0
4,0,0,1
5,0,0,-1
6,0,-1,0
7,1,1,1
8,-1,0,0
9,0,0,0
10,1,0,0
11,0,1,0
12,0,0,1
*ELEMENT,TYPE=C3D4,ELSET=SOLID
1,1,2,3,4
2,1,3,2,5
3,1,2,4,6
4,2,3,4,7
5,1,4,3,8
6,9,10,11,12
"""
    sides = [(1, e, s) for e in range(2, 6) for s in range(2, 5)]
    sides.extend((2, 6, s) for s in range(1, 5))
    topo = _mapping(data, sides)
    report = from_inp(data, json.dumps(topo).encode())
    validate_report(report)
    assert [c["body"] for c in report["cells"]] == [1, 1, 1, 1, 1, 2]
    assert [c["id"] for c in report["cells"]] == list(range(1, 7))
    assert report["cells"][0]["min_sicn"] == pytest.approx(_Q)
    assert report["cells"][0]["det_jac_mm3"] == 1
    assert report["cells"][0]["edge_ratio"] == pytest.approx(math.sqrt(2))
    for bad in (
        [(1, 1, 1), *sides[1:]],
        sides[:-1],
        sides[:-4],
        [(2, 2, 2), *sides[1:]],
        [(1, e, s) for _, e, s in sides],
        [(3 - b, e, s) for b, e, s in sides],
    ):
        with pytest.raises(ValueError):
            from_inp(data, json.dumps(_mapping(data, bad)).encode())


@pytest.mark.parametrize("width", [4, 10])
def test_global_export_order_shared_labels_and_unused_node(width: int) -> None:
    # 体 2 的单元先出现，两体复用一组乱序 Gmsh 标签，另有一个未使用节点。
    points = [
        *_XYZ,
        (0.5, 0, 0),
        (0.5, 0.5, 0),
        (0, 0.5, 0),
        (0, 0, 0.5),
        (0.5, 0, 0.5),
        (0, 0.5, 0.5),
    ][:width]
    tags = [17, 2, 45, 6, 13, 31, 44, 28, 24, 18][:width]
    coords = [x for p in points for x in p]
    row = tags[:8] + tags[8:][::-1]
    native = from_worker(
        [*tags, 99], [*coords, 2, 2, 2], row * 2, [2, 1], width, [_Q, _Q]
    )
    validate_report(native)
    ids = [sorted(tags).index(n) + 1 for n in tags]
    assert native["element_type"] == f"C3D{width}"
    assert len(native["points"]) == 2 * width
    assert native["cells"][0]["nodes"] == [n + width for n in ids]
    assert native["cells"][1]["nodes"] == ids
    assert [c["body"] for c in native["cells"]] == [2, 1]
    for cell in native["cells"]:
        assert [tuple(native["points"][n - 1][1:]) for n in cell["nodes"]] == points
    text = ["*NODE", *[",".join(map(str, p)) for p in native["points"]]]
    text.append(f"*ELEMENT,TYPE=C3D{width},ELSET=SOLID")
    text.extend(",".join(map(str, [c["id"], *c["nodes"]])) for c in native["cells"])
    data = ("\n".join(text) + "\n").encode()
    sides = [(b, 3 - b, s) for b in (1, 2) for s in range(1, 5)]
    rebuilt = from_inp(data, json.dumps(_mapping(data, sides)).encode())
    validate_report(rebuilt)
    for cell in rebuilt["cells"]:
        assert cell["min_sicn"] == pytest.approx(_Q)
        cell["min_sicn"] = _Q
    assert rebuilt == native
    if width == 10:
        with pytest.raises(ValueError, match="中间节点"):
            from_worker(tags, coords, tags, [1], 10, [_Q])
        native["points"][ids[-1] - 1][2] += 1e-4
        with pytest.raises(ValueError, match="中间节点"):
            validate_report(native)


@pytest.mark.parametrize(
    ("height", "det", "ratio", "q"),
    [
        (-1, -1, math.sqrt(2), -_Q),
        (0, 0, None, 0.0),
        (0.001, 0.001, math.sqrt(2) / 0.001, 6e-3 / math.sqrt((6 + 3e-6) * (2 + 4e-6))),
        (
            0.05,
            0.05,
            math.sqrt(2) / 0.05,
            0.3 / math.sqrt((6 + 3 * 0.05**2) * (2 + 4 * 0.05**2)),
        ),
    ],
)
def test_rejected_and_warned_are_locatable(
    height: float, det: float, ratio: float | None, q: float
) -> None:
    native = from_worker(_NODES, [*_COORDS[:-1], height], _NODES, [1], 4, [q])
    data = _INP.replace(b"4,0,0,1", f"4,0,0,{height}".encode())
    for report in (native, from_inp(data, _top(data))):
        validate_report(json.loads(json.dumps(report, allow_nan=False)))
        (c,) = report["cells"]
        assert (c["id"], c["body"], c["nodes"]) == (1, 1, _NODES)
        assert c["min_sicn"] == pytest.approx(q)
        assert c["det_jac_mm3"] == det
        if ratio is None:
            assert c["edge_ratio"] is None
        else:
            assert c["edge_ratio"] == pytest.approx(ratio)
        assert c["min_sicn"] < 0.1
        assert (c["min_sicn"] < 0.01 or c["det_jac_mm3"] <= 0) == (height != 0.05)


def test_regular_and_flat_with_nonzero_edges() -> None:
    xyz = [0, 0, 0, 1, 1, 0, 0, 1, 1, 1, 0, 1]
    c = from_worker(_NODES, xyz, _NODES, [1], 4, [1.0])["cells"][0]
    assert c["det_jac_mm3"] == 2 and c["edge_ratio"] == 1
    flat = from_worker(_NODES, [*_COORDS[:9], 1, 1, 0], _NODES, [1], 4, [0.0])
    validate_report(flat)
    assert flat["cells"][0]["det_jac_mm3"] == 0
    assert flat["cells"][0]["edge_ratio"] == pytest.approx(math.sqrt(2))


def test_gmsh_4152_sliver_sample() -> None:
    # quality-sliver.step，2 mm，二阶，第 3 次尝试。Gmsh 标签 1369 对应全网格单元 595。
    # 单独抽出这一个单元，局部导出编号重新从 1 开始。
    tags = [10, 1328, 14, 1462, 1329, 2531, 1333, 2525, 2526, 2532]
    xyz = [
        (10.005, 8.0, 8.0),
        (10.005, 7.0, 9.0),
        (10.0, 8.0, 10.0),
        (10.002490453456796, 7.396354612304787, 8.614671286825274),
        (10.005, 7.5, 8.5),
        (10.002500000000001, 7.5, 9.5),
        (10.002500000000001, 8.0, 9.0),
        (10.003745226728398, 7.6981773061523935, 8.307335643412637),
        (10.001245226728397, 7.6981773061523935, 9.307335643412637),
        (10.003745226728398, 7.1981773061523935, 8.807335643412637),
    ]
    q = 0.0035915938022049753
    report = from_worker(tags, [x for p in xyz for x in p], tags, [1], 10, [q])
    validate_report(report)
    c = report["cells"][0]
    assert c["min_sicn"] == q
    assert c["nodes"] == [1, 3, 2, 6, 4, 9, 5, 7, 10, 8]
    assert c["det_jac_mm3"] == pytest.approx(0.00496396359070664, rel=1e-9)
    assert c["edge_ratio"] == pytest.approx(3.617993881767388, rel=1e-12)


def test_roundoff_does_not_modify_or_reclassify_the_worker_report() -> None:
    q = math.nextafter(_Q, 0)
    report = from_worker(_NODES, _COORDS, _NODES, [1], 4, [q])
    c = report["cells"][0]
    c["det_jac_mm3"] = math.nextafter(1.0, 0)
    c["edge_ratio"] = math.nextafter(math.sqrt(2), 0)
    before = json.dumps(report)
    validate_report(report)
    assert c["min_sicn"] == q and json.dumps(report) == before


@pytest.mark.parametrize(
    "key,value",
    [
        ("schema", True),
        ("schema", 2),
        ("mesh_sha256", "a" * 64),
        ("faces", []),
        ("extra", 1),
        ("id", False),
        ("id", 2),
        ("body", True),
        ("body", 2),
        ("body", 65),
        ("kind", " "),
        ("sides", []),
        ("sides", [[1, 2]]),
        ("sides", [[1, 1], [1, 1]]),
        ("sides", [[1, 5]]),
        ("sides", [[1, 1, 1]]),
        ("sides", [[1, False]]),
        ("sides", [[100, 1]]),
    ],
)
def test_bad_topology(key: str, value: Any) -> None:
    topo = json.loads(_top(_INP))
    target = topo if key in topo or key == "extra" else topo["faces"][0]
    target[key] = value
    with pytest.raises(ValueError):
        from_inp(_INP, json.dumps(topo).encode())


def test_missing_or_ambiguous_topology() -> None:
    for top in (
        None,
        b"",
        b"{",
        b"[]",
        b'{"schema":1,' + _top(_INP)[1:],
        b"[" * 2000 + b"]" * 2000,
        b"x" * (4 * 1024**2 + 1),
    ):
        with pytest.raises(ValueError):
            from_inp(_INP, top)


@pytest.mark.parametrize(
    "data",
    [
        b"",
        _INP.replace(b"C3D4", b"C3D8"),
        _INP.replace(b"*NODE", b"*NODE,NSET=N"),
        _INP + b"*STEP\n",
        _INP.replace(b"4,0,0,1", b"3,0,0,1"),
        _INP.replace(b"4,0,0,1", b"4,0,0,NaN"),
        _INP.replace(b"4,0,0,1", b"4,0,0,1_0"),
        _INP.replace(b"3,4", b"3,+4"),
        _INP.replace(b"4,0,0,1", b"4,0,0,1e31"),
        _INP.replace(b"1,1,2,3,4", b"2,1,2,3,4"),
        _INP.replace(b"3,4", b"3,1"),
        _INP.replace(b"3,4", b"3,5"),
        _INP.replace(b"3,4", b"3,0"),
        _INP.replace(b"*ELEMENT", b"5,1,1,1\n*ELEMENT"),
        _INP + b"2,3,2,1,4\n",
        _INP.replace(b"*ELEMENT", b"5,1,1,1\n6,1,2,1\n*ELEMENT")
        + b"2,1,2,3,5\n3,1,2,3,6\n",
        b"0" * (2 * 1024**2 + 1),
    ],
    ids=[
        "empty",
        "kind",
        "node-card",
        "extra-card",
        "node-id",
        "nan",
        "underscore",
        "bad-reference",
        "coordinate-limit",
        "cell-id",
        "repeated-id",
        "absent-id",
        "zero-id",
        "orphan",
        "duplicate",
        "nonmanifold",
        "file-limit",
    ],
)
def test_bad_inp(data: bytes) -> None:
    with pytest.raises(ValueError):
        from_inp(data, _top(data))


@pytest.mark.parametrize(
    "key,value",
    [
        ("schema", True),
        ("element_type", "C3D8"),
        ("extra", None),
        ("points", []),
        ("cells", []),
        ("id", True),
        ("body", 1.0),
        ("body", 0),
        ("body", 2),
        ("nodes", [1, 2, 2, 4]),
        ("nodes", [1, 2, 3, 5]),
        ("nodes", [1, 2, 3, True]),
        ("nodes", None),
        ("nodes", [1, 2, 3]),
        ("min_sicn", 0.0),
        ("min_sicn", float("nan")),
        ("min_sicn", "0.8165"),
        ("det_jac_mm3", True),
        ("det_jac_mm3", -1),
        ("det_jac_mm3", float("inf")),
        ("edge_ratio", None),
        ("edge_ratio", 1.5),
        ("edge_ratio", float("-inf")),
    ],
)
def test_tampered_report(key: str, value: Any) -> None:
    report = _unit()
    target = report if key in report or key == "extra" else report["cells"][0]
    target[key] = value
    with pytest.raises(ValueError):
        validate_report(report)


@pytest.mark.parametrize(
    "point",
    [
        [1, 0, 0],
        [True, 0, 0, 0],
        [2, 0, 0, 0],
        [1, 0, 0, False],
        [1, 0, 0, math.nan],
        [1, 0, 0, 1e31],
        [1, 0, 0, 1e-3],
        [1, 0, 0, 10**500],
    ],
)
def test_tampered_coordinate(point: list[float]) -> None:
    report = _unit()
    report["points"][0] = point
    with pytest.raises(ValueError):
        validate_report(report)


def test_report_rejects_forged_component_and_duplicates() -> None:
    native = from_worker(_NODES, _COORDS, _NODES * 2, [1, 2], 4, [_Q, _Q])
    native["cells"][1]["body"] = 1
    with pytest.raises(ValueError):
        validate_report(native)
    native["cells"][1]["nodes"] = _NODES
    del native["points"][4:]
    with pytest.raises(ValueError):
        validate_report(native)


def test_budget_and_invalid_worker_arrays() -> None:
    for key, count in (("points", 12001), ("cells", 30001)):
        report = _unit()
        report[key] = [report[key][0]] * count
        with pytest.raises(ValueError):
            validate_report(report)
    for args in (
        (_NODES, _COORDS, _NODES, [1], 5, [_Q]),
        (_NODES, _COORDS, _NODES, [1], 4, []),
        (_NODES, _COORDS, _NODES, [1], 4, [math.nan]),
        (_NODES, _COORDS, _NODES, [1], 4, [-_Q]),
        (_NODES, _COORDS, _NODES, [1], 4, [1.1]),
        (_NODES, _COORDS, _NODES, [1], 4, [True]),
        (_NODES, _COORDS, _NODES * 2, [1, 1], 4, [_Q, _Q]),
        (_NODES, [*_COORDS[:-1], math.inf], _NODES, [1], 4, [_Q]),
        (_NODES, [*_COORDS[:-1], 1e-320], _NODES, [1], 4, [0.0]),
        ([0, 2, 3, 4], _COORDS, [0, 2, 3, 4], [1], 4, [_Q]),
        (_NODES, _COORDS, [True, 2, 3, 4], [1], 4, [_Q]),
        (_NODES, _COORDS[:-1], _NODES, [1], 4, [_Q]),
        (_NODES, _COORDS, [1, 2, 3, 5], [1], 4, [_Q]),
        ([1, 2, 3, 3], _COORDS, _NODES, [1], 4, [_Q]),
        (_NODES, _COORDS, _NODES * 30001, [1] * 30001, 4, [_Q] * 30001),
        (range(1, 12002), [0] * 36003, _NODES, [1], 4, [_Q]),
        (
            range(1, 12001),
            [0] * 36000,
            [*range(1, 12001), 1, 2, 3, 4],
            [1] * 3000 + [2],
            4,
            [0.0] * 3001,
        ),
    ):
        with pytest.raises(ValueError):
            from_worker(*args)
