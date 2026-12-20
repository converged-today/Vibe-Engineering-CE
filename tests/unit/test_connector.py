"""第 04、11 章。AC-031 和 AC-053 的连接器设置分段，无求解。"""

import json
import math
import os
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from vibe_engineering.api.connector import connector_router
from vibe_engineering.api.step_mesh import step_mesh_router
from vibe_engineering.solver import connector_geometry as geom
from vibe_engineering.solver import step_mesh
from vibe_engineering.solver.connector import ConnectorSet, validate_mesh
from vibe_engineering.solver.model_input import InvalidModel

MESH = "a" * 64
API = "/api/personal/connectors"
PIN: dict[str, Any] = {
    "mesh_id": MESH,
    "id": "pin_1",
    "name": "销连接 1",
    "type": "pin",
    "enabled": True,
    "behavior": "RBE3",
    "interaction": "body",
    "rotation": "free",
    "axial": "rigid",
    "faces": [7, 15],
}
BOLT: dict[str, Any] = {
    "mesh_id": MESH,
    "id": "bolt_1",
    "name": "螺栓 1",
    "type": "bolt",
    "enabled": True,
    "behavior": "RBE2",
    "boltType": "nut",
    "head": 5,
    "nut": 11,
    "diameter": 0.005,
    "young": 2.05e11,
    "poisson": 0.28,
    "density": 7870,
    "preload": False,
}


@pytest.mark.parametrize(
    "patch",
    [
        {"mesh_id": "b" * 64},
        {"enabled": 1},
        {"behavior": "RBE1"},
        {"name": "<x>"},
        {"name": " "},
        {"id": "../copy"},
        {"faces": [7, 7]},
        {"faces": [7]},
        {"faces": [1, False]},
        {"faces": []},
        {"faces": ["7", 15]},
        {"rotation": "spring"},
        {"torsion": 2},
        {"axial": "spring", "stiffness": 0},
        {"axial": "spring", "stiffness": float("inf")},
        {
            "axial": "spring",
            "stiffness": 10,
            "display": {"stiffness": {"text": "10", "unit": "N/mm"}},
        },
        {
            "axial": "spring",
            "stiffness": 10,
            "display": {"stiffness": {"text": "10", "unit": "kN"}},
        },
        {"display": {"torsion": {"text": "10", "unit": "N·m/rad"}}},
        {"command": "ccx"},
        {"display": None},
    ],
)
def test_pin_rejects_wrong_version_inactive_values_and_false_units(
    patch: dict[str, Any],
) -> None:
    with pytest.raises(ValidationError):
        ConnectorSet.model_validate({"mesh_id": MESH, "connectors": [PIN | patch]})


@pytest.mark.parametrize(
    "patch",
    [
        {"preload": True},
        {"force": 1},
        {"diameter": 0},
        {"young": -2},
        {"poisson": -1},
        {"poisson": 0.5},
        {"density": "7800"},
        {"nutEdge": None},
        {"nut": None},
        {"thread": 15},
        {"boltType": "screw", "thread": 15},
        {"head": True},
    ],
)
def test_bolt_fields(patch: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        ConnectorSet.model_validate({"mesh_id": MESH, "connectors": [BOLT | patch]})


def test_identity_and_units() -> None:
    item = PIN | {
        "axial": "spring",
        "stiffness": 2300,
        "rotation": "spring",
        "torsion": 4,
        "display": {"stiffness": {"text": "2.30", "unit": "N/mm"}},
    }
    assert ConnectorSet.model_validate(
        {"mesh_id": MESH, "connectors": [item]}
    ).model_dump(exclude_none=True)["connectors"] == [item]
    for other in [item | {"name": "2"}, item | {"id": "2"}]:
        with pytest.raises(ValidationError, match="重复"):
            ConnectorSet.model_validate({"mesh_id": MESH, "connectors": [item, other]})


def test_cylinder_requires_closed_rims_and_constant_radius() -> None:
    # 两端环均位于 yz 平面。对锥面、缺口和中间鼓包均不能只凭类型放行。
    points: geom.Points = {}
    tris: dict[geom.Side, tuple[int, ...]] = {}
    for k in range(3):
        for i in range(8):
            n = 8 * k + i
            points[n] = (k * 4.0, math.cos(i * math.pi / 4), math.sin(i * math.pi / 4))
            if k:
                j = 8 * k + (i + 1) % 8
                tris[n, 1] = (n - 8, j - 8, j)
                tris[n, 2] = (n - 8, j, n)
    face = geom.Face(1, 1, "Cylinder", tris, set(points))
    loops = geom._loops(face)
    cyl = geom._cylinder(face, points, loops)
    assert cyl and cyl.center_mm == pytest.approx((4, 0, 0))
    assert cyl.radius_mm == pytest.approx(1)
    assert geom.coaxial(
        cyl,
        cyl.model_copy(
            update={
                "axis": (-1.0, 0.0, 0.0),
                "center_mm": (12.0, 0.0, 0.0),
                "radius_mm": 2.0,
            }
        ),
    )
    assert not geom.coaxial(cyl, cyl.model_copy(update={"axis": (0.0, 1.0, 0.0)}))
    assert geom._cylinder(face, points | {8: (4, 1.1, 0)}, loops) is None
    assert geom._cylinder(face, points | {0: (0, 1.2, 0)}, loops) is None
    del tris[8, 1]
    assert geom._cylinder(face, points, geom._loops(face)) is None


def _client(work: Path, gmsh: Path | None = None) -> TestClient:
    app = FastAPI()
    app.include_router(connector_router(work))
    if gmsh:
        app.include_router(step_mesh_router(work, gmsh))
    return TestClient(app)


def test_api_rejects_extra_fields_duplicates_and_execution(tmp_path: Path) -> None:
    client = _client(tmp_path)
    url = API + "/candidates"
    assert client.post(url, json={"mesh_id": MESH}).status_code == 404
    assert client.post(url + "?file=a", json={"mesh_id": MESH}).status_code == 422
    assert client.post(url, json={"mesh_id": MESH, "command": "ccx"}).status_code == 422
    assert (
        client.post(
            url, headers={"Content-Type": "application/json"}, content=b'{"x":0,"x":1}'
        ).status_code
        == 422
    )
    assert (
        client.post(
            url,
            headers={"Content-Type": "application/json"},
            content=b"x" * (2**20 + 1),
        ).status_code
        == 413
    )
    assert (
        client.post(
            API + "/validate",
            json={"mesh_id": MESH, "connectors": [PIN | {"torsion": 3}]},
        ).status_code
        == 422
    )
    assert client.post(API + "/jobs", json={}).status_code == 404
    assert not list(tmp_path.iterdir())


def _generate(client: TestClient, name: str, order: int) -> str:
    source = Path(__file__).parents[2] / f"examples/personal-v1/connector-{name}.step"
    response = client.post(
        f"/api/personal/step-mesh?order={order}", content=source.read_bytes()
    )
    assert response.is_success, response.text
    result = response.json()
    assert sha256(source.read_bytes()).hexdigest() == result["input_sha256"]
    return str(result["mesh_id"])


@pytest.mark.parametrize(("sample", "order"), [("pins", 1), ("tilted", 2)])
def test_native_connector_geometry_and_portable_restore(
    tmp_path: Path, sample: str, order: int
) -> None:
    if not (env := os.getenv("VE_STEP_GMSH")):
        pytest.skip("设置 VE_STEP_GMSH 以运行原生网格复核。")
    work = tmp_path / ("销连接 中文路径 " * 14 + "甲") / ("实体与地 " * 20 + "乙")
    client = _client(work, Path(env))
    mid = _generate(client, sample, order)
    root = step_mesh.mesh_root(work)
    _, mesh = step_mesh.read_mesh(root, mid)
    topo = step_mesh.read_topology(root, mid)
    parsed = json.loads(topo)
    ids = [7, 15] if order == 1 else [9, 19]
    ref = {"mesh_id": mid}
    pin = PIN | ref | {"faces": ids}
    payload = ref | {"connectors": [pin]}
    url = API + "/validate"
    candidate = client.post(API + "/candidates", json=ref).json()
    assert candidate["topology_sha256"] == sha256(topo).hexdigest()
    by_id = {f["id"]: f for f in candidate["faces"]}
    assert sum(f["cylinder"] is not None for f in by_id.values()) == 4
    if order == 2:
        assert by_id[6]["cylinder"] is None and by_id[16]["cylinder"] is None
        assert abs(by_id[9]["cylinder"]["axis"][2]) == pytest.approx(0.9271727852)
    for i in ids:
        assert by_id[i]["cylinder"]["radius_mm"] == pytest.approx(3)
        assert by_id[i]["cylinder"]["length_mm"] == pytest.approx(6)
    result = client.post(url, json=payload).json()
    assert result["solver_ready"] is False and "尚未转换" in result["message"]
    assert result["connectors"] == [pin]
    settings = ConnectorSet.model_validate(payload)
    active = validate_mesh(mid, mesh, topo, settings)
    assert result["active"] == [active[0].model_dump()]
    assert active[0].bodies == [1, 2]
    # 独立回读 INP，包括 C3D10 的三个中间节点，与运行时覆盖摘要交叉核对。
    sides = sorted(
        pair for f in parsed["faces"] if f["id"] in ids for pair in f["sides"]
    )
    mapping = (
        (1, 2, 3, 5, 6, 7),
        (1, 2, 4, 5, 9, 8),
        (2, 3, 4, 6, 10, 9),
        (3, 1, 4, 7, 8, 10),
    )
    cells = {
        int(r.split(",")[0]): list(map(int, r.split(",")))
        for r in mesh.decode().split("*ELEMENT")[1].splitlines()[1:]
    }
    labels = sorted(
        {cells[e][i] for e, s in sides for i in mapping[s - 1][: 3 * order]}
    )
    assert len(labels) == active[0].node_count and len(sides) == active[0].side_count
    assert (
        sha256(
            json.dumps([ids, sides, labels], separators=(",", ":")).encode()
        ).hexdigest()
        == active[0].selection_sha256
    )
    with pytest.raises(InvalidModel, match="其他网格"):
        validate_mesh(MESH, mesh, topo, settings)
    with pytest.raises(InvalidModel, match="不符"):
        validate_mesh(mid, mesh + b" ", topo, settings)
    parsed["faces"][0]["sides"].append(sides[0])
    with pytest.raises(InvalidModel, match="单元侧"):
        validate_mesh(mid, mesh, json.dumps(parsed).encode(), settings)
    e, s = sides[0]
    for extra, reason in [
        ({"support_ids": [4 * (e - 1) + s + max(by_id)]}, "支承"),
        ({"support_ids": [ids[0]]}, "支承"),
        ({"contact_ids": [ids[1]]}, "接触"),
    ]:
        with pytest.raises(InvalidModel, match=reason):
            validate_mesh(mid, mesh, topo, ConnectorSet.model_validate(payload | extra))
    changes: list[tuple[dict[str, Any], str]] = [
        ({"faces": [ids[0], ids[1] + 1]}, "不同轴"),
        ({"faces": [ids[0], ids[0] + 1]}, "两个部件"),
        ({"faces": [1 if order == 1 else 6, ids[1]]}, "完整圆柱"),
        ({"faces": [ids[0], 30000]}, "当前网格"),
        ({"interaction": "ground"}, "一个实体"),
    ]
    for change, reason in changes:
        response = client.post(url, json=ref | {"connectors": [pin | change]})
        assert response.status_code == 422 and reason in response.json()["detail"]
    clone = pin | {"id": "copy", "name": "销副本"}
    assert client.post(url, json=ref | {"connectors": [pin, clone]}).status_code == 422
    disabled = client.post(
        url, json=ref | {"connectors": [pin, clone | {"enabled": False}]}
    ).json()
    assert (
        disabled["active"] == result["active"]
        and disabled["settings_sha256"] == result["settings_sha256"]
    )
    if order == 1:
        bolt = BOLT | ref
        screw = {k: v for k, v in bolt.items() if k != "nut"} | {
            "boltType": "screw",
            "thread": 15,
        }
        for item in (
            bolt,
            bolt | {"headEdge": 7, "nutEdge": 15, "preload": True, "force": 1000},
            screw,
        ):
            assert (
                client.post(url, json=ref | {"connectors": [item]}).status_code == 200
            )
        for invalid in (
            bolt | {"nut": 3},
            bolt | {"headEdge": 15},
            bolt | {"headEdge": 8, "nutEdge": 15},
            screw | {"thread": 11},
        ):
            assert (
                client.post(url, json=ref | {"connectors": [invalid]}).status_code
                == 422
            )
        assert (
            client.post(url, json=ref | {"connectors": [pin, screw]}).status_code == 422
        )
    (root / mid / "topology.json").write_bytes(topo + b" ")
    assert client.post(url, json=payload).status_code == 409
