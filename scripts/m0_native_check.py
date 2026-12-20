"""用独立 Gmsh Python 核实两次 SolidCraft 重开记录与实际 STEP，生成复核用清单。"""

import argparse
import importlib
import json
from contextlib import chdir
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Literal

from m0_geometry import DENSITY, REVISIONS, TOL_MM3, check, read_step

type Obj = dict[str, Any]


def require(test: bool, msg: str) -> None:
    if not test:
        raise ValueError(msg)


def verify_files(folder: Path, name: str, width: int, revision: Obj) -> Obj:
    raw = (folder / f"{name}.native.json").read_bytes()
    step = (folder / f"{name}.step").read_bytes()
    require(sha256(raw).hexdigest() == revision["native_sha256"], "原生件摘要不符")
    require(sha256(step).hexdigest() == revision["step_sha256"], "STEP 摘要不符")
    require(len(step) == revision["step_bytes"], "STEP 长度不符")
    doc: Obj = json.loads(raw)
    original = revision["before"]
    require(original == revision["reopened"], "原生件重开后数据变化")
    param = original["parameter"]
    require(
        param["name"] == "ribThickness"
        and param["value"] == width
        and param["unit"] == "mm"
        and param["error"] is None
        and original["closed"] is True
        and doc["units"] == original["units"] == "mm"
        and doc["format"] == "solidcraft/91",
        "原生参数、单位或闭合状态不符",
    )
    require(
        doc["params"]
        == [
            {
                "name": "ribThickness",
                "expr": f"{width} mm",
                "unit": "mm",
                "model": False,
            }
        ],
        "原生件参数不符",
    )
    features = doc["features"]
    require(
        len(features) == original["feature_count"] == 13
        and features[1]["type"] == "box"
        and features[1]["width"] == "ribThickness"
        and all(f["suppressed"] is False for f in features)
        and [f["name"] for f in features[-8:]] == [f"H{i:02}" for i in range(1, 9)],
        "特征历史或参数绑定异常",
    )
    return doc


def verify(
    folder: Path,
    *,
    generator_name: Literal[
        "m0_solidcraft.mjs", "m3_solidcraft.mjs"
    ] = "m0_solidcraft.mjs",
) -> Obj:
    require(
        generator_name in ("m0_solidcraft.mjs", "m3_solidcraft.mjs"),
        "不支持的生成程序",
    )
    raw = (folder / "native.json").read_bytes()
    meta = json.loads(raw)
    generator = Path(__file__).with_name(generator_name)
    # 首批原件保留编辑器自动赋的标题。仅回验其原始脚本摘要，不运行归档代码。
    first = "6ef794c37c95173a2341b2778e816ce4a6a777cbb99cc038b60b9391512579a7"
    if generator_name == "m0_solidcraft.mjs" and meta["generator_sha256"] == first:
        generator = folder / generator.name
    require(
        meta["generator_sha256"] == sha256(generator.read_bytes()).hexdigest(),
        "生成程序已变化，需使用原版复核或重新生成样件",
    )
    require(meta["build"] == "0.64.0-4eaee762965508a4", "非本轮验证版本")
    require(set(meta["revisions"]) == set(REVISIONS), "两版记录不完整")
    docs = [
        verify_files(folder, name, w, meta["revisions"][name])
        for name, w in REVISIONS.items()
    ]
    for name, doc in zip(REVISIONS, docs, strict=True):
        if meta["generator_sha256"] != first:
            require(doc["name"] == name, "原生件标题与修订不符")
        doc.pop("name", None)
        doc.pop("params")
    require(docs[0] == docs[1], "两版存在未约定的特征或几何差异")
    gmsh = importlib.import_module("gmsh")
    revisions = {}
    with TemporaryDirectory() as tmp, chdir(tmp):
        gmsh.initialize([], readConfigFiles=False)
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
            for name, width in REVISIONS.items():
                path = Path(name + ".step")
                path.write_bytes((folder / path).read_bytes())
                revision = meta["revisions"][name]
                measured = read_step(gmsh, path, width)
                require(
                    measured["step_sha256"] == revision["step_sha256"],
                    "STEP 在读取时已变",
                )
                check(
                    float(str(measured["volume_mm3"])),
                    revision["reopened"]["volume_mm3"],
                    name + " 跨内核体积 mm³",
                    TOL_MM3,
                )
                measured.update(
                    native_sha256=revision["native_sha256"],
                    native=name + ".native.json",
                )
                revisions[name] = measured
        finally:
            gmsh.finalize()
    return {
        "source": "SolidCraft Web 0.64.0 公开端盖原生件，经独立 Gmsh 回读",
        "solidcraft_verified": True,
        "native_design": meta,
        "native_report_sha256": sha256(raw).hexdigest(),
        "gmsh": gmsh.__version__,
        "material": {
            "name": "示例铝",
            "E_MPa": 70000,
            "nu": 0.33,
            "rho_kg_m3": DENSITY,
            "rho_t_mm3": DENSITY / 1e12,
        },
        "revisions": revisions,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = verify(args.native.resolve(strict=True))
    with args.out.open("x", encoding="utf-8") as output:
        json.dump(result, output, ensure_ascii=False, allow_nan=False, indent=2)
    for key, item in result["revisions"].items():
        print(
            key, item["rib_mm"], "mm", item["volume_mm3"], "mm³", item["mass_kg"], "kg"
        )
