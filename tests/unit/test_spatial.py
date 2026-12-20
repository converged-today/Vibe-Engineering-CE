"""第 04、10、12 章，AC-029/031 与 AC-046 终态判定。合成体、真实 STEP 与真实 CCX 分开。"""

import asyncio
import itertools
import json
import math
import os
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import pytest
from pydantic import ValidationError
from vibe_engineering.solver import model_run, spatial, step_mesh
from vibe_engineering.solver.model_input import InvalidModel
from vibe_engineering.solver.step_mesh import MeshSummary

type Bundle = tuple[MeshSummary, bytes, bytes]


def _prisms(gap: float = 0, shift: float = 0) -> Bundle:
    # 10 x 10 x 5 双体，各自的六个四面体绕体对角线排列。按恒坐标枚举外侧。
    nodes = ["*NODE"]
    cells = ["*ELEMENT,TYPE=C3D4,ELSET=SOLID"]
    faces: list[dict[str, object]] = []
    for body in range(2):
        points = [
            (
                10 * (n & 1) + body * shift,
                10 * ((n >> 1) & 1),
                5 * (n >> 2) + body * (5 + gap),
            )
            for n in range(8)
        ]
        nodes.extend(
            f"{8 * body + i}," + ",".join(map(str, p)) for i, p in enumerate(points, 1)
        )
        ring = [1, 3, 2, 6, 4, 5, 1]
        sides: dict[tuple[int, float], list[list[int]]] = {}
        for left, right in itertools.pairwise(ring):
            cell = [0, left, right, 7]
            number = len(cells)
            cells.append(f"{number}," + ",".join(str(8 * body + k + 1) for k in cell))
            for k, tri in enumerate(((0, 1, 2), (0, 1, 3), (1, 2, 3), (0, 2, 3)), 1):
                for axis in range(3):
                    values = {points[cell[i]][axis] for i in tri}
                    if len(values) == 1:
                        sides.setdefault((axis, values.pop()), []).append([number, k])
        for key in sorted(sides):
            faces.append(
                {
                    "id": len(faces) + 1,
                    "body": body + 1,
                    "kind": "Plane",
                    "sides": sides[key],
                }
            )
    mesh = ("\n".join(nodes + cells) + "\n").encode()
    digest = sha256(mesh).hexdigest()
    raw = json.dumps(
        {"schema": 1, "mesh_sha256": digest, "faces": faces[::-1]}
    ).encode()
    summary = MeshSummary(
        nodes=16,
        elements=12,
        solids=2,
        size_mm=5.0,
        bounds_mm=[0.0, 0.0, 0.0, 10.0 + shift, 10.0, 10.0 + gap],
        min_quality=0.1,
        min_det_jac=500.0,
        worst_element=1,
        volume_mm3=1000.0,
        mesh_volume_mm3=1000.0,
        mesh_id="b" * 64,
        input_sha256="c" * 64,
        mesh_sha256=digest,
        topology_sha256=sha256(raw).hexdigest(),
        source_unit="mm",
        order=1,
        fineness=5,
        requested_size_mm=5.0,
        element_type="C3D4",
    )
    return summary, mesh, raw


def _settings(c: spatial.Candidate, **changes: Any) -> spatial.Conditions:
    return spatial.Conditions.model_validate(
        {
            "mesh_id": c.mesh_id,
            "candidate_sha256": c.candidate_sha256,
            "pairs": [
                {
                    "master_face": p.master_face,
                    "slave_face": p.slave_face,
                    "confirmed": True,
                }
                for p in c.pairs
            ],
            "confirmed": True,
            "mode": "displacement",
            "vector": [0, 0, -0.001],
            "young_mpa": 210000.0,
            "poisson": 0.0,
            "support_face": c.support_face,
            "load_face": c.load_face,
        }
        | changes,
        strict=True,
    )


def test_clip_and_freeze_independent_surfaces() -> None:
    summary, mesh, raw = _prisms(shift=1.5)
    c = spatial.detect(summary, mesh, raw)
    assert c == spatial.inspect_mesh(summary.mesh_id, mesh, raw)
    (pair,) = c.pairs
    assert (pair.master_face, pair.slave_face, pair.facets) == (6, 11, 2)
    assert (c.support_face, c.load_face) == (5, 12)
    assert not pair.curved and pair.area_mm2 == pytest.approx(85)
    s = _settings(c)
    spatial.validate_settings(summary.mesh_id, mesh, raw, s)
    f, d = spatial.build(summary, mesh, raw, s)
    assert len(d.fixed) == f.constrained_dofs == 24
    assert f.nodes == len(d.points) == 16 and f.elements == len(d.cells) == 12
    assert (
        not d.loads
        and b"*CONTACT PAIR,INTERACTION=LAW,TYPE=SURFACE TO SURFACE" in d.normalized
    )
    assert not any(
        key in d.normalized
        for key in (b"*TIE", b"*EQUATION", b"*RIGID BODY", b"*SPRING", b"*INCLUDE")
    )
    assert f.input_sha256 == sha256(d.normalized).hexdigest()
    assert f == spatial.Frozen.model_validate_json(f.model_dump_json())
    assert c.model_dump().items() <= f.model_dump().items()
    s.vector[2] = -0.002
    s.pairs[0].confirmed = False
    assert f.settings == _settings(c)
    assert (
        f.model_id
        != spatial.build(summary, mesh, raw, _settings(c, poisson=0.3))[0].model_id
    )


@pytest.mark.parametrize(
    ("gap", "shift", "error"),
    [(0.01, 0, "间隙"), (-0.01, 0, "穿透"), (0, 10, "线点"), (0, 12, "孤立")],
)
def test_disconnected_and_penetration(gap: float, shift: float, error: str) -> None:
    with pytest.raises(InvalidModel, match=error):
        spatial.detect(*_prisms(gap, shift))


@pytest.mark.parametrize(
    "key", ["mesh_sha256", "topology_sha256", "order", "nodes", "elements", "solids"]
)
def test_summary_identity(key: str) -> None:
    m, mesh, raw = _prisms()
    bad = m.model_copy(update={key: ("a" * 64 if "sha" in key else 9)})
    with pytest.raises(InvalidModel):
        spatial.detect(bad, mesh, raw)


def test_bad_topology_and_mesh() -> None:
    m, mesh, raw = _prisms()
    topo = json.loads(raw)
    for bad in (
        b"",
        raw[:-5],
        b'{"schema":1,' + raw[1:],
        raw.replace(b'"schema": 1', b'"schema": true'),
    ):
        with pytest.raises(InvalidModel):
            spatial.inspect_mesh(m.mesh_id, mesh, bad)
    for field, value in (
        ("id", 2),
        ("body", 1),
        ("sides", [[1, 9]]),
        ("sides", topo["faces"][1]["sides"]),
    ):
        obj = json.loads(raw)
        obj["faces"][0][field] = value
        with pytest.raises(InvalidModel):
            spatial.inspect_mesh(m.mesh_id, mesh, json.dumps(obj).encode())
    for data in (
        mesh + b"*INCLUDE,INPUT=x\n",
        mesh.replace(b"C3D4", b"C3D10"),
        mesh.replace(b"1,1,2,4,8", b"1,1,1,4,8"),
    ):
        assert data != mesh
        changed = json.dumps(topo | {"mesh_sha256": sha256(data).hexdigest()}).encode()
        with pytest.raises(InvalidModel):
            spatial.inspect_mesh(m.mesh_id, data, changed)


@pytest.mark.parametrize(
    "bad",
    [
        {"mode": "guide"},
        {"vector": [0, 0]},
        {"vector": [0, 0, math.inf]},
        {"vector": [0, "0", 0]},
        {"vector": (0, 0, -0.001)},
        {"confirmed": 1},
        {"poisson": 0.49},
        {"young_mpa": -1},
        {"command": "ccx"},
        {"path": "model.inp"},
        {
            "pairs": [
                {"master_face": 6, "slave_face": 11, "confirmed": True, "guide": True}
            ]
        },
    ],
)
def test_strict_settings(bad: dict[str, object]) -> None:
    c = spatial.detect(*_prisms())
    with pytest.raises(ValidationError):
        _settings(c, **bad)


@pytest.mark.parametrize(
    "bad",
    [
        {"mode": "force", "vector": [0, 0, -1000]},
        {"vector": [0, 0, 0]},
        {"vector": [0, 0, 0.001]},
        {"vector": [0, 0, -50]},
        {"confirmed": False},
        {"support_face": 6},
        {"load_face": 1},
        {"load_face": 5},
        {"candidate_sha256": "e" * 64},
        {"mesh_id": "d" * 64},
        {"pairs": [{"master_face": 6, "slave_face": 11, "confirmed": False}]},
        {"pairs": [{"master_face": 11, "slave_face": 6, "confirmed": True}]},
        {"pairs": [{"master_face": 6, "slave_face": 11, "confirmed": True}] * 2},
    ],
)
def test_preflight_and_offline_fail_together(bad: dict[str, object]) -> None:
    m, mesh, raw = _prisms()
    s = _settings(spatial.detect(m, mesh, raw), **bad)
    with pytest.raises(InvalidModel):
        spatial.build(m, mesh, raw, s)
    with pytest.raises(InvalidModel):
        spatial.validate_settings(m.mesh_id, mesh, raw, s)


def _solve(
    bundle: Bundle, s: spatial.Conditions, work: Path
) -> tuple[spatial.Frozen, spatial.Results]:
    ccx = os.getenv("VE_V1_CCX")
    if not ccx:
        pytest.skip("设置 VE_V1_CCX 以核验真实 CCX 2.24。")
    f, d = spatial.build(*bundle, s)
    assert model_run.solve(Path(ccx), work, d, lambda pid: None) == 0
    r = spatial.extract(work / "run", f, d)
    assert r == spatial.Results.model_validate(r.model_dump(mode="json"), strict=True)
    assert r.balance_error <= 0.001 and r.contact_points == sum(
        p.contact_points for p in r.pairs
    )
    return f, r


def test_series_stiffness_and_corrupt_results() -> None:
    bundle = _prisms()
    c = spatial.detect(*bundle)
    s = _settings(c)
    with TemporaryDirectory(prefix="sp-") as tmp:
        path = Path(tmp)
        f, r = _solve(bundle, s, path)
        _, d = spatial.build(*bundle, s)
        # 零泊松比、单位压缩应力下，两实体及法向罚接触串联柔度。
        reference = 100 * 0.001 / (10 / s.young_mpa + 1 / f.penalty_n_mm3)
        assert r.max_displacement_mm == pytest.approx(0.001)
        assert r.reaction_n[2] == pytest.approx(reference, rel=0.0005)
        assert r.pairs[0].contact_force_n == pytest.approx(reference, rel=0.0005)
        run = path / "run"
        for name in ("mod.inp", *spatial.OUTPUTS):
            file = run / name
            data = file.read_bytes()
            file.write_bytes(data[: len(data) // 2])
            with pytest.raises(ValueError):
                spatial.extract(run, f, d)
            file.write_bytes(data)
        for name, old, new in [
            ("mod.dat", b"slave set S1", b"slave set S2"),
            ("mod.dat", b"INCREMENT     1", b"INCREMENT     2"),
            ("mod.dat", b"contact stress", b"contact bogus"),
            ("mod.dat", b"-1.000000E-03", b"-1.000000E-04"),
            ("mod.frd", b"solid spatial", b"solid friction"),
            ("mod.frd", b"-5  D2", b"-5  D1"),
            ("ccx.log", b"no convergence", b"no signal"),
            ("ccx.log", b"actual total time=1", b"actual total time=0"),
            ("ccx.log", b"Job finished", b"*ERROR"),
        ]:
            file = run / name
            data = file.read_bytes()
            assert old in data
            file.write_bytes(data.replace(old, new, 1))
            with pytest.raises(ValueError):
                spatial.extract(run, f, d)
            file.write_bytes(data)
        for change in (
            {"input_sha256": "a" * 64},
            {"penalty_n_mm3": 1.0},
            {"model_id": "spatial-" + "a" * 64},
        ):
            with pytest.raises(ValueError):
                spatial.extract(run, f.model_copy(update=change), d)
        assert spatial.extract(run, f, d) == r


def _step(name: str, path: Path, size: float = 2.5) -> Bundle:
    gmsh = os.getenv("VE_STEP_GMSH")
    if not gmsh:
        pytest.skip("设置 VE_STEP_GMSH 以划分真实 STEP。")

    async def connected() -> bool:
        return False

    src = (
        Path(__file__).parents[2] / "examples" / "personal-v1" / f"spatial-{name}.step"
    )
    root = step_mesh.mesh_root(
        path / ("空间接触 长目录 " * 18 + "甲") / ("网格版本 " * 14 + "乙")
    )
    m = asyncio.run(
        step_mesh.create_mesh(root, Path(gmsh), src.read_bytes(), size, 1, 5, connected)
    )
    _, mesh = step_mesh.read_mesh(root, m.mesh_id)
    return m, mesh, step_mesh.read_topology(root, m.mesh_id)


@pytest.mark.parametrize("name", ["freeform", "saddle"])
def test_step_curved_displacement_and_reverse_support(
    name: str, tmp_path: Path
) -> None:
    bundle = _step(name, tmp_path)
    m, mesh, raw = bundle
    c = spatial.detect(*bundle)
    assert c == spatial.inspect_mesh(m.mesh_id, mesh, raw)
    (p,) = c.pairs
    assert p.curved and p.facets > 50 and abs(p.gap_mm) < 1e-8
    if name == "saddle":
        assert p.area_mm2 == pytest.approx(16 * 2 * 12 * math.asin(8 / 12), rel=0.005)
        with pytest.raises(InvalidModel, match="刚体"):
            spatial.build(*bundle, _settings(c, mode="force", vector=[0, 0, -1000]))
    v = [0.0001, 0.0002, -0.001]
    s = _settings(c, poisson=0.3, vector=v)
    spatial.validate_settings(m.mesh_id, mesh, raw, s)
    with TemporaryDirectory(prefix="sp-") as work:
        f, r = _solve(bundle, s, Path(work))
        assert not spatial.build(*bundle, s)[1].loads
        assert r.max_displacement_mm == pytest.approx(math.hypot(*v))
        assert r.reaction_n[2] > 0 and r.applied_n[2] < 0
        assert r.pairs[0].force_n == pytest.approx(r.reaction_n, abs=0.001)
        assert 0 < r.pairs[0].contact_area_mm2 < p.area_mm2
        assert f.constrained_dofs < 3 * f.nodes
    # 对调输入面的身份，反向施加同一相对位移。无额外导向时界面传力应保持一致。
    swapped = _settings(
        c,
        poisson=0.3,
        vector=[-x for x in v],
        support_face=c.load_face,
        load_face=c.support_face,
    )
    with TemporaryDirectory(prefix="sp-") as work:
        other, result = _solve(bundle, swapped, Path(work))
        assert other.model_id != f.model_id
        assert result.reaction_n == pytest.approx(r.applied_n, rel=0.001)
        assert result.pairs[0].force_n == pytest.approx(r.pairs[0].force_n, rel=0.001)


def _rotate(v: list[float]) -> list[float]:
    x, y, z = v
    a = math.radians(33)
    sine = math.sin(a) / math.sqrt(5)
    cosine = math.cos(a)
    projection = (1 - cosine) * (x + 2 * y) / 5
    return [
        cosine * x + 2 * sine * z + projection,
        cosine * y - sine * z + 2 * projection,
        cosine * z + sine * (y - 2 * x),
    ]


@pytest.mark.parametrize("name", ["seat", "seat-tilted", "freeform", "stack"])
def test_step_vector_load_and_split(name: str, tmp_path: Path) -> None:
    bundle = _step(name, tmp_path)
    m, mesh, raw = bundle
    c = spatial.detect(*bundle)
    assert c == spatial.inspect_mesh(m.mesh_id, mesh, raw)
    assert len(c.pairs) == {"stack": 5, "freeform": 1}.get(name, 4)
    assert sum(p.curved for p in c.pairs) == int(name in ("stack", "freeform"))
    vector = [50.0, 25.0, -1000.0]
    if name == "seat-tilted":
        vector = _rotate(vector)
    s = _settings(c, poisson=0.3, mode="force", vector=vector)
    f, d = spatial.build(*bundle, s)
    assert f.nodes == m.nodes and f.elements == m.elements
    # 有且仅有底面明确约束，自由加载面按各外表三角形面积分配合力。
    assert d.normalized.count(b"*BOUNDARY") == 1
    assert b"*BOUNDARY\nBASE,1,3\n*STEP" in d.normalized
    assert not d.fixed.intersection(d.loads)
    assert b"*EQUATION" not in d.normalized and b"*TIE" not in d.normalized
    assert [
        math.fsum(v for (_, axis), v in d.loads.items() if axis == i) for i in (1, 2, 3)
    ] == pytest.approx(vector)
    with TemporaryDirectory(prefix="sp-") as work:
        _, r = _solve(bundle, s, Path(work))
        assert r.applied_n == pytest.approx(vector, abs=0.001)
        assert r.reaction_n == pytest.approx([-x for x in vector], abs=0.001)
        if name != "freeform":
            # 斜座四个实体面的法向由 5:8 坡度独立给出，旋转 STEP 重新划分允许分载有离散差。
            normals = [
                [5.0, 0.0, 8.0],
                [0.0, 5.0, 8.0],
                [0.0, -5.0, 8.0],
                [-5.0, 0.0, 8.0],
            ]
            for p, n in zip(r.pairs[:4], normals, strict=True):
                if name == "seat-tilted":
                    n = _rotate(n)
                assert [x / p.contact_force_n for x in p.force_n] == pytest.approx(
                    [x / math.sqrt(89) for x in n], abs=2e-6
                )
            resultant = [sum(p.force_n[k] for p in r.pairs[:4]) for k in range(3)]
            assert resultant == pytest.approx(r.reaction_n, abs=0.001)
            if name.startswith("seat"):
                assert [p.contact_force_n for p in r.pairs] == pytest.approx(
                    [247.31, 271.56, 318.73, 341.65], rel=0.004
                )
                assert f.penalty_n_mm3 == pytest.approx(
                    100 * s.young_mpa / (16 * math.sqrt(3))
                )
        if name == "stack":
            assert m.solids == 3 and r.pairs[-1].force_n == pytest.approx(
                r.reaction_n, abs=0.001
            )
            with pytest.raises(InvalidModel, match="缺失"):
                spatial.build(*bundle, s.model_copy(update={"pairs": s.pairs[:-1]}))
            file = Path(work) / "run" / "mod.dat"
            data = file.read_bytes()
            assert b"slave set S5" in data
            file.write_bytes(data.replace(b"slave set S5", b"slave set S1"))
            with pytest.raises(ValueError):
                spatial.extract(Path(work) / "run", f, d)
    if name == "seat":
        with pytest.raises(InvalidModel, match="滑出"):
            spatial.build(*bundle, _settings(c, mode="force", vector=[1000, 0, -10]))
