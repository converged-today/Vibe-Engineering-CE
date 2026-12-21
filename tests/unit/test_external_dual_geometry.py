"""外部输入经服务端规范化后仍须通过积分点检查。"""

import pytest
from vibe_engineering.solver.model_input import InvalidModel, Vector, parse_model

BASE: list[Vector] = [(-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1)]
HEX: list[Vector] = BASE + [(x, y, 1) for x, y, _ in BASE]
TET: list[Vector] = [
    (0, 0, 0),
    (1, 0, 0),
    (0, 1, 0),
    (0, 0, 1),
    (0.5, 0, 0),
    (0.5, 0.5, 0),
    (0, 0.5, 0),
    (0, 0, 0.5),
    (0.5, 0, 0.5),
    (0, 0.5, 0.5),
]


def model(points: list[Vector]) -> str:
    nodes = [f"{i},{x},{y},{z}" for i, (x, y, z) in enumerate(points, 1)]
    return "\n".join(
        [
            "*NODE",
            *nodes,
            f"*ELEMENT,TYPE=C3D{len(points)},ELSET=ROD",
            "1," + ",".join(str(i) for i in range(1, len(points) + 1)),
            "*MATERIAL,NAME=LEFT",
            "*ELASTIC",
            "200000,0",
            "*DENSITY",
            "7.8E-9",
            "*SOLID SECTION,ELSET=ROD,MATERIAL=LEFT",
            "*STEP",
            "*FREQUENCY",
            "3",
            "*END STEP",
        ]
    )


def test_corner_positive_but_inverted_at_gauss_points() -> None:
    # 八个角点 detJ = 2, 1, 2, 1.5, .125, 3.25, .25, 1.125。
    # 在 (-1, -1, 1) / sqrt(3) 处为 -0.1213273831。
    with pytest.raises(InvalidModel, match="方向错误"):
        parse_model(model(BASE + [(0, 1, 3), (0, 2, 1), (-2, -4, 3), (-1, -2, 2)]))


@pytest.mark.parametrize("points", [TET, HEX])
def test_translated_elements(points: list[Vector]) -> None:
    far = [(x + 10**7, y - 10**7, z) for x, y, z in points]
    assert parse_model(model(far)).points == far


def test_quadratic_mid_edge_fold_and_valid_curvature() -> None:
    folded = TET.copy()
    folded[4] = (0.15, 0, 0)
    with pytest.raises(InvalidModel, match="方向错误"):
        parse_model(model(folded))
    curved = TET.copy()
    curved[4] = (0.5, 0, 0.025)
    assert parse_model(model(curved)).points == curved


@pytest.mark.parametrize(
    ("connectivity", "reason"),
    [
        ("1,2,3,4", "连接与已有单元重复"),
        ("1,2,3,11", "一次与二阶单元共边"),
        ("1,5,3,11", "角点与二阶中间节点混用"),
    ],
)
def test_mixed_tetra_connectivity(connectivity: str, reason: str) -> None:
    deck = model(TET).replace(
        "*MATERIAL,",
        f"*ELEMENT,TYPE=C3D4,ELSET=ROD\n2,{connectivity}\n*MATERIAL,",
    )
    if "11" in connectivity:
        deck = deck.replace("*ELEMENT,TYPE=C3D10", "11,0,0,2\n*ELEMENT,TYPE=C3D10")
    with pytest.raises(InvalidModel, match=reason):
        parse_model(deck)
