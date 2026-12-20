"""只读导出冻结网格或指定运行的六阶振型，标准输出供 ModalViewport 使用。"""

import argparse
import json
import re
from pathlib import Path
from typing import Any

from m0_modal import baseline, load_review
from m0_modal_input import check
from m0_modal_results import digest
from m0_view import model_data


def model_for(review: Path, sha: str, run_id: str | None) -> dict[str, Any]:
    if run_id is not None:
        check(re.fullmatch(r"R[A-Za-z0-9_-]+", run_id), "请指定有效的运行号")
    root = review.resolve(strict=True)
    expected = sha.lower()
    baseline()
    record = load_review(root, expected)
    # 仅传运行号时由 readback 核对同次票据、输入、DAT、FRD、VTU 和六阶节点覆盖。
    model = model_data(root, record, expected, run_id)
    check(
        model["hashes"]["review.json"] == digest(root / "review.json") == expected,
        "查看期间复核包已变化",
    )
    check(
        set(model["supports"]) == set(record["mesh"]["holes"]),
        "视口支承与冻结工况不符",
    )
    if run_id is None:
        model["fields"] = []
    else:
        check(
            model["run"] == run_id
            and [f["mode"] for f in model["fields"]] == [1, 2, 3, 4, 5, 6]
            and all(len(f["vectors"]) == len(model["points"]) for f in model["fields"]),
            "运行或六阶外表面振型不匹配",
        )
    return model | {"revision": record["revision"]}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--review", required=True, type=Path)
    parser.add_argument("--sha256", required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--run-id", help="指定已完成的运行号")
    mode.add_argument("--preview", action="store_true", help="仅查看冻结网格和支承")
    args = parser.parse_args()
    try:
        data = model_for(
            args.review, args.sha256, None if args.preview else args.run_id
        )
        print(
            json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        )
    except OSError as exc:
        name = Path(exc.filename).name if exc.filename else "复核资料"
        parser.exit(1, f"无法读取 {name}，请核对原始文件和权限\n")
    except (ValueError, TypeError, KeyError, ImportError, RuntimeError) as exc:
        parser.exit(1, f"无法查阅网格或振型，{exc}\n")


if __name__ == "__main__":
    main()
