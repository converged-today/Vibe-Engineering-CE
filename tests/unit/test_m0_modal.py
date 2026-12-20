"""离线拒绝用例和解析测试。无需 Gmsh 或 ccx，不生成签署记录。"""

import math
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest


@pytest.fixture
def modal(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    return import_module("m0_modal")


def test_c3d10_checks_every_edge(modal: ModuleType) -> None:
    data = import_module("m0_modal_input")
    nodes = {
        1: (0, 0, 0),
        2: (2, 0, 0),
        3: (0, 2, 0),
        4: (0, 0, 2),
        5: (1, 0, 0),
        6: (1, 1, 0),
        7: (0, 1, 0),
        8: (0, 0, 1),
        9: (1, 0, 1),
        10: (0, 1, 1),
    }
    row = [35, *range(1, 11)]
    surface, mids, volume = data.topology(nodes, [row])
    assert len(surface) == 4 and len(mids) == 6
    assert volume == pytest.approx(8 / 6)
    with pytest.raises(ValueError, match="中间节点"):
        data.topology(nodes, [row[:-2] + [10, 9]])
    with pytest.raises(ValueError, match="重复"):
        data.topology(nodes, [row, row])
    with pytest.raises(ValueError, match="未知节点"):
        data.topology(nodes, [row[:-1] + [12]])


@pytest.fixture
def source(modal: ModuleType) -> tuple[dict[str, Any], bytes, dict[str, Any]]:
    data = import_module("m0_modal_input")
    step = b"SI_UNIT(.MILLI.,.METRE.)"
    digest = sha256(step).hexdigest()
    area = 24 * math.tau
    volume = math.pi * (60**2 - 12**2 - 8 * 4**2) * 6 + 8 * 22 * 6 * 4
    rev = {
        "step_sha256": digest,
        "rib_mm": 4,
        "unit": "mm",
        "solids": 1,
        "mass_kg": volume * 2.7e-6,
        "volume_mm3": volume,
        "cylinders_x_y_radius_mm": {k: [*xy, 4] for k, xy in data.HOLES.items()},
    }
    geo = {
        "revisions": {"R04": rev},
        "material": dict(data.MATERIAL),
        "source": "合成格式测试",
    }
    mesh = {
        "step_sha256": digest,
        "units": "mm",
        "volume_tag": 1,
        "coverage": "8/8",
        "case": "nominal",
        "status": "已生成",
        "ambiguous": [],
        "missing": [],
        "fixed_dofs": [1, 2, 3],
        "element_type": "C3D10",
        "second_order_linear": True,
        "midside_edges": [[i + 1, j + 1] for i, j in data.EDGES],
        "cad_volume_mm3": volume,
        "gmsh_version": "测试",
        "nodes": [],
        "elements": [],
        "quality": {"minSICN": 1, "minDetJac": 1, "mesh_volume_mm3": volume},
        "supports": {k: [i] for i, k in enumerate(data.HOLES, 1)},
        "faces": {
            k: [
                {
                    "tag": i,
                    "axis_xy_mm": xy,
                    "area_mm2": area,
                    "z_mm": [0, 6],
                    "sides": [],
                }
            ]
            for i, (k, xy) in enumerate(data.HOLES.items(), 1)
        },
    }
    data.check_source(geo, step, mesh)
    return geo, step, mesh


@pytest.mark.parametrize(
    "field",
    [
        "case",
        "status",
        "units",
        "volume_tag",
        "fixed_dofs",
        "quality",
        "coverage",
        "faces",
        "element_type",
    ],
)
def test_incomplete_mesh_metadata_is_blocked(
    source: tuple[dict[str, Any], bytes, dict[str, Any]], field: str
) -> None:
    geo, step, mesh = source
    del mesh[field]
    with pytest.raises(ValueError, match=field):
        import_module("m0_modal_input").check_source(geo, step, mesh)


def test_wrong_revision_mass_and_material_are_blocked(
    source: tuple[dict[str, Any], bytes, dict[str, Any]],
) -> None:
    geo, step, mesh = source
    data = import_module("m0_modal_input")
    with pytest.raises(ValueError, match="摘要"):
        data.check_source(geo, step + b"R05", mesh)
    rev = geo["revisions"]["R04"]
    for key, value in (("solids", 2), ("mass_kg", 1), ("rib_mm", 5), ("unit", "m")):
        with pytest.raises(ValueError):
            data.check_source(
                geo | {"revisions": {"R04": rev | {key: value}}}, step, mesh
            )
    del geo["material"]["rho_t_mm3"]
    with pytest.raises(ValueError, match="rho_t_mm3"):
        data.check_source(geo, step, mesh)


def test_r05_requires_matching_geometry_step_and_mesh(
    source: tuple[dict[str, Any], bytes, dict[str, Any]],
) -> None:
    data = import_module("m0_modal_input")
    geo, old_step, old_mesh = source
    step = old_step + b" R05"
    volume = math.pi * 19968 + 1056 * 5
    digest = sha256(step).hexdigest()
    rev = geo["revisions"]["R04"] | {
        "step": "R05.step",
        "step_sha256": digest,
        "rib_mm": 5,
        "nominal_rib_mm": 5,
        "measured_rib_widths_mm": [5] * 8,
        "volume_mm3": volume,
        "mass_kg": volume * 2.7e-6,
    }
    geo["revisions"]["R05"] = rev
    mesh = old_mesh | {"step_sha256": digest, "cad_volume_mm3": volume}
    data.check_source(geo, step, mesh, "R05")
    with pytest.raises(ValueError, match="R04.*摘要"):
        data.check_source(geo, step, mesh)
    with pytest.raises(ValueError, match="R05.*摘要"):
        data.check_source(geo, old_step, mesh, "R05")
    with pytest.raises(ValueError, match="R05.*摘要"):
        data.check_source(geo, step, old_mesh, "R05")
    rev.update(native="R05.native.json", native_sha256="1" * 64)
    native = {
        "step_sha256": digest,
        "native_sha256": rev["native_sha256"],
        "reopened": {"parameter": {"value": 5}},
    }
    verified = geo | {
        "solidcraft_verified": True,
        "native_design": {"revisions": {"R05": native}},
    }
    data.check_source(verified, step, mesh, "R05")
    native["step_sha256"] = old_mesh["step_sha256"]
    with pytest.raises(ValueError, match="原生件"):
        data.check_source(verified, step, mesh, "R05")
    for key, wrong in (
        ("step", "R04.step"),
        ("rib_mm", 4),
        ("nominal_rib_mm", 4),
        ("measured_rib_widths_mm", [5] * 7 + [4]),
        ("mass_kg", geo["revisions"]["R04"]["mass_kg"]),
    ):
        with pytest.raises(ValueError):
            data.check_source(
                geo | {"revisions": {"R05": rev | {key: wrong}}}, step, mesh, "R05"
            )
    wrong_volume = geo["revisions"]["R04"]["volume_mm3"]
    rev.update(volume_mm3=wrong_volume, mass_kg=wrong_volume * 2.7e-6)
    with pytest.raises(ValueError, match="体积.*R05"):
        data.check_source(geo, step, mesh | {"cad_volume_mm3": wrong_volume}, "R05")


@pytest.mark.parametrize(
    ("revision", "width", "other"), [("R04", 4, "R05"), ("R05", 5, "R04")]
)
def test_mesh_ribs_detect_relabelled_nodes(
    modal: ModuleType, revision: str, width: int, other: str
) -> None:
    data = import_module("m0_modal_input")
    nodes: dict[int, tuple[float, float, float]] = {}
    for i in range(8):
        angle = math.radians(22.5 + 45 * i)
        dx, dy = math.sin(angle), math.cos(angle)
        for r in (18, 40):
            for t in (-width / 2, width / 2):
                nodes[len(nodes) + 1] = (r * dx + t * dy, r * dy - t * dx, 12)
    data.check_ribs(nodes, revision)
    with pytest.raises(ValueError, match=other):
        data.check_ribs(nodes, other)
    del nodes[32]
    with pytest.raises(ValueError, match="顶角"):
        data.check_ribs(nodes, revision)


@pytest.mark.parametrize("revision", [None, "R06", "../R05", "R04.inp", ["R05"]])
def test_review_revision_is_checked_before_path_lookup(
    modal: ModuleType, tmp_path: Path, revision: object
) -> None:
    path = tmp_path / "review.json"
    modal.save(path, {"revision": revision})
    with pytest.raises(ValueError, match="端盖修订"):
        modal.load_review(tmp_path, modal.digest(path))


def test_r05_cannot_use_r04_manifest_or_job(modal: ModuleType, tmp_path: Path) -> None:
    path = tmp_path / "review.json"
    target = {"version": "work/v001/R04.inp"}
    record = {
        "revision": "R05",
        "target": target,
        "source_sha256": dict.fromkeys(
            ["geometry.json", "R04.step", "mesh.json", "R04.inp"], "0" * 64
        ),
    }
    modal.save(path, record)
    with pytest.raises(ValueError, match="冻结路径"):
        modal.load_review(tmp_path, modal.digest(path))
    with pytest.raises(ValueError, match="冻结输入路径"):
        modal.chain(tmp_path, tmp_path / "jobs", record, "Rfixture")
    with pytest.raises(ValueError, match="R05 源文件"):
        modal.inputs({"geometry.json": b"", "R04.step": b"", "mesh.json": b""}, "R05")


def test_missing_and_ambiguous_holes_precede_mesh_lookup(
    source: tuple[dict[str, Any], bytes, dict[str, Any]],
) -> None:
    geo, step, mesh = source
    data = import_module("m0_modal_input")
    with pytest.raises(ValueError, match="歧义.*H04"):
        data.check_source(geo, step, mesh | {"ambiguous": ["H04"]})
    with pytest.raises(ValueError, match="nominal"):
        data.check_source(geo, step, mesh | {"case": "same-name"})
    mesh["faces"]["H04"] = []
    del mesh["nodes"], mesh["elements"], mesh["supports"]
    with pytest.raises(ValueError, match="7/8.*H04"):
        data.check_source(geo, step, mesh | {"case": "missing-h04", "missing": ["H04"]})


def test_incomplete_checklist_and_wrong_review_digest_never_advance(
    modal: ModuleType, tmp_path: Path
) -> None:
    for who, items in (("", ["units"]), ("test", []), ("test", ["units", "units"])):
        with pytest.raises(ValueError):
            modal.validate_checklist(who, items, ["units"])
    (tmp_path / "review.json").write_bytes(b"{}")
    with pytest.raises(ValueError, match="复核包摘要"):
        modal.load_review(tmp_path, "0" * 64)
    with pytest.raises(FileExistsError):
        modal.new_output(tmp_path)
    assert list(tmp_path.iterdir()) == [tmp_path / "review.json"]


def test_synthetic_dat_preserves_precision_and_requires_all_six_modes(
    modal: ModuleType, tmp_path: Path
) -> None:
    results = import_module("m0_modal_results")
    path = tmp_path / "synthetic.dat"
    header = " E I G E N V A L U E   O U T P U T\n"
    rows = [f" {n} 0 0 {n}.123450D+02 0\n" for n in range(1, 7)]
    path.write_text(header + "".join(rows[:-1]), encoding="ascii")
    with pytest.raises(ValueError, match="实际为 5 阶"):
        results.dat_table(path)
    path.write_text(header + "".join(rows), encoding="ascii")
    table = results.dat_table(path)
    assert table[0] == "1.123450E+02"
    frequencies = [{"value": float(hz), "unit": "Hz"} for hz in table]
    metrics = {
        "mass": {"value": 1, "unit": "t"},
        "frequencies": frequencies,
        "first_frequency": frequencies[0],
    }
    results.check_table(table, metrics)
    frequencies[3]["value"] = 412.35
    with pytest.raises(ValueError, match="第 4 阶"):
        results.check_table(table, metrics)
