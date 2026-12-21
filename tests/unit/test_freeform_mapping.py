"""AC-003、025。用真实 STEP 样条曲面装配核验逐体变换与支承证据。"""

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
from vibe_engineering.solver.freeform_worker import Curve, Patch, Pose, _boundary
from vibe_engineering.solver.step_mesh import mesh_root
from vibe_engineering.solver.topology_mapping import Mesh

type Record = dict[str, Any]
URL = "/api/personal/topology-mapping"


def test_curved_boundary_preserves_wires_and_edge_interiors() -> None:
    """合成双环。允许换序和反向，拒绝同端点异形边与跨环拼接。"""

    def arc(r: float, sign: int) -> Curve:
        return [
            (r * u, sign * r * (1 - u * u), 0.0) for u in (i / 8 - 1 for i in range(17))
        ]

    outer = [arc(2, 1), arc(2, -1)[::-1]]
    inner = [arc(1, -1), arc(1, 1)[::-1]]
    origin = (0.0, 0.0, 0.0)
    pose = Pose(((1, 0, 0), (0, 1, 0), (0, 0, 1)), origin)
    source = Patch(1, 1, "Plane", origin, 8, [outer, inner], [], [], 0)
    target = deepcopy(source)
    target.loops = [[e[::-1] for e in ring[::-1]] for ring in (inner, outer)]
    assert _boundary(pose, source, target) == 0
    changed = deepcopy(target)
    x, y, z = changed.loops[0][0][4]
    changed.loops[0][0][4] = (x, y + 0.01, z)
    assert math.isinf(_boundary(pose, source, changed))
    a, b = target.loops
    a[1], b[1] = b[1], a[1]
    assert math.isinf(_boundary(pose, source, target))


def _digest(data: object) -> str:
    return sha256(json.dumps(data, separators=(",", ":")).encode()).hexdigest()


def _mesh(client: TestClient, files: Path, item: Record) -> Record:
    source = (files / item["file"]).read_bytes()
    reply = client.post(
        "/api/personal/step-mesh",
        params={"size_mm": item["size"], "order": item["order"]},
        content=source,
    )
    assert reply.status_code == 200, reply.text
    data = reply.json()
    assert data["input_sha256"] == sha256(source).hexdigest() == item["sha256"]
    assert data["solids"] == len(item["parts"])
    return {k: data[k] for k in Mesh.model_fields}


def _support(folder: Path, ids: list[int]) -> Record:
    # 直接按 CalculiX 侧编号查 INP，独立于映射代码统计角点、中间节点和自由度。
    faces = json.loads((folder / "topology.json").read_bytes())["faces"]
    sides = sorted(s for f in faces if f["id"] in ids for s in f["sides"])
    rows = (folder / "mesh.inp").read_bytes().split(b"*ELEMENT,")[1].splitlines()[1:]
    cells = {int(s.split(b",")[0]): list(map(int, s.split(b",")[1:])) for s in rows}
    offsets = (
        (0, 1, 2, 4, 5, 6),
        (0, 1, 3, 4, 8, 7),
        (1, 2, 3, 5, 9, 8),
        (0, 2, 3, 6, 9, 7),
    )
    corners: set[int] = set()
    mids: set[int] = set()
    for e, side in sides:
        indices = offsets[side - 1]
        corners.update(cells[e][k] for k in indices[:3])
        if len(cells[e]) == 10:
            mids.update(cells[e][k] for k in indices[3:])
    nodes = sorted(corners | mids)
    assert nodes and corners.isdisjoint(mids)
    return {
        "ids": sorted(ids),
        "sides": len(sides),
        "nodes": len(nodes),
        "corners": len(corners),
        "mids": len(mids),
        "corner_sha256": _digest(sorted(corners)),
        "mid_sha256": _digest(sorted(mids)),
        "dofs": len(nodes) * 3,
        "dof_sha256": _digest([[n, 1, 3] for n in nodes]),
        "selection_sha256": _digest([sorted(ids), sides, nodes]),
    }


def _pick(instance: Record, expected: Record) -> Record:
    # 以构造时的安装方向区分对称解，不能默认取第一项。
    (pose,) = [
        o
        for o in instance["options"]
        if o["target_body"] == expected["target_body"]
        and all(
            a == pytest.approx(b, abs=1e-6)
            for a, b in zip(o["rotation"], expected["rotation"], strict=True)
        )
    ]
    assert pose["translation_mm"] == pytest.approx(expected["translation_mm"], abs=1e-5)
    assert pose["ids"] == [expected["target_face"]]
    return {
        "source_body": instance["source_body"],
        "target_body": pose["target_body"],
        "transform_sha256": pose["transform_sha256"],
    }


def _post(client: TestClient, spec: Record) -> Record:
    reply = client.post(URL, json=spec)
    assert reply.status_code == 200, reply.text
    return dict(reply.json())


def _check_occ(row: Record, pair: Record, manifest: Record) -> None:
    occ = row["occ"]
    tol = occ["tolerance_mm"]
    assert 0 < tol <= 1e-5
    assert occ["loops"] == 1 and occ["edges"] == 4
    assert occ["surface_samples"] >= 6 and occ["boundary_samples"] == occ["edges"] * 17
    assert 0 <= occ["max_normal_error"] <= 1e-5
    for field in ("max_surface_mm", "max_boundary_mm"):
        assert 0 <= occ[field] <= tol
    for role in ("source", "target"):
        face = row[role]
        original = manifest[role]["parts"][pair[role + "_body"] - 1]
        assert face["kind"] == original["kind"] == "BSpline surface"
        assert face["center_mm"] == pytest.approx(original["center_mm"], abs=tol)
        assert face["area_mm2"] == pytest.approx(original["area_mm2"], rel=1e-7)
        assert occ["common_area_mm2"] == pytest.approx(original["area_mm2"], rel=1e-7)
        assert 0 <= face["max_corner_mm"] <= tol
    # 用构造样件的变换核实实际定位点和该处的有向法向。
    point = [
        math.sumprod(v, row["source"]["point_mm"]) + delta
        for v, delta in zip(pair["rotation"], pair["translation_mm"], strict=True)
    ]
    normal = [math.sumprod(v, row["source"]["axis"]) for v in pair["rotation"]]
    assert math.dist(point, row["target"]["point_mm"]) <= tol
    assert math.dist(normal, row["target"]["axis"]) <= 1e-5


def test_real_freeform_assembly(tmp_path: Path) -> None:
    if not os.getenv("VE_FREEFORM_FIXTURES") or not os.getenv("VE_STEP_GMSH"):
        pytest.skip("实机验收需要 VE_FREEFORM_FIXTURES 和 VE_STEP_GMSH")
    gmsh = Path(os.environ["VE_STEP_GMSH"])
    files = Path(os.environ["VE_FREEFORM_FIXTURES"])
    manifest = json.loads((files / "manifest.json").read_bytes())
    src, dst, bad = (manifest[key] for key in ("source", "target", "wrong"))
    expected = {p["source_body"]: p for p in manifest["pairs"]}
    app = FastAPI()
    app.include_router(step_mesh_router(tmp_path, gmsh))
    app.include_router(mapping_router(tmp_path, gmsh))
    root = mesh_root(tmp_path)
    with TestClient(app) as client:
        source, target, wrong = (_mesh(client, files, item) for item in (src, dst, bad))
        assert src["size"] != dst["size"] and source["elements"] != target["elements"]
        assert source["element_type"] == "C3D10" and target["element_type"] == "C3D4"
        before = root / source["mesh_id"]
        after = root / target["mesh_id"]
        old = _support(before, src["ids"])
        new = _support(after, dst["ids"])
        assert old["mids"] > 0 and new["mids"] == 0
        spec = {
            "source": source,
            "target": target,
            "ids": src["ids"],
            "selection_sha256": old["selection_sha256"],
        }
        # 只有网格归档、没有受信任的 OCC 环境时，不能退回到按质心或面号匹配。
        offline = FastAPI()
        offline.include_router(mapping_router(tmp_path))
        with TestClient(offline) as unavailable:
            assert unavailable.post(URL, json=spec).status_code == 422
        first = _post(client, spec)
        assert first["instance_coverage"] == "3/3"
        assert first["coverage"] == "0/3" and not first["pairs"]
        assert not first["reviewed"] and not first["target"]["support"]["ids"]
        assert first == _post(client, {**spec, "ids": src["ids"][::-1]})
        a, b, c = first["instances"]
        for item in (a, b):
            assert sorted(o["target_body"] for o in item["options"]) == [2, 3]
        pairs = [_pick(i, expected[i["source_body"]]) for i in first["instances"]]
        bound = {**spec, "pairs": pairs}
        result = _post(client, bound)
        assert result["coverage"] == "3/3" and not result["reviewed"]
        assert result["source"]["support"] == old
        assert result["target"]["support"] == new
        for row in result["positions"]:
            pair = expected[row["source"]["body"]]
            assert row["status"] == "歧义"
            assert row["target"]["body"] == pair["target_body"]
            for role, folder in (("source", before), ("target", after)):
                face = row[role]
                assert face["ids"] == [pair[role + "_face"]]
                proof = _support(folder, face["ids"])
                assert all(face[k] == v for k, v in proof.items())
            _check_occ(row, pair, manifest)
        review = {
            "review_sha256": result["review_sha256"],
            "target_selection_sha256": new["selection_sha256"],
            "selections": [
                {"label": p["label"], "ids": p["target"]["ids"]}
                for p in result["positions"]
            ],
        }
        final = {**bound, "review": review}
        accepted = _post(client, final)
        assert accepted["reviewed"] and accepted["ids"] == new["ids"]
        assert accepted["positions"] == result["positions"]

        # 面并集不变也须拒绝跨实例调换、重复占用、未配对和旧网格确认。
        swap = deepcopy(review)
        x, y = swap["selections"][:2]
        x["ids"], y["ids"] = y["ids"], x["ids"]
        repeat = deepcopy(pairs)
        repeat[1]["target_body"] = pairs[0]["target_body"]
        # C 还有相差 180° 的可选安装方向。两种方向均落在同一面上。
        (alternate,) = [
            o
            for o in c["options"]
            if o["transform_sha256"] != pairs[2]["transform_sha256"]
        ]
        assert alternate["target_body"] == pairs[2]["target_body"]
        assert alternate["ids"] == [expected[c["source_body"]]["target_face"]]
        turned = deepcopy(pairs)
        turned[2]["transform_sha256"] = alternate["transform_sha256"]
        rotated = _post(client, {**spec, "pairs": turned})
        assert rotated["target"]["support"] == new
        assert rotated["review_sha256"] != review["review_sha256"]
        remesh = _mesh(client, files, {**dst, "size": src["size"]})
        assert remesh["mesh_id"] != target["mesh_id"]
        for change in (
            {"review": swap},
            {"pairs": repeat},
            {"pairs": turned},
            {"pairs": None},
            {"target": remesh},
            {"target": wrong},
        ):
            assert client.post(URL, json={**final, **change}).status_code == 422

        # 错例仅改 C 的曲面内部。即使只选其未改动的平面，也不能确认整个实例。
        good_c, bad_c = dst["parts"][0], bad["parts"][0]
        assert good_c["name"] == bad_c["name"] == "C"
        for field in ("bounds_mm", "center_mm", "volume_mm3", "area_mm2"):
            assert good_c[field] == pytest.approx(bad_c[field], abs=1e-7)
        assert math.dist(good_c["interior_mm"], bad_c["interior_mm"]) > 1
        assert wrong["input_sha256"] != target["input_sha256"]
        blocked = _post(client, {**spec, "target": wrong})
        assert blocked["instance_coverage"] == "2/3"
        assert not blocked["instances"][2]["options"]
        faces = json.loads((before / "topology.json").read_bytes())["faces"]
        plane = next(
            f["id"]
            for f in faces
            if f["body"] == c["source_body"] and f["kind"] == "Plane"
        )
        subset = {
            **spec,
            "ids": [plane],
            "selection_sha256": _support(before, [plane])["selection_sha256"],
        }
        assert _post(client, subset)["instance_coverage"] == "1/1"
        assert _post(client, {**subset, "target": wrong})["instance_coverage"] == "0/1"
    assert not (tmp_path / "model-jobs").exists()
