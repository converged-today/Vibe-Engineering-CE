"""把一个已重验的端盖复核包导出为独立的只读网格或振型查看页。"""

import argparse
import importlib
import json
from pathlib import Path
from typing import Any

from m0_mesh import boundary_sides
from m0_modal import baseline, load_review
from m0_modal_results import digest, mesh_for_condition, read, readback

type Obj = dict[str, Any]


def surface(mesh: Obj) -> Obj:
    """六节点三角形细分，显示二次节点实际值。只取自由外表面。"""
    sides = boundary_sides(mesh["elements"])
    triangles: list[tuple[int, int, int]] = []
    for _, _, (a, b, c, ab, bc, ca) in sides.values():
        triangles.extend(((a, ab, ca), (ab, b, bc), (ca, bc, c), (ab, bc, ca)))
    visible = {n for tri in triangles for n in tri}
    points = [row for row in mesh["nodes"] if row[0] in visible]
    index = {row[0]: i for i, row in enumerate(points)}
    supports = {
        hole: [index[n] for n in nodes] for hole, nodes in mesh["supports"].items()
    }
    return {
        "points": points,
        "triangles": [[index[n] for n in tri] for tri in triangles],
        "supports": supports,
    }


def mode_fields(root: Path, record: Obj, run: str, points: list[list[float]]) -> Obj:
    pv = importlib.import_module("pyvista")

    evidence = readback(root, record, run)
    results = root / "jobs" / evidence["job_id"] / "results"
    vtu_files = [
        key
        for key in evidence["sha256"]
        if key.startswith("results/") and key.endswith(".vtu")
    ]
    if len(vtu_files) != 1:
        raise ValueError("振型文件引用缺失或不唯一")
    vtu = results / Path(vtu_files[0]).name
    expected = evidence["sha256"]["results/" + vtu.name]
    grid = pv.read(vtu)
    if digest(vtu) != expected:
        raise ValueError("查看期间场文件发生变化")
    labels = {
        label: i for i, label in enumerate(grid.point_data["node_label"].tolist())
    }
    order = [labels[row[0]] for row in points]
    fields = [
        {**field, "vectors": grid.point_data[field["field"]][order].round(8).tolist()}
        for field in evidence["fields"]
    ]
    return {
        "run": run,
        "mesh_mass_g": evidence["metrics"]["mass"]["value"] * 1e6,
        "simulated": evidence["signoff"]["confirmation"]["reviewer"].startswith(
            "PYTEST-SIMULATION-ONLY"
        ),
        "ticket": evidence["ticket_id"],
        "vtu_sha256": expected,
        "fields": fields,
        "warnings": evidence["warnings"],
    }


def model_data(root: Path, record: Obj, expected: str, run_id: str | None) -> Obj:
    path = root / "source/mesh.json"
    model = surface(mesh_for_condition(read(path), record))
    if digest(path) != record["source_sha256"]["mesh.json"]:
        raise ValueError("网格摘要变化")
    if run_id:
        model.update(mode_fields(root, record, run_id, model["points"]))
    model.update(
        job=record["target"]["job_id"],
        mesh=record["mesh"],
        source=record["source"],
        mass=record["design_mass_kg"],
        hashes=record["source_sha256"] | {"review.json": expected},
    )
    return model


def export(root: Path, expected: str, run_id: str | None, out: Path) -> None:
    baseline()
    if out.resolve().is_relative_to(root) or out.suffix.lower() != ".html":
        raise ValueError("请指定复核包之外的新 HTML 文件")
    record = load_review(root, expected)
    model = model_data(root, record, expected, run_id)
    template = Path(__file__).with_suffix(".html").read_text(encoding="utf-8")
    if record.get("revision") == "R05":
        template = template.replace("R04", "R05").replace("筋宽 4 mm", "筋宽 5 mm")
    if record.get("condition") == "four":
        template = template.replace("八孔安装模态", "四孔安装模态").replace(
            "安装约束　8 / 8", "安装约束　4 / 4"
        )
    payload = json.dumps(
        model, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    )
    with out.open("x", encoding="utf-8") as stream:
        stream.write(template.replace("/*DATA*/", payload.replace("<", "\\u003c")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--review", required=True, type=Path)
    parser.add_argument("--sha256", required=True)
    parser.add_argument(
        "--run-id", help="不填时仅显示复核输入。填入时严格查验该次六阶记录。"
    )
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    export(args.review.resolve(strict=True), args.sha256.lower(), args.run_id, args.out)
