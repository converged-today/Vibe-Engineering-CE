"""第 03、04、05、08、09、10 章，AC-003/025/026/032/033/034 的网格部分。"""

import json
import math
import os
import re
import subprocess
from collections import Counter
from collections.abc import Awaitable, Callable
from hashlib import sha256
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, Mock, patch

import anyio
import pytest
from anyio.lowlevel import checkpoint
from fastapi import FastAPI, Request, Response
from fastapi.testclient import TestClient
from starlette.types import Message, Scope
from vibe_engineering.api.step_mesh import check_gmsh, step_mesh_router
from vibe_engineering.solver import step_mesh, step_worker
from vibe_engineering.solver.model_input import (
    MAX_ELEMENTS,
    MAX_NODES,
    InvalidModel,
    parse_model,
)
from vibe_engineering.solver.step_source import MAX_STEP, InvalidStep, inspect_source
from vibe_engineering.solver.step_topology import topology_bytes

PATH = "/api/personal/step-mesh"
# 仅作语法、单位及外部引用预检用，不是实体。
HEADER = b"""ISO-10303-21;
HEADER;
FILE_NAME('cube.step','',(''),(''),'','','');
FILE_DESCRIPTION(('test; ''quoted'' '),'2;1');
FILE_SCHEMA(('AUTOMOTIVE_DESIGN'));
ENDSEC;
DATA;
#1=(LENGTH_UNIT() NAMED_UNIT(*) SI_UNIT(.MILLI.,.METRE.));
#2=(GEOMETRIC_REPRESENTATION_CONTEXT(3) GLOBAL_UNIT_ASSIGNED_CONTEXT((#1)));
ENDSEC;
END-ISO-10303-21;"""
SETTINGS = """*MATERIAL,NAME=TEST
*ELASTIC
70000,0.3
*DENSITY
2.7e-9
*SOLID SECTION,ELSET=SOLID,MATERIAL=TEST
*STEP
*FREQUENCY
6
*END STEP
"""


def client_for(workspace: Path, gmsh: Path) -> TestClient:
    app = FastAPI()
    app.include_router(step_mesh_router(workspace, gmsh))
    return TestClient(app)


@pytest.mark.parametrize(
    "query",
    [
        "file=source.step",
        "size_mm=2&profile=unknown",
        "size_mm=0&profile=clamp-balanced",
        "size_mm=1.3&profile=clamp-balanced&order=2",
        "size_mm=0&profile=gap-graded",
        "size_mm=1.6&profile=clamp-graded&order=2",
        "size_mm=1&profile=clamp-graded&profile=clamp-refined",
        "size_mm=0&profile=gap-refined",
        "size_mm=1&profile=gap-refined&profile=gap-refined",
        "size_mm=1&profile=clamp-refined&order=2",
        "size_mm=1&profile=../other",
        "size_mm=1&size_mm=0",
        "order=2&order=1",
        "order=0",
        "order=1.0",
        "size_mm=NaN",
        "size_mm=-5",
        "size_mm=1e500",
        "size_mm=1e-500",
        "fineness=0",
        "fineness=11",
        "fineness=4.5",
        "size_mm=1&command=write",
    ],
)
def test_query_rejected_before_any_storage(tmp_path: Path, query: str) -> None:
    with client_for(tmp_path, tmp_path) as client:
        assert client.post(f"{PATH}?{query}", content=HEADER).status_code == 422
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "source",
    [
        b"",
        b"somewhere.step",
        b'{"path":"input.step"}',
        b'Include "demo.geo";',
        HEADER + b"\0",
        HEADER[:-18],
        HEADER + b"DATA;",
        HEADER.replace(b"DATA;", b"REFERENCE;#4=<part.stp>;ENDSEC;DATA;"),
        HEADER.replace(b"DATA;", b"DATA;#3=EXTER/* comment */NAL_SOURCE('other');"),
        HEADER.replace(b"DATA;", b"DATA;#3=DOCUMENT_FILE('linked.step');"),
        HEADER.replace(b"DATA;", b"DATA;#3=APPLIED_DOCUMENT_REFERENCE(#1);"),
        HEADER.replace(b"cube.step", b"file:///local/part.step"),
        HEADER.replace(b"cube.step", b"../part.step"),
        HEADER.replace(b"cube.step", b"\\\\host\\part.step"),
        HEADER.replace(b"cube.step", b"https://example.invalid/part.step"),
        HEADER.replace(b".METRE.", b".UNDEFINED."),
        HEADER.replace(b"((#1))", b"((#9))"),
        HEADER.replace(b"DATA;", b"DATA;#2=ENTITY('bad');"),
        HEADER.replace(b"DATA;", b"DATA;/*"),
    ],
)
def test_invalid_sources_do_not_reach_gmsh(tmp_path: Path, source: bytes) -> None:
    with (
        client_for(tmp_path, tmp_path) as client,
        patch.object(step_mesh, "check_gmsh") as verify,
    ):
        assert client.post(PATH, content=source).status_code == 422
        verify.assert_not_called()
    assert not list(tmp_path.iterdir())


def test_unit_metadata_and_api_limits(tmp_path: Path) -> None:
    assert inspect_source(HEADER) == "mm"
    assert inspect_source(HEADER.replace(b".MILLI.", b"$")) == "m"
    assert inspect_source(HEADER.replace(b".MILLI.", b".CENTI.")) == "cm"
    with client_for(tmp_path, tmp_path) as client:
        assert client.post(PATH, content=b"x" * (MAX_STEP + 1)).status_code == 413
        assert client.post(PATH, content=HEADER).status_code == 503
        for key in ("anything", "a" * 64, "a" * 63 + "G", "x%5C..%5Csecret"):
            assert client.get(f"{PATH}/{key}/mesh.inp").status_code == 404
            assert client.get(f"{PATH}/{key}/topology.json").status_code == 404
        assert client.get(f"{PATH}/x/mesh.inp?path=abc").status_code == 422
        assert client.get(f"{PATH}/x/topology.json?path=abc").status_code == 422
    assert not list(tmp_path.iterdir())


def test_unverified_runtime_stops_before_start(tmp_path: Path) -> None:
    for sub in ("Scripts", "Lib/site-packages"):
        (tmp_path / sub).mkdir(parents=True)
    (tmp_path / "Scripts/python.exe").write_bytes(b"wrong")
    with pytest.raises(ValueError, match="摘要"):
        check_gmsh(tmp_path)


def test_portable_gmsh_config_binds_home_runtime_and_module(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = tmp_path / "gmsh"
    home = tmp_path / "python-nuget/tools"
    home.mkdir(parents=True)
    for name in step_mesh._PYTHON_31210:
        (home / name).write_bytes(name.encode())
        monkeypatch.setitem(
            step_mesh._PYTHON_31210, name, sha256(name.encode()).hexdigest()
        )
    for name in step_mesh._GMSH:
        path = env / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(name.encode())
        monkeypatch.setitem(step_mesh._GMSH, name, sha256(name.encode()).hexdigest())
    config = (
        f"home = {home}\nimplementation = CPython\nuv = 0.14.0\n"
        "version_info = 3.12.10\npython-version = 3.12\n"
        "include-system-site-packages = false\n"
    ).encode()
    (env / "pyvenv.cfg").write_bytes(config)
    check_gmsh(env)
    for target in (
        env / "pyvenv.cfg",
        home / "python312.dll",
        home / "python.exe",
        env / "Lib/site-packages/gmsh.py",
        env / "Lib/gmsh-4.15.dll",
    ):
        original = target.read_bytes()
        target.write_bytes(original + b"changed")
        with pytest.raises(ValueError, match="摘要"):
            check_gmsh(env)
        target.write_bytes(original)


def test_bad_geometry_and_order() -> None:
    points = {
        1: (0.0, 0.0, 0.0),
        2: (1.0, 0.0, 0.0),
        3: (0.0, 1.0, 0.0),
        4: (0.0, 0.0, 1.0),
        5: (0.5, 0.0, 0.0),
        6: (0.5, 0.5, 0.0),
        7: (0.0, 0.5, 0.0),
        8: (0.0, 0.0, 0.5),
        9: (0.5, 0.0, 0.5),
        10: (0.0, 0.5, 0.5),
    }
    assert step_worker._connectivity((1, 2, 3, 4, 5, 6, 7, 8, 10, 9), points) == list(
        range(1, 11)
    )
    with pytest.raises(InvalidStep, match="中间节点"):
        step_worker._connectivity(tuple(range(1, 11)), points)
    with pytest.raises(InvalidModel, match="退化"):
        step_worker._connectivity((1, 3, 2, 4), points)
    with pytest.raises(InvalidModel, match="退化"):
        step_worker._connectivity((1, 2, 3, 7), points)


@pytest.mark.parametrize(
    "quality", [[], [0.0], [-1.0], [1e-10], [math.nan], [math.inf]]
)
def test_quality_guard(quality: list[float]) -> None:
    mesh = Mock()
    mesh.getElementQualities.return_value = quality
    with pytest.raises(InvalidStep):
        step_worker._quality(mesh, [12], 1)


def test_bad_body_volume_cannot_hide_in_total() -> None:
    model = Mock()
    model.mesh.getElements.return_value = [4], [[10, 11]], [list(range(1, 9))]
    model.mesh.getNodes.return_value = list(range(1, 9)), [], []
    model.mesh.getElementQualities.side_effect = [
        [0.5, 0.6],
        [1, 2],
        [100, 0.5],
        [100, 0.5],
    ]
    with (
        patch.object(step_worker, "element_bodies", return_value=[1, 2]),
        pytest.raises(InvalidStep, match="实体 2"),
    ):
        step_worker._write_mesh(model, 1, [100.0, 1.0])


def test_bounded_retries_never_skip_quality() -> None:
    gmsh = Mock()
    with (
        patch.object(step_worker, "_import_solids", return_value=[1.0]),
        patch.object(step_worker, "_size", return_value=1.0),
        patch.object(step_worker, "find_cones", return_value=[Mock()]),
        patch.object(step_worker, "_generate") as generate,
        patch.object(
            step_worker, "_write_mesh", side_effect=InvalidStep("minSICN")
        ) as export,
        pytest.raises(InvalidStep, match="已尝试 4 种.*minSICN"),
    ):
        step_worker.discretize(gmsh, 1.0, 1, 5)
    assert generate.call_count == export.call_count == 4
    assert gmsh.initialize.call_count == gmsh.finalize.call_count == 3


def test_resource_guards() -> None:
    mesh = Mock()
    mesh.getMaxNodeTag.return_value = MAX_NODES + 1
    with pytest.raises(InvalidStep, match="节点"):
        step_worker._check_count(mesh)
    mesh.getElements.return_value = [4], [[1] * (MAX_ELEMENTS + 1)], [[]]
    mesh.getNodes.return_value = [], [], []
    with pytest.raises(InvalidStep, match="单元"):
        step_worker._write_mesh(Mock(mesh=mesh), 1, [1.0])


def test_stopped_process_never_publishes(tmp_path: Path) -> None:
    with (
        client_for(tmp_path, tmp_path) as client,
        patch.object(step_mesh, "check_gmsh"),
        patch.object(step_mesh, "worker_job") as job,
        patch.object(subprocess, "Popen") as popen,
    ):
        job.return_value.__enter__.return_value = "test"
        child = popen.return_value.__enter__.return_value
        child.poll.return_value = None
        with patch.object(step_mesh, "TIMEOUT", 0.0):
            assert client.post(PATH, content=HEADER).status_code == 504
        disconnected = AsyncMock(side_effect=[False, True])
        with patch.object(Request, "is_disconnected", disconnected):
            assert client.post(PATH, content=HEADER).status_code == 499
        assert child.kill.call_count == child.wait.call_count == 2
        assert not list((tmp_path / "step-mesh").iterdir())


def test_worker_cleanup_retries_only_windows_sharing_conflicts() -> None:
    class Busy(PermissionError):
        winerror = 32

    folder = Mock()
    folder.cleanup.side_effect = [Busy(), None]
    with patch("vibe_engineering.solver.step_mesh.time.sleep") as wait:
        step_mesh._cleanup_worker(folder)
        assert folder.cleanup.call_count == 2
        wait.assert_called_once_with(0.05)

        # 永久占用必须报告清理失败，其他权限错误不应等待或吞掉。
        folder.reset_mock()
        wait.reset_mock()
        folder.cleanup.side_effect = Busy()
        with pytest.raises(Busy):
            step_mesh._cleanup_worker(folder)
        assert folder.cleanup.call_count == 21
        assert wait.call_count == 20
        folder.reset_mock()
        wait.reset_mock()
        folder.cleanup.side_effect = PermissionError("拒绝访问")
        with pytest.raises(PermissionError, match="拒绝访问"):
            step_mesh._cleanup_worker(folder)
        folder.cleanup.assert_called_once_with()
        wait.assert_not_called()


def test_profile_identity_is_stable_and_versioned() -> None:
    digest = sha256(HEADER).hexdigest()
    options: dict[str | None, str] = {
        None: "step-v3",
        **{key: "step-v4-" + key for key in ("gap-refined", "clamp-refined")},
        "clamp-balanced": "step-v6-clamp-balanced",
        **{key: "step-v5-" + key for key in ("gap-graded", "clamp-graded")},
    }
    for profile, schema in options.items():
        args = [schema, step_mesh.GMSH_VERSION, digest, 1.2, 1, 5]
        identity = step_mesh._identity(digest, 1.2, 1, 5, strategy=profile)
        assert identity == sha256(json.dumps(args).encode("ascii")).hexdigest()
        if profile:
            with pytest.raises(step_mesh.DamagedMesh):
                step_mesh._identity(digest, 1.2, 1, 5, strategy=profile, legacy=True)


@pytest.fixture(scope="module")
def gmsh_root() -> Path:
    if not os.environ.get("VE_STEP_GMSH"):
        pytest.skip("设置 VE_STEP_GMSH 为已核验 gmsh-local 环境根以执行本机实测")
    root = Path(os.environ["VE_STEP_GMSH"]).absolute()
    check_gmsh(root)
    return root


@pytest.mark.parametrize("order", [1, 2])
def test_failed_attempt_is_diagnostic_only(
    tmp_path: Path, gmsh_root: Path, order: int
) -> None:
    data = (
        Path(__file__).parents[2] / "examples/personal-v1/quality-sliver.step"
    ).read_bytes()
    url = f"{PATH}?size_mm=2&order={order}"
    with client_for(tmp_path, gmsh_root) as client:
        response = client.post(url, content=data, headers={"X-VE-Mesh-Quality": "1"})
        assert response.status_code == 422
        quality = response.json()["quality"]
        assert quality["status"] == "rejected"
        assert quality["reason"] == response.json()["detail"]
        assert "第 3 次划分。单元 595 " in quality["reason"]
        assert quality["input_sha256"] == sha256(data).hexdigest()
        assert all(
            quality[key] is None
            for key in ("mesh_id", "mesh_sha256", "topology_sha256")
        )
        assert quality["element_type"] == ("C3D4" if order == 1 else "C3D10")
        assert quality["settings"] == {
            "size_mm": 2,
            "order": order,
            "fineness": 5,
            "profile": None,
        }
        cells = quality["cells"]
        assert len(cells) == 1594
        assert sum(c["min_sicn"] < 0.01 for c in cells) == 18
        assert min(cells, key=lambda c: c["min_sicn"])["id"] == 595
        assert not list(step_mesh.mesh_root(tmp_path).iterdir())
        if order == 1:
            legacy = client.post(url, content=data)
            assert legacy.status_code == 422
            assert legacy.json() == {"detail": quality["reason"]}
        assert not list(step_mesh.mesh_root(tmp_path).iterdir())


def test_bad_diagnostic_sidecar_never_published(tmp_path: Path) -> None:
    from vibe_engineering.solver.mesh_quality import from_worker

    (tmp_path / "error.txt").write_text("划分失败", encoding="utf-8")
    report = from_worker(
        [1, 2, 3, 4],
        [0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1],
        [1, 2, 3, 4],
        [1],
        4,
        [math.sqrt(2 / 3)],
    )
    for content in ("{", "null", json.dumps(report)):
        (tmp_path / "rejected.json").write_text(content, encoding="utf-8")
        with pytest.raises(step_mesh.DamagedMesh):
            step_mesh._rejection(tmp_path, 1)


@pytest.fixture(scope="module")
def fixtures(gmsh_root: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("step-fixtures")
    script = """
import sys
from pathlib import Path
sys.path.append(str(Path(sys.executable).parent.parent / 'Lib/site-packages'))
import gmsh
gmsh.initialize([], readConfigFiles=False)
gmsh.option.setNumber('General.Terminal', 0)
occ = gmsh.model.occ
for name in ('cube','plate-hole','surface','pair','sphere','cone','bore','sleeve','reject','stack'):
    gmsh.model.add(name)
    if name == 'cone':
        occ.addCone(0,0,0,0,0,10,1,0)
    elif name == 'bore':
        plate = occ.addBox(0,0,0,40,20,3)
        hole = occ.addCylinder(20,10,-1,0,0,5,0.05)
        occ.cut([(3,plate)],[(3,hole)])
    elif name in ('sleeve', 'reject'):
        wall = 0.08 if name == 'sleeve' else 0.005
        outer = occ.addCylinder(0,0,0,0,0,12,10)
        inner = occ.addCylinder(0,0,-1,0,0,14,10-wall)
        occ.cut([(3,outer)],[(3,inner)])
    elif name == 'plate-hole':
        plate = occ.addBox(0,0,0,40,20,6)
        hole = occ.addCylinder(20,10,-1,0,0,8,4)
        occ.cut([(3,plate)],[(3,hole)])
    elif name == 'surface':
        occ.addRectangle(0,0,0,10,10)
    elif name == 'sphere':
        occ.addSphere(0,0,0,10)
    else:
        occ.addBox(0,0,0,10,10,10)
        if name == 'pair':
            occ.addBox(15,0,0,10,10,10)
        if name == 'stack':
            occ.addBox(0,0,10,10,10,10)
    occ.synchronize()
    gmsh.write(name+'.step')
gmsh.finalize()
"""
    subprocess.run(
        [str(gmsh_root / "Scripts/python.exe"), "-ISB", "-c", script],
        check=True,
        cwd=folder,
        timeout=30,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        stdout=subprocess.DEVNULL,
    )
    return folder


def assert_inp(mesh: bytes, summary: dict[str, Any]) -> None:
    assert sha256(mesh).hexdigest() == summary["mesh_sha256"]
    rows = mesh.decode("ascii").splitlines()
    assert len(rows) == summary["nodes"] + summary["elements"] + 2
    assert rows[0] == "*NODE"
    kind = summary["element_type"]
    assert rows[summary["nodes"] + 1] == f"*ELEMENT,TYPE={kind},ELSET=SOLID"
    deck = parse_model(mesh.decode("ascii") + SETTINGS)
    assert len(deck.points) == summary["nodes"]
    assert len(deck.cells) == summary["elements"]
    for name, ids in deck.cells:
        assert name == kind
        if kind == "C3D10":
            points = [deck.points[n - 1] for n in ids]
            for (a, b), mid in zip(
                ((0, 1), (1, 2), (2, 0), (0, 3), (1, 3), (2, 3)),
                points[4:],
                strict=True,
            ):
                center = [
                    (x + y) * 0.5 for x, y in zip(points[a], points[b], strict=True)
                ]
                assert math.dist(mid, center) < 1e-7


@pytest.mark.parametrize(
    ("name", "query", "element", "volume", "bounds"),
    [
        ("cube", "size_mm=0&order=1", "C3D4", 1000.0, [10.0, 10.0, 10.0]),
        (
            "plate-hole",
            "size_mm=3&order=2",
            "C3D10",
            4800.0 - 96.0 * math.pi,
            [40.0, 20.0, 6.0],
        ),
        ("pair", "size_mm=3&order=1", "C3D4", 2000.0, [25.0, 10.0, 10.0]),
    ],
)
def test_real_step(
    tmp_path: Path,
    fixtures: Path,
    gmsh_root: Path,
    name: str,
    query: str,
    element: str,
    volume: float,
    bounds: list[float],
) -> None:
    src = (fixtures / f"{name}.step").read_bytes()
    work = tmp_path / "网格 测试"
    with client_for(work, gmsh_root) as client:
        post = f"{PATH}?{query}"
        response = client.post(post, content=src)
        assert response.status_code == 200, response.text
        report = response.json()
        if name == "plate-hole":
            assert (
                report["mesh_sha256"]
                == "d704295842841c2b76ebb60af0427c5251fcd2989ffe073b29de27420506e28c"
            )
        assert report["volume_mm3"] == pytest.approx(volume, rel=1e-9)
        assert report["mesh_volume_mm3"] == pytest.approx(volume, rel=0.01)
        assert report["bounds_mm"] == [0.0, 0.0, 0.0, *bounds]
        assert report["input_sha256"] == sha256(src).hexdigest()
        assert report["quality_metric"] == "minSICN"
        assert report["min_quality"] > 0.01 and report["min_det_jac"] > 0
        assert report["source_unit"] == "mm" and report["gmsh_version"] == "4.15.2"
        assert report["element_type"] == element and report["solids"] == (
            2 if name == "pair" else 1
        )
        assert report["size_mm"] == (1.42857 if name == "cube" else 3)
        mesh_id = report["mesh_id"]
        url = f"{PATH}/{mesh_id}/mesh.inp"
        mesh = client.get(url).content
        assert_inp(mesh, report)
        directory = step_mesh.mesh_root(work) / mesh_id
        assert (directory / "input.step").read_bytes() == src
        assert json.loads((directory / "summary.json").read_bytes()) == report
        assert (directory / "mesh.inp").read_bytes() == mesh
        with patch.object(step_mesh, "_run") as generate:
            assert client.post(post, content=src).json() == report
            generate.assert_not_called()
        topology = f"{PATH}/{mesh_id}/topology.json"
        assert report["strategy"] == "default"
        assert client.get(topology).content == step_mesh.read_topology(
            directory.parent, mesh_id
        )
        for file in ("input.step", "mesh.inp", "summary.json", "topology.json"):
            path = directory / file
            original = path.read_bytes()
            path.write_bytes(original[:-1])
            assert client.get(url).status_code == 409
            assert client.get(topology).status_code == 409
            assert client.post(post, content=src).status_code == 409
            path.write_bytes(original)
        assert client.get(url).content == mesh


def test_automatic_refinement(tmp_path: Path, fixtures: Path, gmsh_root: Path) -> None:
    cube = (fixtures / "cube.step").read_bytes()
    with client_for(tmp_path, gmsh_root) as client:
        reports = []
        for level in (1, 5, 10):
            r = client.post(f"{PATH}?order=2&fineness={level}", content=cube)
            assert r.status_code == 200, r.text
            reports.append(r.json())
        a, b, c = reports
        assert a["size_mm"] > b["size_mm"] > c["size_mm"]
        assert a["nodes"] < b["nodes"] < c["nodes"] <= 12000
        assert a["elements"] < b["elements"] < c["elements"] <= 30000
        for report in reports:
            assert_inp(
                client.get(f"{PATH}/{report['mesh_id']}/mesh.inp").content, report
            )
        scaled = cube.replace(b".MILLI.,.METRE.", b".CENTI.,.METRE.")
        result = client.post(PATH, content=scaled).json()
        assert result["source_unit"] == "cm"
        assert result["bounds_mm"] == pytest.approx(
            [0.0, 0.0, 0.0, 100.0, 100.0, 100.0]
        )


def test_real_failures(tmp_path: Path, fixtures: Path, gmsh_root: Path) -> None:
    cube = (fixtures / "cube.step").read_bytes()
    with client_for(tmp_path, gmsh_root) as client:
        bad = client.post(PATH, content=(fixtures / "surface.step").read_bytes())
        assert bad.status_code == 422 and "闭合" in bad.text
        fine = client.post(f"{PATH}?size_mm=0.00001", content=cube)
        assert fine.status_code == 422 and "节点" in fine.text
        failed = client.post(PATH, content=(fixtures / "reject.step").read_bytes())
        assert failed.status_code == 422 and "已尝试 3 种" in failed.text
        with patch.object(step_mesh, "TIMEOUT", 0.01):
            assert client.post(PATH, content=cube).status_code == 504
        with patch.object(
            Request, "is_disconnected", AsyncMock(side_effect=[False, False, True])
        ):
            assert client.post(PATH, content=cube).status_code == 499
        assert not list((tmp_path / "step-mesh").iterdir())


def test_sphere_poles_are_not_open_edges(
    tmp_path: Path, fixtures: Path, gmsh_root: Path
) -> None:
    with client_for(tmp_path, gmsh_root) as client:
        response = client.post(PATH, content=(fixtures / "sphere.step").read_bytes())
        assert response.status_code == 200, response.text
        report = response.json()
        assert report["volume_mm3"] == pytest.approx(4000 * math.pi / 3)
        assert report["mesh_volume_mm3"] == pytest.approx(
            report["volume_mm3"], rel=0.05
        )


@pytest.mark.parametrize(
    ("name", "factor", "unit"), [("INCH", 25.4, "in"), ("FOOT", 304.8, "ft")]
)
def test_declared_conversion(
    tmp_path: Path, fixtures: Path, gmsh_root: Path, name: str, factor: float, unit: str
) -> None:
    original = (fixtures / "cube.step").read_bytes()
    source, count = re.subn(
        rb"\(\s*LENGTH_UNIT\(\)\s*NAMED_UNIT\(\*\)\s*SI_UNIT\(\.MILLI\.,\.METRE\.\)\s*\);",
        f"""(CONVERSION_BASED_UNIT('{name}',#9002) LENGTH_UNIT() NAMED_UNIT(#9003));
#9001=(LENGTH_UNIT() NAMED_UNIT(*) SI_UNIT(.MILLI.,.METRE.));
#9002=LENGTH_MEASURE_WITH_UNIT(LENGTH_MEASURE({factor}),#9001);
#9003=DIMENSIONAL_EXPONENTS(1.,0.,0.,0.,0.,0.,0.);""".encode(),
        original,
    )
    assert count == 1
    with client_for(tmp_path, gmsh_root) as client:
        response = client.post(PATH, content=source)
        assert response.status_code == 200, response.text
        report = response.json()
        assert report["source_unit"] == unit
        assert report["bounds_mm"] == pytest.approx(
            [0.0, 0.0, 0.0, *([10 * factor] * 3)]
        )
        invalid = source.replace(
            f"LENGTH_MEASURE({factor})".encode(), b"LENGTH_MEASURE(2.)"
        )
        assert client.post(PATH, content=invalid).status_code == 422


def test_long_workspace(tmp_path: Path, fixtures: Path, gmsh_root: Path) -> None:
    work = tmp_path / ("长目录 " * 30 + "甲") / ("网格 " * 40 + "乙")
    assert len(str(work)) > 260
    source = (fixtures / "cube.step").read_bytes()
    with client_for(work, gmsh_root) as client:
        response = client.post(PATH, content=source)
        assert response.status_code == 200, response.text
        report = response.json()
        directory = step_mesh.mesh_root(work) / report["mesh_id"]
        assert (directory / "input.step").read_bytes() == source
        assert (
            sha256(
                client.get(f"{PATH}/{report['mesh_id']}/topology.json").content
            ).hexdigest()
            == report["topology_sha256"]
        )
        assert_inp(client.get(f"{PATH}/{report['mesh_id']}/mesh.inp").content, report)
        assert client.post(PATH, content=source).json() == report


@pytest.mark.parametrize(
    ("name", "strategy", "types", "volume"),
    [
        ("cone", "cone-rings", {"Cone": 1, "Plane": 1}, 10 * math.pi / 3),
        (
            "bore",
            "local-curvature",
            {"Cylinder": 1, "Plane": 6},
            2400 - 3 * math.pi * 0.05**2,
        ),
        (
            "sleeve",
            "dense-curvature",
            {"Cylinder": 2, "Plane": 2},
            12 * math.pi * (100 - 9.92**2),
        ),
        (
            "complex-flange",
            "default",
            {"Cylinder": 8, "Plane": 3, "Cone": 1},
            1665 * math.pi,
        ),
        (
            "complex-blind",
            "cone-rings",
            {"Cylinder": 1, "Plane": 2, "Cone": 1},
            (375 - 10 / 3) * math.pi,
        ),
        ("stack", "default", {"Plane": 12}, 2000),
    ],
)
@pytest.mark.parametrize("order", [1, 2])
def test_real_face_coverage(
    tmp_path: Path,
    fixtures: Path,
    gmsh_root: Path,
    name: str,
    strategy: str,
    types: dict[str, int],
    volume: float,
    order: int,
) -> None:
    folder = (
        Path(__file__).resolve().parents[2] / "examples/personal-v1"
        if name.startswith("complex-")
        else fixtures
    )
    src = (folder / f"{name}.step").read_bytes()
    with client_for(tmp_path, gmsh_root) as client:
        response = client.post(f"{PATH}?order={order}", content=src)
        assert response.status_code == 200, response.text
        report = response.json()
        assert report["strategy"] == strategy
        assert report["volume_mm3"] == pytest.approx(volume, rel=1e-9)
        assert report["mesh_volume_mm3"] == pytest.approx(volume, rel=0.1)
        assert report["min_quality"] >= 0.01 and report["min_det_jac"] > 0
        url = f"{PATH}/{report['mesh_id']}"
        data = client.get(f"{url}/mesh.inp").content
        assert_inp(data, report)
        mapping = client.get(f"{url}/topology.json")
        assert (
            mapping.status_code == 200
            and mapping.headers["content-type"] == "application/json"
        )
        assert sha256(mapping.content).hexdigest() == report["topology_sha256"]
        obj = mapping.json()
        assert obj["schema"] == 1 and obj["mesh_sha256"] == sha256(data).hexdigest()
        faces = obj["faces"]
        assert Counter(f["kind"] for f in faces) == types
        assert len({f["id"] for f in faces}) == len(faces)
        assert all(f["id"] > 0 and f["sides"] for f in faces)
        assert {f["body"] for f in faces} == set(range(1, report["solids"] + 1))

    # 独立从导出的四面体重建所有外侧，按 S1..4 对角点号排除相应边及中点。
    deck = parse_model(data.decode("ascii") + SETTINGS)
    occurrences: Counter[tuple[int, ...]] = Counter()
    sides: dict[tuple[int, int], tuple[int, ...]] = {}
    parts: dict[int, set[int]] = {1: set(), 2: set()}
    for i, (_, nodes) in enumerate(deck.cells, 1):
        if name == "stack":
            height = sum(deck.points[n - 1][2] for n in nodes[:4]) / 4
            parts[1 if height < 10 else 2].update(nodes)
        for side, opposite in enumerate("4312", 1):
            local = ("1", "2", "3", "4", "12", "23", "31", "14", "24", "34")
            key = tuple(
                sorted(
                    n
                    for n, j in zip(nodes, local[: len(nodes)], strict=True)
                    if opposite not in j
                )
            )
            occurrences[key] += 1
            sides[i, side] = key
    assert set(occurrences.values()) <= {1, 2}
    remaining = {pair for pair, key in sides.items() if occurrences[key] == 1}
    interfaces = []
    for face in faces:
        selected: set[int] = set()
        for element, side in face["sides"]:
            remaining.remove((element, side))
            selected.update(sides[element, side])
        if name == "stack":
            assert selected <= parts[face["body"]]
            if all(deck.points[n - 1][2] == 10 for n in selected):
                interfaces.append(face["body"])
    assert not remaining
    if name == "stack":
        assert sorted(interfaces) == [1, 2] and parts[1].isdisjoint(parts[2])
        assert Counter(f["body"] for f in faces) == {1: 6, 2: 6}
    if name in ("cone", "complex-blind"):
        tip_z = 10 if name == "cone" else 5
        assert any(math.dist(p, (0, 0, tip_z)) < 1e-8 for p in deck.points)


def test_retained_b4_cache(tmp_path: Path, fixtures: Path, gmsh_root: Path) -> None:
    source = (fixtures / "cube.step").read_bytes()
    root = step_mesh.mesh_root(tmp_path)
    with client_for(tmp_path, gmsh_root) as client:
        summary = client.post(PATH, content=source).json()
        new_id = summary["mesh_id"]
        data = client.get(f"{PATH}/{new_id}/mesh.inp").content
        assert (
            sha256(data).hexdigest()
            == "06f94428a45e3e035de309d649389f406679f5bf2a42461b79103e6fb83ef9ed"
        )
        legacy_id = sha256(
            json.dumps(
                ["step-v2", "4.15.2", sha256(source).hexdigest(), 0.0, 1, 5]
            ).encode()
        ).hexdigest()
        assert legacy_id != new_id
        old = root / legacy_id
        old.mkdir()
        summary.pop("strategy")
        summary.pop("topology_sha256")
        summary["mesh_id"] = legacy_id
        raw = json.dumps(summary).encode()
        (old / "input.step").write_bytes(source)
        (old / "mesh.inp").write_bytes(data)
        (old / "summary.json").write_bytes(raw)
        (old / "summary.sha256").write_bytes(sha256(raw).digest())
        assert client.get(f"{PATH}/{legacy_id}/mesh.inp").content == data
        assert client.get(f"{PATH}/{legacy_id}/topology.json").status_code == 404
        assert client.post(PATH, content=source).json()["mesh_id"] == new_id
        assert (old / "summary.json").read_bytes() == raw
        # 新版本缺文件不能降级为 B4。
        (root / new_id / "topology.json").rename(root / new_id / "missing")
        assert client.get(f"{PATH}/{new_id}/topology.json").status_code == 409
        assert client.post(PATH, content=source).status_code == 409


def test_face_mismatch_blocks_export() -> None:
    model = Mock()
    model.getEntities.return_value = [(3, 1)]
    model.getBoundary.return_value = [(2, 1)]
    model.getType.return_value = "Plane"
    for triangles in ([], [1, 2, 3], [1, 2, 3, 1, 3, 2], [1, 2, 99]):
        model.mesh.getElements.return_value = (
            [2],
            [list(range(len(triangles) // 3))],
            [triangles],
        )
        with pytest.raises(InvalidStep):
            topology_bytes(model, 1, [1], [[1, 2, 3, 4]], b"mesh")
    with pytest.raises(InvalidStep, match="非流形"):
        topology_bytes(
            model, 1, [1, 1, 1], [[1, 2, 3, 4], [1, 3, 2, 5], [1, 2, 3, 6]], b"mesh"
        )


def test_disconnect_through_middleware(tmp_path: Path) -> None:
    # 模拟本机入口的 BaseHTTPMiddleware。断连消息可能要等下一个调度周期才能读到。
    app = FastAPI()
    app.include_router(step_mesh_router(tmp_path, tmp_path))

    @app.middleware("http")
    async def local(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        return await call_next(request)

    async def run() -> None:
        uploaded = False
        responses: list[int] = []
        scope: Scope = {
            "type": "http",
            "method": "POST",
            "scheme": "http",
            "path": PATH,
            "query_string": b"",
            "headers": [],
            "http_version": "1.1",
        }

        async def receive() -> Message:
            nonlocal uploaded
            if not uploaded:
                uploaded = True
                return {"type": "http.request", "body": HEADER, "more_body": False}
            await checkpoint()
            return {"type": "http.disconnect"}

        async def send(msg: Message) -> None:
            if msg["type"] == "http.response.start":
                responses.append(msg["status"])

        await app(scope, receive, send)
        assert responses == [499]

    with (
        patch.object(step_mesh, "check_gmsh"),
        patch.object(subprocess, "Popen") as launch,
    ):
        anyio.run(run)
        launch.assert_not_called()
    assert not list((tmp_path / "step-mesh").iterdir())
