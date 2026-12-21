"""AC-025。独立检查可行方向、反射拒绝及整圈内环的拓扑依据。"""

import math
from copy import deepcopy

import pytest
from vibe_engineering.solver import connector_geometry as geo
from vibe_engineering.solver.assembly_mapping_geometry import body_regions, transforms
from vibe_engineering.solver.topology_mapping_geometry import Region


def tetrahedron(*, rotate: bool = False, reflect: bool = False) -> list[Region]:
    points: geo.Points = {
        1: (0, 0, 0),
        2: (3, 0, 0),
        3: (0, 4, 0),
        4: (0, 0, 5),
    }
    if rotate:
        # R = Rz(arctan(4/3)) Rx(arctan(12/5))
        for i, (x, y, z) in points.items():
            y, z = (5 * y - 12 * z) / 13, (12 * y + 5 * z) / 13
            points[i] = (7 + (3 * x - 4 * y) / 5, -6 + (4 * x + 3 * y) / 5, 17 + z)
    if reflect:
        points = {i: (-x, y, z) for i, (x, y, z) in points.items()}
    faces = {}
    for i, tri in enumerate(((1, 3, 2), (1, 2, 4), (1, 4, 3), (2, 3, 4)), 1):
        a, b, c = tri
        key = 10 - i if rotate else i
        faces[key] = geo.Face(
            key, 1, "Plane", {(i, 2): (a, c, b) if reflect else tri}, set(tri)
        )
    return body_regions(faces, points)


def test_oblique_rigid_motion_resolves_all_faces_and_excludes_reflection() -> None:
    src, dst = tetrahedron(), tetrahedron(rotate=True)
    (pose,) = transforms(src, dst[::-1])
    assert pose.translation_mm == pytest.approx((7, -6, 17))
    assert pose.point((3, 0, 0)) == pytest.approx((8.8, -3.6, 17))
    assert {i: r.ids for i, r in pose.mapping.items()} == {
        i: [10 - i] for i in range(1, 5)
    }
    assert not transforms(src, tetrahedron(rotate=True, reflect=True))
    assert not transforms(src, dst[1:])
    changed = deepcopy(dst)
    changed[0].axis = geo._scale(changed[0].axis, -1)
    assert not transforms(src, changed)
    changed = deepcopy(dst)
    # 即使面数、面积和形心都对，边界中重复一条线段仍不可接受。
    a, b, _ = changed[0].outline
    changed[0].outline = (a, b, b)
    assert not transforms(src, changed)


def aperture(n: int, *, detached: bool = False) -> list[Region]:
    # 6 × 6 平面带半径 1 的同心孔，孔壁和平面沿内环共享整圈角点。
    points: geo.Points = {}
    plane = geo.Face(1, 1, "Plane", {}, set())
    wall = geo.Face(2, 1, "Cylinder", {}, set())
    for i in range(n):
        theta = math.pi / 4 + math.tau * i / n
        x, y = math.cos(theta), math.sin(theta)
        r = 3 / max(abs(x), abs(y))
        a, b = i + 1, (i + 1) % n + 1
        points[a] = (r * x, r * y, 2)
        points[n + a] = (x, y, 2)
        points[2 * n + a] = (x, y, 0)
        plane.triangles[2 * a, 2] = a, b, n + b
        plane.triangles[2 * a + 1, 2] = a, n + b, n + a
        h = 3 * n if detached else n
        points[h + a] = points[n + a]
        wall.triangles[4 * n + 2 * a, 2] = 2 * n + a, h + a, 2 * n + b
        wall.triangles[4 * n + 2 * a + 1, 2] = 2 * n + b, h + a, h + b
    return body_regions({1: plane, 2: wall}, points)


def test_hole_rim_requires_shared_edges_across_densities() -> None:
    source, target = aperture(8), aperture(12)
    assert len(transforms(source, target)) == 4
    for regions in (source, target):
        face = next(r for r in regions if not r.cylinder)
        assert face.area == pytest.approx(36 - math.pi)
        assert face.center == pytest.approx((0, 0, 2))
        assert face.describe()["rim_radius_mm"] == pytest.approx(1)
    # 相同的空间坐标不能替代有共同节点编号的孔口。
    assert not transforms(source, aperture(8, detached=True))
