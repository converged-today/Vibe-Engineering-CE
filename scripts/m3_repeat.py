"""只读复核同一公开 R05 端盖在两次独立提案中的实机重复性。"""

import argparse
import json
import re
from hashlib import sha256
from pathlib import Path
from typing import Any

from m0_audit import physical_digest
from m0_modal_input import check
from m3_accept import accept, load, raw, state_for
from vibe_engineering.cad.iteration import _evidence

type Record = dict[str, Any]
BASE = Path(__file__).resolve().parents[2]
_SAME = (
    "native_sha256",
    "step_sha256",
    "mesh_sha256",
    "design_mass_kg",
    "mesh_mass_kg",
    "volume_mm3",
    "nodes",
    "elements",
    "frequencies_hz",
    "dat_sha256",
)


def frd_body(data: bytes) -> tuple[str, list[str]]:
    """仅剔除已知 CalculiX 2.24 文件头两个日历字段。保留其余字节。"""
    lines = data.split(b"\n", 5)
    check(len(lines) == 6, "FRD 缺少文件头")
    date, time = (line.rstrip(b"\r") for line in lines[3:5])
    check(
        re.fullmatch(rb"    1UDATE +\d{1,2}\.[a-z]+\.\d{4} *", date)
        and re.fullmatch(rb"    1UTIME +\d\d:\d\d:\d\d *", time),
        "FRD 日期或时间字段格式异常",
    )
    body = b"\n".join([*lines[:3], lines[-1]])
    check(body.count(b"\n -4  DISP ") == 6, "FRD 缺少六阶位移")
    return sha256(body).hexdigest(), [
        date.split()[-1].decode(),
        time.split()[-1].decode(),
    ]


def inspect(folder: Path, run_id: str) -> Record:
    folder = folder.absolute()
    state_bytes = raw(folder / "state.json")
    state = state_for(folder, state_bytes)
    check(state["result"]["run_id"] == run_id, "运行号与指定提案不符")
    report = accept(BASE, folder)
    review = folder / "jobs" / report["attempt"] / "review"
    trace = _evidence(folder, state)["trace"]
    item = report["r05"]
    check(
        item["simulated"] is True
        and trace["simulated"] is True
        and item["run_id"] == run_id == trace["run_id"]
        and report["state_sha256"] == sha256(state_bytes).hexdigest(),
        "仅接受指定运行的模拟复核样件",
    )
    deck = raw(review / "source/R05.inp")
    run = review / "jobs" / item["job_id"] / "run" / run_id / "ccx"
    frd = raw(run / "model.frd")
    check(
        sha256(frd).hexdigest() == item["frd_sha256"]
        and sha256(deck).hexdigest() == item["inp_sha256"],
        "比对时原始输入或结果已变化",
    )
    digest, clock = frd_body(frd)
    report["physical_sha256"] = physical_digest(deck, item["geometry_sha256"])
    report["frd_body_sha256"] = digest
    report["frd_clock"] = clock
    check(
        raw(folder / "state.json") == state_bytes
        and trace == _evidence(folder, state)["trace"]
        and trace == load(raw(review.parent / "provenance.json")),
        "提案或运行来源已变化",
    )
    return report


def compare(a: Record, b: Record) -> Record:
    check(a["r04"] == b["r04"], "两次改型的 R04 基线不一致")
    first, second = a["r05"], b["r05"]
    check(
        first["run_id"] != second["run_id"]
        and a["attempt"] != b["attempt"]
        and a["release_id"] != b["release_id"],
        "必须使用独立发布和独立运行",
    )
    for key in _SAME:
        check(first[key] == second[key], f"R05 两次回读不一致，字段 {key}")
    check(a["physical_sha256"] == b["physical_sha256"], "有效求解输入不同")
    check(a["frd_body_sha256"] == b["frd_body_sha256"], "FRD 头信息或全场数据不同")
    return {
        "scope": "固定公开 R05 重复性，FRD 仅排除头部日期、时间。模拟复核，未工程采信。",
        "baseline": a["r04"]["run_id"],
        "runs": [
            {
                "run_id": entry["r05"]["run_id"],
                "release_id": entry["release_id"],
                "review_sha256": entry["r05"]["review_sha256"],
                "frd_sha256": entry["r05"]["frd_sha256"],
                "frd_clock": entry["frd_clock"],
                "state_sha256": entry["state_sha256"],
            }
            for entry in (a, b)
        ],
        "physical_sha256": a["physical_sha256"],
        "frd_body_sha256": a["frd_body_sha256"],
        "same": {key: first[key] for key in _SAME},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--first", type=Path, required=True)
    parser.add_argument("--second", type=Path, required=True)
    parser.add_argument("--runs", nargs=2, required=True, metavar=("FIRST", "SECOND"))
    args = parser.parse_args()
    try:
        check(
            args.runs[0] != args.runs[1] and not args.first.samefile(args.second),
            "请指定两个不同的提案目录和运行号",
        )
        a = inspect(args.first, args.runs[0])
        b = inspect(args.second, args.runs[1])
        print(json.dumps(compare(a, b), ensure_ascii=False, allow_nan=False, indent=2))
    except (OSError, ValueError, KeyError, RuntimeError, TypeError, IndexError) as exc:
        parser.exit(1, f"未能确认两次运行一致，{exc}\n")


if __name__ == "__main__":
    main()
