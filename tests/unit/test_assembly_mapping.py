"""AC-025。交换实例、变换、逐面重选和旧确认保护。"""

import json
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
from vibe_engineering.solver import topology_mapping as mapping
from vibe_engineering.solver.step_mesh import mesh_root

URL = "/api/personal/topology-mapping"
type Record = dict[str, Any]


def digest(value: object) -> str:
    return sha256(json.dumps(value, separators=(",", ":")).encode()).hexdigest()


def surface(origins: list[int]) -> mapping.Surface:
    points: geo.Points = {}
    faces = {}
    for number, x in enumerate(origins, 1):
        n = (number - 1) * 4
        points.update(
            {n + 1: (x, 0, 0), n + 2: (x + 3, 0, 0), n + 3: (x, 4, 0), n + 4: (x, 0, 5)}
        )
        for j, nodes in enumerate(((1, 2, 3), (1, 2, 4), (2, 3, 4), (1, 3, 4)), 1):
            tri = tuple(n + i for i in nodes)
            faces[n + j] = geo.Face(
                n + j, number, "Plane", {(number, j): tri}, set(tri)
            )
    return mapping.Surface(faces, points)


def mesh_ref(key: str) -> Record:
    return {
        "mesh_id": digest(key),
        "input_sha256": digest([key, 1]),
        "mesh_sha256": digest([key, 2]),
        "topology_sha256": digest([key, 3]),
        "nodes": 8,
        "elements": 2,
        "element_type": "C3D4",
        "source_unit": "mm",
    }


def review(result: Record) -> Record:
    return {
        "review_sha256": result["review_sha256"],
        "target_selection_sha256": result["target"]["support"]["selection_sha256"],
        "selections": [
            {"label": p["label"], "ids": p["target"]["ids"]}
            for p in result["positions"]
        ],
    }


def pick(item: Record, target: int, rotate: bool = False) -> Record:
    (chosen,) = [
        o
        for o in item["options"]
        if o["target_body"] == target
        and o["rotation"][2][2] > 0.999999
        and o["rotation"][1 if rotate else 0][0] > 0.999999
    ]
    return {
        "source_body": item["source_body"],
        "target_body": target,
        "transform_sha256": chosen["transform_sha256"],
    }


def test_two_instanced_tetrahedra_and_shared_nodes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src, dst = surface([-10, 10]), surface([-3, 20])
    source, target = mesh_ref("source"), mesh_ref("target")

    def read(root: Path, ref: mapping.Mesh) -> mapping.Surface:
        return src if ref.mesh_id == source["mesh_id"] else dst

    monkeypatch.setattr(mapping, "_read", read)
    ids = [1, 2, 8]
    spec: Record = {
        "source": source,
        "target": target,
        "ids": ids,
        "selection_sha256": digest(
            [ids, [[1, 1], [1, 2], [2, 4]], [1, 2, 3, 4, 5, 7, 8]]
        ),
    }
    app = FastAPI()
    app.include_router(mapping_router(tmp_path))
    with TestClient(app) as client:

        def check(data: Record, status: int = 200) -> Record:
            reply = client.post(URL, json=data)
            assert reply.status_code == status, reply.text
            return dict(reply.json())

        initial = check(spec)
        assert initial["instance_coverage"] == "2/2"
        assert not initial["pairs"] and not initial["target"]["support"]["ids"]
        assert initial == check({**spec, "ids": ids[::-1]})
        a, b = initial["instances"]
        assert a["ids"] == [1, 2] and len(a["options"]) == len(b["options"]) == 2
        assert a["adjacencies"] == 6
        pairs = [pick(a, 2), pick(b, 1)]
        bound = {**spec, "pairs": pairs}
        result = check(bound)
        assert result["coverage"] == "3/3"
        assert result == check({**bound, "pairs": pairs[::-1]})
        assert result["source"]["support"]["dofs"] == 21
        assert result["target"]["support"]["ids"] == [4, 5, 6]
        assert result["target"]["support"]["corner_sha256"] == digest(
            [1, 3, 4, 5, 6, 7, 8]
        )
        receipt = review(result)
        final = {**bound, "review": receipt}
        assert check(final)["ids"] == [4, 5, 6]
        wrong = deepcopy(receipt)
        rows = wrong["selections"]
        rows[0]["ids"], rows[1]["ids"] = rows[1]["ids"], rows[0]["ids"]
        changes: list[Record] = [
            {"pairs": None},
            {"pairs": []},
            {"pairs": pairs[:1]},
            {"pairs": pairs * 2},
            {"pairs": [pick(a, 1), pick(b, 1)]},
            {"pairs": [pick(a, 1), pick(b, 2)]},
            {"pairs": [{**pairs[0], "transform_sha256": digest("wrong")}, pairs[1]]},
            {"pairs": [{**pairs[0], "source_body": True}, pairs[1]]},
            {"pairs": [{**pairs[0], "rotation": []}, pairs[1]]},
            {"target": mesh_ref("remesh")},
            {"review": wrong},
            {"review": {**receipt, "target_selection_sha256": "0" * 64}},
            {"selection_sha256": "0" * 64},
            {"ids": [1, 2, 2, 8]},
        ]
        for change in changes:
            check({**final, **change}, 422)
        # 故意改动支承以外的一片面，不能只凭未变化的局部选区复用配对。
        dst.faces[3].kind = "BSpline"
        assert check(spec)["instance_coverage"] == "1/2"
        check(final, 422)
        # 只映射一个实体时，仍要求用户明确配对。
        subset = {
            **spec,
            "ids": [1],
            "selection_sha256": digest([[1], [[1, 1]], [1, 2, 3]]),
        }
        (item,) = check(subset)["instances"]
        assert item["complete"] and len(item["options"]) == 1
        check({**subset, "pairs": [pairs[0]]}, 422)
        assert check({**subset, "pairs": [pick(item, 2)]})["coverage"] == "1/1"


@pytest.mark.parametrize("holes", [False, True])
def test_real_assembly_step(tmp_path: Path, holes: bool) -> None:
    if not os.getenv("VE_ASSEMBLY_FIXTURES") or not os.getenv("VE_STEP_GMSH"):
        pytest.skip("实机验收需要 VE_ASSEMBLY_FIXTURES 和 VE_STEP_GMSH")
    files = Path(os.environ["VE_ASSEMBLY_FIXTURES"])
    app = FastAPI()
    app.include_router(step_mesh_router(tmp_path, Path(os.environ["VE_STEP_GMSH"])))
    app.include_router(mapping_router(tmp_path))
    prefix = "holes-" if holes else ""
    with TestClient(app) as client:

        def mesh(name: str, size: int, order: int) -> Record:
            reply = client.post(
                f"/api/personal/step-mesh?size_mm={size}&order={order}&fineness=5",
                content=(files / f"{name}.step").read_bytes(),
            )
            assert reply.status_code == 200, reply.text
            return {k: reply.json()[k] for k in mapping.Mesh.model_fields}

        def post(body: Record) -> Record:
            reply = client.post(URL, json=body)
            assert reply.status_code == 200, reply.text
            return dict(reply.json())

        source = mesh(prefix + "source", 4, 2)
        target = mesh(prefix + "target", 3, 1)
        ids = [7, 14, 20] if holes else [2, 12, 18]
        folder = mesh_root(tmp_path) / source["mesh_id"]
        data = json.loads((folder / "topology.json").read_bytes())
        sides = sorted(s for f in data["faces"] if f["id"] in ids for s in f["sides"])
        rows = (folder / "mesh.inp").read_text().split("*ELEMENT,")[1].splitlines()[1:]
        cells = {int(s.split(",")[0]): list(map(int, s.split(",")[1:])) for s in rows}
        offsets = (
            (0, 1, 2, 4, 5, 6),
            (0, 1, 3, 4, 8, 7),
            (1, 2, 3, 5, 9, 8),
            (2, 0, 3, 6, 7, 9),
        )
        nodes = sorted({cells[e][i] for e, s in sides for i in offsets[s - 1]})
        spec = {
            "source": source,
            "target": target,
            "ids": ids,
            "selection_sha256": digest([ids, sides, nodes]),
        }
        initial = post(spec)
        first, second, third = initial["instances"]
        pairs = [pick(first, 3, True), pick(second, 2), pick(third, 1)]
        bound = {**spec, "pairs": pairs}
        result = post(bound)
        receipt = review(result)
        accepted = post({**bound, "review": receipt})
        assert accepted["reviewed"] and accepted["ids"] == (
            [6, 13, 20] if holes else [6, 12, 14]
        )
        assert accepted["source"]["support"]["dof_sha256"] == digest(
            [[n, 1, 3] for n in nodes]
        )
        assert accepted["source"]["support"]["mids"] > 0
        assert accepted["target"]["support"]["mids"] == 0
        a = next(r for r in accepted["positions"] if r["source"]["body"] == 1)
        if holes:
            assert a["target"]["center_mm"] == pytest.approx([48, 8, 4])
            assert a["target"]["radius_mm"] == pytest.approx(3)
            assert a["target"]["length_mm"] == pytest.approx(8)
        else:
            assert a["target"]["axis"] == pytest.approx([0, 1, 0])
            missing = {**spec, "target": mesh("missing", 3, 1)}
            assert post(missing)["instance_coverage"] == "2/3"
            assert (
                client.post(URL, json={**missing, "review": receipt}).status_code == 422
            )
            remesh = {**spec, "target": mesh("target", 5, 2)}
            assert (
                client.post(
                    URL, json={**remesh, "pairs": pairs, "review": receipt}
                ).status_code
                == 422
            )
    assert not (tmp_path / "model-jobs").exists()
