"""第 03 章 4.2，AC-004、025。精确几何反例与真实 CE 网格分别验收。"""

import json
import math
import os
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from vibe_engineering.api.step_mesh import step_mesh_router
from vibe_engineering.api.topology_mapping import mapping_router
from vibe_engineering.solver import connector_geometry as geo
from vibe_engineering.solver.model_input import InvalidModel
from vibe_engineering.solver.step_mesh import mesh_root
from vibe_engineering.solver.surface_support import _selected
from vibe_engineering.solver.topology_mapping import Mesh
from vibe_engineering.solver.topology_mapping_geometry import regions

URL = "/api/personal/topology-mapping"
type Record = dict[str, Any]


def digest(value: object) -> str:
    return sha256(json.dumps(value, separators=(",", ":")).encode()).hexdigest()


def ring() -> tuple[dict[int, geo.Face], geo.Points]:
    # 理想八边形离散的完整孔壁，沿圆周分成左右两片。
    pts: geo.Points = {}
    faces = {i: geo.Face(i, 1, "Cylinder", {}, set()) for i in (1, 2)}
    for i in range(8):
        a = i + 1
        b = (i + 1) % 8 + 1
        for z in (0, 1):
            pts[a + 8 * z] = (
                math.cos(i * math.pi / 4),
                math.sin(i * math.pi / 4),
                2.0 * z,
            )
        face = faces[1 + i // 4]
        face.triangles[2 * a, 2] = a, a + 8, b
        face.triangles[2 * a + 1, 2] = b, a + 8, b + 8
        face.nodes.update((a, b, a + 8, b + 8))
    return faces, pts


def test_split_around_circumference_needs_both_pieces() -> None:
    faces, pts = ring()
    (only,) = regions(faces, pts, [2, 1])
    assert only.ids == [1, 2]
    assert only.area == pytest.approx(4 * math.pi)
    assert only.center == pytest.approx((0, 0, 1))
    with pytest.raises(InvalidModel, match="完整"):
        regions(faces, pts, [1])
    with pytest.raises(InvalidModel, match="单元侧"):
        regions(faces, pts, [1, 2, 3])


@pytest.mark.parametrize("defect", ["missing", "inverted", "off_axis", "outside"])
def test_incomplete_or_reversed_wall_is_not_supported(defect: str) -> None:
    faces, pts = ring()
    if defect == "missing":
        faces[1].triangles.pop((2, 2))
    elif defect == "off_axis":
        pts[1] = 1.1, 0.0, 0.0
    elif defect == "inverted":
        faces[1].triangles[2, 2] = (1, 2, 9)
    else:
        for face in faces.values():
            face.triangles = {k: tuple(reversed(v)) for k, v in face.triangles.items()}
    assert not regions(faces, pts, None)


def test_planar_outline_and_normal_are_required() -> None:
    faces = {
        1: geo.Face(1, 1, "Plane", {(1, 2): (1, 2, 3), (2, 2): (1, 3, 4)}, {1, 2, 3, 4})
    }
    points: geo.Points = {
        1: (-1.0, -1.0, 0.0),
        2: (1.0, -1.0, 0.0),
        3: (1.0, 1.0, 0.0),
        4: (-1.0, 1.0, 0.0),
    }
    (original,) = regions(faces, points, [1])
    same_area = {i: (x * 2, y / 2, z) for i, (x, y, z) in points.items()}
    (alternate,) = regions(faces, same_area, [1])
    (flipped,) = regions(faces, {i: (x, -y, z) for i, (x, y, z) in points.items()}, [1])
    assert original.matches(original)
    assert not original.matches(alternate)
    assert not original.matches(flipped)


def test_no_paths_or_duplicate_fields(tmp_path: Path) -> None:
    app = FastAPI()
    app.include_router(mapping_router(tmp_path))
    with TestClient(app) as client:
        assert client.post(URL + "?path=mesh", json={}).status_code == 422
        for raw in [b'{"source":1,"source":2}', b"{}", b"[]", b'{"path":"x"}']:
            assert (
                client.post(
                    URL, content=raw, headers={"Content-Type": "application/json"}
                ).status_code
                == 422
            )
        assert (
            client.post(
                URL,
                content=b"x" * (1024**2 + 1),
                headers={"Content-Type": "application/json"},
            ).status_code
            == 413
        )
    assert not list(tmp_path.iterdir())


def mesh(client: TestClient, step: Path, size: int, order: int = 2) -> Record:
    reply = client.post(
        f"/api/personal/step-mesh?size_mm={size}&order={order}&fineness=5",
        content=step.read_bytes(),
    )
    assert reply.status_code == 200, reply.text
    return {k: reply.json()[k] for k in Mesh.model_fields}


def selection(root: Path, ref: Record, ids: list[int]) -> tuple[str, list[int]]:
    folder = mesh_root(root) / ref["mesh_id"]
    sides, nodes = _selected(
        ids, (folder / "topology.json").read_bytes(), (folder / "mesh.inp").read_bytes()
    )
    return digest([sorted(ids), sides, nodes]), nodes


def confirmation(result: Record) -> Record:
    return {
        "review_sha256": result["review_sha256"],
        "selections": [
            {"label": p["label"], "ids": p["target"]["ids"]}
            for p in result["positions"]
            if p["target"]
        ],
        "target_selection_sha256": result["target"]["support"]["selection_sha256"],
    }


def local(root: Path) -> TestClient:
    if not os.getenv("VE_STEP_GMSH"):
        pytest.skip("设置 VE_STEP_GMSH 以实测本机 STEP 网格")
    app = FastAPI()
    app.include_router(step_mesh_router(root, Path(os.environ["VE_STEP_GMSH"])))
    app.include_router(mapping_router(root))
    return TestClient(app)


def test_real_plane_reject_changed_receipts_and_storage(tmp_path: Path) -> None:
    step = Path(__file__).resolve().parents[2] / "examples/personal-v1/cube.step"
    with local(tmp_path) as client:
        src = mesh(client, step, 3)
        dst = mesh(client, step, 2, 1)
        checksum, nodes = selection(tmp_path, src, [1])
        spec: Record = {
            "source": src,
            "target": dst,
            "ids": [1],
            "selection_sha256": checksum,
        }
        reply = client.post(URL, json=spec)
        assert reply.status_code == 200, reply.text
        result = reply.json()
        assert result["coverage"] == "1/1"
        assert not result["reviewed"] and "ids" not in result
        assert result["source"]["support"]["mids"] > 0
        assert result["source"]["support"]["dof_sha256"] == digest(
            [[n, 1, 3] for n in nodes]
        )
        assert result["target"]["support"]["mids"] == 0
        review = confirmation(result)
        assert client.post(URL, json={**spec, "review": review}).json()["reviewed"]
        for key in (
            "input_sha256",
            "mesh_sha256",
            "topology_sha256",
            "nodes",
            "elements",
            "source_unit",
            "element_type",
        ):
            for role in ("source", "target"):
                wrong = deepcopy(spec)
                wrong[role][key] = {
                    "nodes": 8,
                    "elements": 2,
                    "source_unit": "m",
                    "element_type": "C3D4" if role == "source" else "C3D10",
                }.get(key, "0" * 64)
                assert client.post(URL, json=wrong).status_code == 422
        extra: Record
        for extra in (
            {"ids": [1, 1]},
            {"ids": [True]},
            {"ids": [900]},
            {"ids": []},
            {"target": src},
            {"selection_sha256": "0" * 64},
            {"dofs": [1, 2]},
            {"review": {**review, "target_selection_sha256": "0" * 64}},
        ):
            assert client.post(URL, json={**spec, **extra}).status_code == 422
        unknown = {**dst, "mesh_id": "0" * 64}
        assert client.post(URL, json={**spec, "target": unknown}).status_code == 404
        # 仅破坏本次临时副本。再次确认必须重读两端，不可返回旧缓存。
        for entry in (src, dst):
            for name in (
                "input.step",
                "mesh.inp",
                "topology.json",
                "summary.json",
                "summary.sha256",
            ):
                file = mesh_root(tmp_path) / entry["mesh_id"] / name
                content = file.read_bytes()
                file.write_bytes(content + b"x")
                try:
                    assert (
                        client.post(URL, json={**spec, "review": review}).status_code
                        == 409
                    )
                finally:
                    file.write_bytes(content)


def test_real_front_cover(tmp_path: Path) -> None:
    if not os.getenv("VE_V1_A_STEP") or not os.getenv("VE_MAPPING_FIXTURES"):
        pytest.skip(
            "需 VE_V1_A_STEP 和 make_mapping_samples.py 生成的 VE_MAPPING_FIXTURES"
        )
    source = Path(os.environ["VE_V1_A_STEP"])
    samples = Path(os.environ["VE_MAPPING_FIXTURES"])
    with local(tmp_path) as client:
        src = mesh(client, source, 8)
        dst = mesh(client, samples / "R05-split-H01.step", 10)
        bad = mesh(client, samples / "R05-split-H01-missing-H04.step", 10)
        ids = list(range(45, 53))
        checksum, nodes = selection(tmp_path, src, ids)
        assert len(nodes) == 3476
        spec: Record = {
            "source": src,
            "target": bad,
            "ids": ids,
            "selection_sha256": checksum,
        }
        blocked = client.post(URL, json=spec).json()
        assert blocked["missing"] == ["H04"] and blocked["coverage"] == "7/8"
        assert len(blocked["target"]["support"]["ids"]) == 8
        assert len(blocked["positions"][0]["target"]["ids"]) == 2
        four = ids[::2]
        alternate = client.post(
            URL,
            json={
                **spec,
                "ids": four,
                "selection_sha256": selection(tmp_path, src, four)[0],
            },
        ).json()
        assert alternate["coverage"] == "4/4"
        assert [p["label"] for p in alternate["positions"]] == [
            "H01",
            "H03",
            "H05",
            "H07",
        ]
        rejection = client.post(URL, json={**spec, "review": confirmation(blocked)})
        assert rejection.status_code == 422 and "H04" in rejection.text
        spec["target"] = dst
        result = client.post(URL, json=spec).json()
        assert result["coverage"] == "8/8"
        assert result == client.post(URL, json={**spec, "ids": ids[::-1]}).json()
        review = confirmation(result)
        accepted = client.post(URL, json={**spec, "review": review}).json()
        assert accepted["reviewed"] and len(accepted["ids"]) == 9
        bound, target_nodes = selection(tmp_path, dst, accepted["ids"])
        support = accepted["target"]["support"]
        assert (
            support["selection_sha256"] == bound
            and len(target_nodes) == support["nodes"]
        )
        assert support["mids"] == 2190 and support["dofs"] == 3 * len(target_nodes)
        assert support["dof_sha256"] == digest([[n, 1, 3] for n in target_nodes])
        for defect in ("swap", "partial", "duplicate", "omit"):
            wrong = deepcopy(review)
            choices = wrong["selections"]
            if defect == "swap":
                choices[1]["ids"], choices[-1]["ids"] = (
                    choices[-1]["ids"],
                    choices[1]["ids"],
                )
            elif defect == "partial":
                choices[0]["ids"].pop()
            elif defect == "duplicate":
                choices[3]["ids"] = choices[0]["ids"]
            else:
                choices.pop()
            assert client.post(URL, json={**spec, "review": wrong}).status_code == 422
        assert (
            "旧确认失效"
            in client.post(URL, json={**spec, "review": review, "target": bad}).text
        )
        reverse = {
            "source": dst,
            "target": src,
            "ids": accepted["ids"],
            "selection_sha256": bound,
        }
        merged = client.post(URL, json=reverse).json()
        assert merged["positions"][0]["status"] == "合并"
        assert merged["coverage"] == "8/8"
        half = accepted["ids"][1:]
        assert (
            client.post(
                URL,
                json={
                    **reverse,
                    "ids": half,
                    "selection_sha256": selection(tmp_path, dst, half)[0],
                },
            ).status_code
            == 422
        )
    assert not (tmp_path / "model-jobs").exists()
