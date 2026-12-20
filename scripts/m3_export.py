"""为已完成的公开回归提案导出单文件查阅页。引用显式提案和运行，不调用求解。"""

import argparse
import json
from hashlib import sha256
from os.path import abspath, lexists
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from export_workbench import export_workbench
from m3_accept import accept, load, raw, state_for
from vibe_engineering.cad.matching import compare
from vibe_engineering.cad.solver import Solver
from vibe_engineering.cad.trace import verify

type Record = dict[str, Any]
BASE = Path(__file__).resolve().parents[2]
OUTPUTS = BASE / "outputs/Vibe-Engineering-CE"


def _store(folder: Path, name: str, data: Record) -> str:
    payload = json.dumps(
        data, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode()
    with (folder / name).open("xb") as stream:
        stream.write(payload)
    return sha256(payload).hexdigest()


def _check_pair(report: Record, proof: Record) -> None:
    for revision in ("r04", "r05"):
        a = report[revision]
        b = proof[revision]
        if not b["simulated"] or not all(
            a[k] == b[k]
            for k in (
                "revision",
                "run_id",
                "job_id",
                "ticket_id",
                "review_sha256",
                "frequencies_hz",
                "design_mass_kg",
                "mesh_mass_kg",
                "nodes",
                "elements",
            )
        ):
            raise ValueError("仅允许导出已核对的两次公开回归数据")
        name = a["revision"]
        if (
            a["source_sha256"][name + ".step"] != b["step_sha256"]
            or a["source_sha256"][name + ".inp"] != b["inp_sha256"]
            or a["design"]["native_sha256"] != b["native_sha256"]
            or [v for k, v in a["result_sha256"].items() if k.endswith(".vtu")]
            != [b["vtu_sha256"]]
        ):
            raise ValueError("设计、复核输入或位移场摘要不符")


def export(proposal: Path, run_id: str, dist: Path, out: Path) -> Record:
    folder = Path(abspath(proposal))
    out = Path(abspath(out))
    if (
        lexists(out)
        or out.parent.resolve(strict=True) != out.parent
        or out.is_relative_to(folder)
        or any(
            out.is_relative_to(BASE / name)
            for name in (
                "Vibe-Engineering-CE/workspace",
                "Vibe-CAE/workspace",
                "Vibe-Engineering-CE/frontend/dist",
            )
        )
    ):
        raise ValueError("请指定提案和默认工程之外的新目录")
    state_file = folder / "state.json"
    state = state_for(folder, raw(state_file))
    if state["result"]["run_id"] != run_id:
        raise ValueError("指定运行与当前提案不符")
    proof = accept(BASE, folder)
    job = folder / "jobs" / state["attempt"]
    review = job / "review"
    trace = verify(review, state)
    if (job / "provenance.json").exists():
        source = load(raw(job / "provenance.json"))
        if (
            any(source[k] != v for k, v in trace.items())
            or source["release_id"] != proof["release_id"]
            or source["proposal_id"] != state["id"]
        ):
            raise ValueError("导出来源与本次运行不符")
    report = compare(BASE, review, state["review"]["sha256"], run_id)
    _check_pair(report, proof)
    report.update(
        proposal_id=state["id"],
        version=state["version"],
        release_id=proof["release_id"],
    )
    solver = Solver(BASE)
    runs: Record = {}
    with TemporaryDirectory(dir=out.parent) as tmp:
        target = Path(tmp) / "snapshot"
        archive = target / "archive"
        archive.mkdir(parents=True)
        hashes = {"comparison.json": _store(archive, "comparison.json", report)}
        for key, source_dir in (
            ("r04", OUTPUTS / "M0-20261219-Rztnykz9i/review"),
            ("r05", review),
        ):
            entry = proof[key]
            rev = entry["revision"]
            runs[rev] = {field: entry[field] for field in ("review_sha256", "run_id")}
            model = solver.result(source_dir, entry["review_sha256"], entry["run_id"])
            original = raw(source_dir / "review.json")
            if (
                sha256(original).hexdigest() != entry["review_sha256"]
                or not model["simulated"]
            ):
                raise ValueError("归档期间复核记录变化")
            details = load(original)
            model.update(
                {
                    k: details[k]
                    for k in (
                        "revision",
                        "rib_mm",
                        "material",
                        "units",
                        "loads",
                        "constraints",
                        "volume_mm3",
                    )
                }
            )
            hashes[rev + ".json"] = _store(archive, rev + ".json", model)
        manifest = _store(archive, "manifest.json", {"runs": runs, "sha256": hashes})
        html = export_workbench(dist, archive, manifest, target / "Workbench.html")
        if (
            sha256(raw(state_file)).hexdigest() != proof["state_sha256"]
            or verify(review, state) != trace
        ):
            raise ValueError("导出期间提案发生变化")
        summary = {
            "proposal_id": state["id"],
            "release_id": proof["release_id"],
            "runs": runs,
            "manifest_sha256": manifest,
            "html_sha256": html,
        }
        _store(target, "snapshot.json", summary)
        _store(target, "acceptance.json", proof)
        if lexists(out):
            raise ValueError("输出目录已被占用")
        target.rename(out)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--proposal", type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument(
        "--dist", type=Path, default=OUTPUTS / "Design-Iteration/frontend/dist"
    )
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        print(
            json.dumps(
                export(args.proposal, args.run_id, args.dist, args.out),
                ensure_ascii=False,
            )
        )
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        parser.exit(1, f"导出失败，{exc}\n")


if __name__ == "__main__":
    main()
