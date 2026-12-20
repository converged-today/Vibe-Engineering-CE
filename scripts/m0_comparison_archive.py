"""从两份指定运行的复核包生成只读对比目录。只回读已有结果。"""

import argparse
import json
from decimal import Decimal
from math import isclose
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from m0_compare import compare
from m0_modal import baseline, load_review, save
from m0_modal_input import check
from m0_modal_results import digest
from m0_view import model_data

type Record = dict[str, Any]
DEFAULT = Path(__file__).resolve().parents[1] / "workspace"
DETAILS = (
    "revision",
    "rib_mm",
    "material",
    "units",
    "loads",
    "constraints",
    "volume_mm3",
)


def checked_view(
    root: Path, revision: str, expected: str, run_id: str, summary: Record
) -> Record:
    record = load_review(root, expected)
    check(
        record["revision"] == summary["revision"] == revision
        and summary["run_id"] == run_id
        and summary["review_sha256"] == expected
        and summary["source_sha256"] == record["source_sha256"],
        f"{revision} 对比记录与指定运行或输入不符",
    )
    model = model_data(root, record, expected, run_id)
    fields = model["fields"]
    frequencies = summary["frequencies_hz"]
    # 两次读取之间，不能换用同名任务或频率相同的另一份振型。
    vtu = [v for k, v in summary["result_sha256"].items() if k.endswith(".vtu")]
    check(
        model["run"] == run_id
        and model["job"] == summary["job_id"]
        and model["ticket"] == summary["ticket_id"]
        and model["hashes"] == record["source_sha256"] | {"review.json": expected}
        and vtu == [model["vtu_sha256"]],
        f"{revision} 运行、任务、输入或场文件不符",
    )
    check(
        model["mass"] == summary["design_mass_kg"]
        and isclose(
            model["mesh_mass_g"], summary["mesh_mass_kg"] * 1000, rel_tol=1e-12
        ),
        f"{revision} 设计或网格质量不符",
    )
    check(
        len(fields) == len(frequencies) == len(summary["dat_hz"]) == 6,
        f"{revision} 六阶结果不完整",
    )
    for i, (field, hz) in enumerate(zip(fields, frequencies, strict=True), 1):
        check(
            type(field["mode"]) is int
            and field["mode"] == i
            and field["field"] == f"MODE_{i}"
            and len(field["vectors"]) == len(model["points"]) > 0
            and type(hz) in (int, float)
            and hz >= 0
            and isinstance(field["dat_hz"], str)
            and field["dat_hz"] == summary["dat_hz"][i - 1]
            and Decimal(field["dat_hz"]) == Decimal(str(hz)),
            f"{revision} 第 {i} 阶振型或频率不符",
        )
    return model | {key: record[key] for key in DETAILS}


def archive(
    r04: Path,
    sha04: str,
    run04: str,
    r05: Path,
    sha05: str,
    run05: str,
    out: Path,
) -> Record:
    r04, r05 = r04.resolve(strict=True), r05.resolve(strict=True)
    sha04, sha05 = sha04.lower(), sha05.lower()
    check(
        not out.is_symlink() and not out.is_junction() and not out.exists(),
        "仅允许新建归档目录",
    )
    out = out.resolve()
    check(
        not any(out.is_relative_to(root) for root in (DEFAULT.resolve(), r04, r05)),
        "禁止在默认工程或复核包内写入",
    )
    baseline()
    report = compare(r04, sha04, run04, r05, sha05, run05)
    check(isinstance(report.get("pairs"), list), "缺少振型配对结果")
    runs = {}
    # 归档完全生成后一次发布。任一版本核对失败时不留下可供工作台打开的目录。
    with TemporaryDirectory(dir=out.parent, prefix=".m0-") as tmp:
        stage = Path(tmp) / "archive"
        stage.mkdir()
        save(stage / "comparison.json", report)
        hashes = {"comparison.json": digest(stage / "comparison.json")}
        for revision, root, expected, run in (
            ("R04", r04, sha04, run04),
            ("R05", r05, sha05, run05),
        ):
            view = checked_view(root, revision, expected, run, report[revision.lower()])
            path = stage / f"{revision}.json"
            with path.open("x", encoding="utf-8", newline="\n") as stream:
                json.dump(
                    view,
                    stream,
                    ensure_ascii=False,
                    allow_nan=False,
                    separators=(",", ":"),
                )
            hashes[path.name] = digest(path)
            runs[revision] = {"run_id": run, "review_sha256": expected}
        manifest = {"sha256": hashes, "runs": runs}
        save(stage / "manifest.json", manifest)
        check(not out.exists(), "归档目录已存在")
        stage.rename(out)
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("04", "05"):
        parser.add_argument("--r" + key, required=True, type=Path)
        parser.add_argument("--sha" + key, required=True)
        parser.add_argument("--run" + key, required=True)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    try:
        manifest = archive(
            args.r04, args.sha04, args.run04, args.r05, args.sha05, args.run05, args.out
        )
        print(json.dumps(manifest, ensure_ascii=False))
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        ArithmeticError,
        RuntimeError,
        ImportError,
    ) as exc:
        parser.exit(1, f"归档未完成，{type(exc).__name__} {exc}\n")


if __name__ == "__main__":
    main()
