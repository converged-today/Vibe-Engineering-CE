"""三角面归属和跨实例独立固定检查。"""

import json
from hashlib import sha256

import pytest
from vibe_engineering.solver.model_input import InvalidModel
from vibe_engineering.solver.surface_support import _assembly_selected

MESH = b"""*NODE
1,0,0,0
2,1,0,0
3,0,1,0
4,0,0,1
5,2,0,0
6,3,0,0
7,2,1,0
8,2,0,1
*ELEMENT,TYPE=C3D4,ELSET=SOLID
1,1,2,3,4
2,5,6,7,8
"""


def topology(reassign: bool = False) -> bytes:
    return json.dumps(
        {
            "schema": 1,
            "mesh_sha256": sha256(MESH).hexdigest(),
            "faces": [
                {
                    "body": 3 - body if reassign and side == 1 else body,
                    "kind": "Plane",
                    "id": 4 * body + side,
                    "sides": [[body, side]],
                }
                for body in (1, 2)
                for side in range(1, 5)
            ],
        }
    ).encode()


def test_two_independent_regions() -> None:
    sides, nodes = _assembly_selected([10, 5], topology(), MESH, 2)
    assert sides == [(1, 1), (2, 2)]
    assert nodes == [1, 2, 3, 5, 6, 8]


@pytest.mark.parametrize("ids", [[5], [9], [5, 6], [5, 9, 9], [5, 17], []])
def test_fixed_every_body_with_whole_faces(ids: list[int]) -> None:
    with pytest.raises(InvalidModel):
        _assembly_selected(ids, topology(), MESH, 2)


def test_body_label_swap_cannot_mask_missing_support() -> None:
    with pytest.raises(InvalidModel):
        _assembly_selected([5, 6], topology(True), MESH, 2)
