"""只读复验公开端盖提案和指定 R04 基线。仅按各自模态阶序计算差值。"""

import argparse
import json
import math
import re
from decimal import Decimal
from hashlib import sha256
from os.path import abspath
from pathlib import Path
from typing import Any

from m0_audit import fixture_for, physical_digest
from m0_modal_input import check
from m3_native_check import NATIVE
from vibe_engineering.cad.release import read_release
from vibe_engineering.cad.solver import Solver

type Record = dict[str, Any]
R04_RUN = "Rztnykz9i"
R04_SHA = "b62c51b08ceca5a8a807c636885c21bbf4ea96c78ee2635d51d0fb8a563fd05e"


def raw(path: Path) -> bytes:
    check(
        path.resolve(strict=True) == path
        and path.is_file()
        and path.stat().st_nlink == 1,
        f"只接受原位置的普通文件 {path.name}",
    )
    return path.read_bytes()


def load(payload: bytes) -> Record:
    def unique(items: list[tuple[str, Any]]) -> Record:
        obj = dict(items)
        check(len(obj) == len(items), "记录中存在重复字段")
        return obj

    doc = json.loads(payload, object_pairs_hook=unique)
    if not isinstance(doc, dict):
        raise TypeError("记录格式无效")
    return doc


def state_for(folder: Path, payload: bytes) -> Record:
    state = load(payload)
    check(
        state["id"] == folder.name
        and re.fullmatch(r"P[0-9]{4,8}", folder.name)
        and state["phase"] == "completed"
        and state["draft"] is None
        and state["adopted"] is True
        and state["error"] is None
        and re.fullmatch("[0-9a-f]{16}", state["attempt"]),
        "提案编号、完成状态或本次作业标识无效",
    )
    actions = [event["action"] for event in state["events"]]
    check(
        type(state["version"]) is int
        and state["version"] == len(actions)
        and actions[:2] == ["base", "editing"]
        and actions[-6:]
        == ["adopted", "preparing", "prepared", "confirmed", "running", "completed"]
        and "published" in actions[:-6]
        and actions[actions.index("published") - 1] == "draft",
        "状态版本或发布、复核、提交记录不完整",
    )
    check(
        isinstance(state["reviewer"], str)
        and state["reviewer"].strip()
        and state["result"]["run_id"] != R04_RUN,
        "复核人缺失或混用了 R04 运行",
    )
    return state


def check_review(saved: Record, record: Record, audit: Record) -> None:
    hashes, quality = record["source_sha256"], audit["mesh_quality"]
    walls = audit["constraints"]
    holes = record["mesh"]["holes"]
    check(
        walls.keys() == holes.keys()
        and all(
            w["corners"] + w["midpoints"] == holes[name]["node_count"]
            for name, w in walls.items()
        )
        and quality == record["mesh"]["quality"],
        "技术核验与冻结网格的孔壁覆盖或质量不符",
    )
    expected = {
        "sha256": audit["review_sha256"],
        "nodes": record["mesh"]["nodes"],
        "elements": record["mesh"]["elements"],
        "fixed_nodes": sum(w["corners"] + w["midpoints"] for w in walls.values()),
        "midpoints": sum(w["midpoints"] for w in walls.values()),
        "min_sicn": quality["minSICN"],
        "min_det_jac": quality["minDetJac"],
        "mesh_volume_delta_percent": audit["mesh_volume_delta_percent"],
        "inp_sha256": hashes["R05.inp"],
        "step_sha256": hashes["R05.step"],
        "geometry_sha256": hashes["geometry.json"],
        "mesh_sha256": hashes["mesh.json"],
        "checklist": record["required_checklist"],
    }
    for key in (
        "revision",
        "design_mass_kg",
        "material",
        "units",
        "loads",
        "constraints",
        "request",
    ):
        expected[key] = record[key]
    check(saved == expected, "提案预检记录与冻结输入不一致")


def read_run(
    solver: Solver,
    root: Path,
    revision: str,
    expected: str,
    run_id: str,
    state: Record | None = None,
) -> Record:
    review = root / "review"
    frozen = raw(review / "review.json")
    check(sha256(frozen).hexdigest() == expected, f"{revision} 复核摘要不符")
    record = load(frozen)
    fixture = fixture_for(record, revision)
    hashes = record["source_sha256"]
    shape = load(raw(review / "source/geometry.json"))["revisions"][revision]
    check(
        shape["native_sha256"] == NATIVE[revision]
        and shape["step_sha256"] == hashes[f"{revision}.step"]
        and shape["mass_kg"] == record["design_mass_kg"],
        f"{revision} 原生件、STEP 或设计质量不符",
    )
    audit = load(raw(root / "audit.json"))
    check(
        audit["review_sha256"] == expected
        and audit["source_sha256"] == hashes
        and audit["physical_digest"]
        == fixture.physical
        == physical_digest(
            raw(review / "source" / f"{revision}.inp"), hashes["geometry.json"]
        ),
        f"{revision} 技术核验记录或求解输入不符",
    )
    if state is not None:
        check_review(state["review"], record, audit)
    result_raw = raw(review / "result.json")
    result = load(result_raw)
    # result 入口按运行复验原始 DAT、FRD、VTU、提交票据和全节点场覆盖。
    model = solver.result(review, expected, run_id)
    check(
        result_raw == raw(review / "result.json")
        and frozen == raw(review / "review.json")
        and result["input"] == record
        and result["review_sha256"] == expected
        and model["revision"] == revision
        and model["run"] == result["run_id"] == run_id
        and model["job"] == result["job_id"]
        and model["ticket"] == result["ticket_id"]
        and model["hashes"] == hashes | {"review.json": expected}
        and model["mass"] == record["design_mass_kg"]
        and model["mesh"] == record["mesh"],
        f"{revision} 运行、输入或回读不一致",
    )
    fields = model["fields"]
    hz = [item["value"] for item in result["metrics"]["frequencies"]]
    check(
        len(fields) == len(hz) == 6
        and all(
            field["mode"] == i
            and type(value) in (int, float)
            and math.isfinite(value)
            and value > 0
            and Decimal(field["dat_hz"]) == Decimal(str(value))
            for i, (field, value) in enumerate(zip(fields, hz, strict=True), 1)
        ),
        f"{revision} 六阶 DAT 或频率值不符",
    )
    if state is not None:
        check(
            state["reviewer"] == result["signoff"]["confirmation"]["reviewer"]
            and state["result"]
            == {
                "revision": revision,
                "run_id": run_id,
                "frequencies_hz": hz,
                "nodes": record["mesh"]["nodes"],
                "elements": record["mesh"]["elements"],
            },
            "提案复核人或运行摘要与实际回读不符",
        )
    prefix = f"run/{run_id}/ccx/"
    return {
        "revision": revision,
        "run_id": run_id,
        "job_id": model["job"],
        "ticket_id": model["ticket"],
        "simulated": model["simulated"],
        "nodes": record["mesh"]["nodes"],
        "elements": record["mesh"]["elements"],
        "design_mass_kg": model["mass"],
        "mesh_mass_kg": model["mesh_mass_g"] / 1000,
        "volume_mm3": record["volume_mm3"],
        "frequencies_hz": hz,
        "native_sha256": shape["native_sha256"],
        "step_sha256": hashes[f"{revision}.step"],
        "geometry_sha256": hashes["geometry.json"],
        "mesh_sha256": hashes["mesh.json"],
        "inp_sha256": hashes[f"{revision}.inp"],
        "review_sha256": expected,
        "result_sha256": sha256(result_raw).hexdigest(),
        "dat_sha256": result["sha256"][prefix + "model.dat"],
        "frd_sha256": result["sha256"][prefix + "model.frd"],
        "vtu_sha256": model["vtu_sha256"],
    }


def accept(base: Path, proposal: Path) -> Record:
    base = base.resolve(strict=True)
    folder = Path(abspath(proposal))
    check(
        folder.resolve(strict=True) == folder and folder.is_relative_to(base),
        "请指定本机提案目录",
    )
    payload = raw(folder / "state.json")
    state = state_for(folder, payload)
    release = read_release(folder, state["release"]["id"])
    check(
        release == state["release"] and release["base_sha256"] == NATIVE["R04"],
        "发布件与提案不符",
    )
    native = folder / "cad/R05/native"
    meta = load(raw(native / "native.json"))
    check(meta["edit"]["source_native_sha256"] == NATIVE["R04"], "缺少本次改参记录")
    baseline = base / "outputs/Vibe-Engineering-CE/M0-20261219-Rztnykz9i"
    solver = Solver(base)
    a = read_run(solver, baseline, "R04", R04_SHA, R04_RUN)
    for name, key in (
        ("R04.native.json", "native_sha256"),
        ("R04.step", "step_sha256"),
        ("geometry.json", "geometry_sha256"),
    ):
        check(
            sha256(raw(baseline / "native" / name)).hexdigest() == a[key],
            f"基线 {name} 已变化",
        )
    check(
        state["base"]
        == {
            k: a[k]
            for k in (
                "revision",
                "run_id",
                "design_mass_kg",
                "volume_mm3",
                "frequencies_hz",
                "review_sha256",
                "native_sha256",
                "step_sha256",
            )
        },
        "提案 R04 基线与实机包不一致",
    )
    b = read_run(
        solver,
        folder / "jobs" / state["attempt"],
        "R05",
        state["review"]["sha256"],
        state["result"]["run_id"],
        state,
    )
    check(
        all(
            b[k] == release[k]
            for k in (
                "revision",
                "design_mass_kg",
                "volume_mm3",
                "native_sha256",
                "step_sha256",
                "geometry_sha256",
            )
        ),
        "本次求解未使用提案发布件",
    )
    check(
        payload == raw(folder / "state.json")
        and release == read_release(folder, release["id"]),
        "核对期间提案有变化",
    )
    pairs = zip(a["frequencies_hz"], b["frequencies_hz"], strict=True)
    delta = [Decimal(str(y)) - Decimal(str(x)) for x, y in pairs]
    return {
        "scope": "公开联调件，只读核对。按各自原阶序计算 R05 减 R04，未作振型配对、独立工程验收或采信。",
        "id": state["id"],
        "version": state["version"],
        "phase": state["phase"],
        "attempt": state["attempt"],
        "state_sha256": sha256(payload).hexdigest(),
        "release_id": release["id"],
        "r04": a,
        "r05": b,
        "delta_design_mass_kg": b["design_mass_kg"] - a["design_mass_kg"],
        "delta_mesh_mass_kg": b["mesh_mass_kg"] - a["mesh_mass_kg"],
        "delta_hz": [float(value) for value in delta],
        "first_delta_percent": float(
            100 * delta[0] / Decimal(str(a["frequencies_hz"][0]))
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--base", type=Path, default=Path(__file__).resolve().parents[2]
    )
    parser.add_argument("--proposal", type=Path, required=True)
    args = parser.parse_args()
    try:
        report = accept(args.base, args.proposal)
        print(json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2))
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        ArithmeticError,
        RuntimeError,
    ) as exc:
        parser.exit(1, f"未能核实本次提案，{exc}\n")


if __name__ == "__main__":
    main()
