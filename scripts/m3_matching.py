"""只读比较公开 R04 基准与指定 R05 运行的六阶振型，输出 JSON 到标准输出。

沿用 M0 的 z=0 底面、2 mm 共同采样和 C3D10 二次插值。相邻频差严格小于
低频的 0.5% 时传递成簇。双向最佳分数须 ≥0.90，与次选的差须 ≥0.05。
等维近频簇只比较子空间，未配对和簇内单阶均保留空频差。以上为技术回归
判据，不能替代独立工程参照、产品判定或逐指标采信。
"""

import argparse
import json
import re
from pathlib import Path
from typing import Any

from m0_compare import compare as compare_runs
from m0_modal_input import check
from m0_modal_results import digest

BASE = Path(__file__).resolve().parents[2]
RUN04 = "Rztnykz9i"
SHA04 = "b62c51b08ceca5a8a807c636885c21bbf4ea96c78ee2635d51d0fb8a563fd05e"


def comparison(review: Path, sha: str, run_id: str) -> dict[str, Any]:
    check(
        re.fullmatch(r"R[A-Za-z0-9_-]+", run_id) and run_id != RUN04,
        "需指定 R05 运行号",
    )
    check(re.fullmatch(r"[0-9a-fA-F]{64}", sha), "R05 复核摘要格式错误")
    r04 = BASE / f"outputs/Vibe-Engineering-CE/M0-20261219-{RUN04}/review"
    r05 = review.absolute()
    for folder in (r04, r05):
        check(
            folder.is_relative_to(BASE)
            and folder.resolve(strict=True) == folder
            and not folder.is_relative_to(BASE / "Vibe-CAE/workspace")
            and not folder.is_relative_to(BASE / "Vibe-Engineering-CE/workspace"),
            "请指定独立的本机复核目录",
        )
    # 只调用内存比较入口。load_run 会核验冻结输入、票据、DAT、FRD 和 VTU。
    report = compare_runs(r04, SHA04, RUN04, r05, sha.lower(), run_id)
    for rev, path, expected, run in (
        ("R04", r04, SHA04, RUN04),
        ("R05", r05, sha.lower(), run_id),
    ):
        row = report[rev.lower()]
        check(
            row["revision"] == rev
            and row["run_id"] == run
            and row["review_sha256"] == digest(path / "review.json") == expected,
            f"{rev} 运行或复核输入在对比期间发生变化",
        )
    # R05 可以来自实际提案。不能把 M0 固定样件的模拟签署说明套用于本次运行。
    report["scope"] = (
        "公开端盖八孔固定，R04 为历史技术回归。仅比较指定两次运行的前六阶。"
        "近频簇只比较子空间，未配对不报频差。未作独立工程验收、采信或产品判定。"
    )
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--review", required=True, type=Path)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--run-id", required=True)
    args = parser.parse_args()
    try:
        report = comparison(args.review, args.sha256, args.run_id)
        print(
            json.dumps(
                report, ensure_ascii=False, allow_nan=False, separators=(",", ":")
            )
        )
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
        parser.exit(1, f"指定运行的振型对比未完成，{exc}\n")


if __name__ == "__main__":
    main()
