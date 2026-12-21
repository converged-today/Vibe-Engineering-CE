"""独立回读浏览器下载的端盖、长方体各两版原生文档与 STEP，并试划四面体。"""

import argparse
import json
import math
import platform
import sys
from contextlib import chdir
from datetime import UTC, datetime
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any

SCRIPT = Path(__file__).resolve()
CASES = {
    "A-R01": {"ribThickness": 4.0},
    "A-R02": {"ribThickness": 6.25},
    "B-R01": {"span": 40.0, "depth": 30.0},
    "B-R02": {"span": 42.5, "depth": 27.0},
}


def box(
    gmsh: ModuleType, geometry: ModuleType, path: Path, params: dict[str, float]
) -> dict[str, Any]:
    payload = path.read_bytes()
    unit = geometry.check_step_unit(payload)
    gmsh.clear()
    model = gmsh.model
    model.add(path.stem)
    model.occ.importShapes(str(path))
    model.occ.synchronize()
    solids = model.getEntities(3)
    faces = model.getEntities(2)
    assert len(solids) == 1 and len(faces) == 6
    assert all(model.getType(*f) == "Plane" for f in faces)
    bbox = list(model.occ.getBoundingBox(*solids[0]))
    dims = (params["span"], params["depth"], params["thickness"])
    for i, value in enumerate(dims):
        geometry.check(bbox[i + 3] - bbox[i], value, "包围盒尺寸")
    volume = float(model.occ.getMass(*solids[0]))
    expected = math.prod(dims)
    geometry.check(volume, expected, "体积 mm³", geometry.TOL_MM3)
    assert path.read_bytes() == payload
    return {
        "step": path.name,
        "step_sha256": sha256(payload).hexdigest(),
        "unit": unit,
        "solids": len(solids),
        "faces": len(faces),
        "bbox_mm": bbox,
        "volume_mm3": volume,
        "theoretical_volume_mm3": expected,
        "volume_error_mm3": volume - expected,
    }


def tetrahedra(gmsh: ModuleType, name: str) -> dict[str, Any]:
    # 仅验证可网格化。独立划分不向工作台登记网格或分析条件。
    mesh = gmsh.model.mesh
    mesh.generate(3)
    kinds, elements, connectivity = mesh.getElements(3)
    assert list(kinds) == [4] and len(elements[0]) > 0
    assert len(connectivity[0]) == 4 * len(elements[0])
    qualities = mesh.getElementQualities(elements[0], "minSICN")
    assert len(qualities) == len(elements[0])
    assert all(math.isfinite(q) and q > 0 for q in qualities)
    path = Path(name + ".msh")
    gmsh.write(str(path))
    return {
        "file": path.name,
        "sha256": sha256(path.read_bytes()).hexdigest(),
        "nodes": len(set(connectivity[0])),
        "tet4": len(elements[0]),
        "minSICN": min(qualities),
    }


def read_pair(
    gmsh: ModuleType, geometry: ModuleType, name: str, expected: dict[str, float]
) -> dict[str, Any]:
    meta = json.loads(Path(name + ".metadata.json").read_bytes())
    native = Path(name + ".native.json").read_bytes()
    doc = json.loads(native)
    assert meta["kind"] == "solidcraft-parametric-v1" and meta["rev"] == name[2:]
    assert meta["native_sha256"] == sha256(native).hexdigest()
    assert doc["units"] == meta["units"] == "mm" and meta["solids"] == 1
    dims = expected.copy()
    for key, value in expected.items():
        (param,) = [p for p in doc["params"] if p["name"] == key]
        (saved,) = [p for p in meta["params"] if p["name"] == key]
        assert param["unit"] == saved["unit"] == "mm"
        assert param["expr"] == saved["expression"]
        assert float(param["expr"].removesuffix("mm")) == saved["value"] == value
    path = Path(name + ".step")
    if "ribThickness" in expected:
        # 公开 A 件沿用 M0 的八筋顶点投影与孔壁检查，排除示例密度。
        assert doc["features"][1]["width"] == "ribThickness"
        raw = geometry.read_step(gmsh, path, expected["ribThickness"])
        shape = {k: v for k, v in raw.items() if not k.endswith("_kg")}
    else:
        (feature,) = doc["features"]
        assert feature["type"] == "box" and feature["length"] == "span"
        assert feature["width"] == "depth" and feature["height"] == "thickness"
        (native_height,) = [p for p in doc["params"] if p["name"] == "thickness"]
        (height,) = [p for p in meta["params"] if p["name"] == "thickness"]
        assert native_height["unit"] == height["unit"] == "mm"
        assert native_height["expr"] == height["expression"] == "span / 2"
        dims["thickness"] = expected["span"] / 2
        assert height["value"] == dims["thickness"]
        shape = box(gmsh, geometry, path, dims)
    assert shape["step_sha256"] == meta["step_sha256"]
    bbox = shape["bbox_mm"]
    assert len(meta["size_mm"]) == 3
    for i, dim in enumerate(meta["size_mm"]):
        geometry.check(bbox[i + 3] - bbox[i], dim, "原生与 STEP 尺寸")
    volume = shape["volume_mm3"]
    geometry.check(volume, meta["volume_mm3"], "原生与 STEP 体积", geometry.TOL_MM3)
    return {
        **shape,
        "source_sha256": meta["source_sha256"],
        "native_sha256": meta["native_sha256"],
        "native_volume_mm3": meta["volume_mm3"],
        "difference_mm3": volume - meta["volume_mm3"],
        "params_mm": dims,
        "mesh": tetrahedra(gmsh, name),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError("实测需启用断言。")
    sys.path.insert(0, str(SCRIPT.parents[2] / "scripts"))
    geometry = import_module("m0_geometry")
    gmsh = import_module("gmsh")
    with chdir(args.evidence.resolve(strict=True)):
        report = Path("geometry.json")
        for output in (report, *(Path(name + ".msh") for name in CASES)):
            if output.exists() or output.is_symlink():
                raise FileExistsError(f"请保留已有验收结果 {output}")
        gmsh.initialize([], readConfigFiles=False)
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            gmsh.option.setNumber("General.NumThreads", 1)
            gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
            gmsh.option.setNumber("Mesh.MeshSizeMax", 3)
            build = gmsh.option.getString("General.BuildInfo")
            rows = {}
            for name, params in CASES.items():
                rows[name] = read_pair(gmsh, geometry, name, params)
                print(name, rows[name]["volume_mm3"], "mm³", rows[name]["mesh"])
        finally:
            gmsh.finalize()
        for model in ("A", "B"):
            first, last = rows[model + "-R01"], rows[model + "-R02"]
            assert first["source_sha256"] == last["source_sha256"]
            assert first["native_sha256"] != last["native_sha256"]
            assert first["step_sha256"] != last["step_sha256"]
        assert rows["A-R01"]["source_sha256"] != rows["B-R01"]["source_sha256"]
        result = {
            "created_utc": datetime.now(UTC).isoformat(),
            "platform": platform.platform(),
            "python": platform.python_version(),
            "gmsh": gmsh.__version__,
            "build": build,
            "script_sha256": sha256(SCRIPT.read_bytes()).hexdigest(),
            "tolerance_mm": geometry.TOL_MM,
            "tolerance_mm3": geometry.TOL_MM3,
            "max_mesh_size_mm": 3,
            "revisions": rows,
        }
        report.write_text(
            json.dumps(result, indent=2, allow_nan=False), encoding="utf-8"
        )
        print("PASS", report.resolve())


if __name__ == "__main__":
    main()
