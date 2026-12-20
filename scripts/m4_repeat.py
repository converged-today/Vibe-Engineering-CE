"""复核同一公开设计发布件的两次四孔实算。只读，不启动求解。"""

import argparse
import json
import re
import struct
import zlib
from base64 import b64decode
from hashlib import sha256
from pathlib import Path
from typing import Any

from m3_repeat import frd_body
from m4_review_report import _bound_bytes, _check, report

type Record = dict[str, Any]


def vtu_body(data: bytes, run: str) -> str:
    """校验本机 VTK 写出的单块字符串，仅排除界定后的 run_id 值。"""
    parts = list(
        re.finditer(
            rb'<Array type="String" Name="run_id" NumberOfTuples="1" format="binary">\s*'
            rb"([A-Za-z0-9+/=]{25,128})\s*</Array>",
            data,
        )
    )
    _check(
        len(parts) == 1 and data.count(b'Name="run_id"') == 1, "VTU 运行标识缺失或重复"
    )
    token = parts[0][1]
    h = b64decode(token[:24], validate=True)
    body = b64decode(token[24:], validate=True)
    expected = run.encode("ascii") + b"\0"
    _check(
        len(h) == 16
        and struct.unpack("<4I", h) == (1, 32768, len(expected), len(body)),
        "VTU 运行标识块头错误",
    )
    reader = zlib.decompressobj()
    try:
        actual = reader.decompress(body, len(expected) + 1)
    except zlib.error as exc:
        raise ValueError("VTU 运行标识解码失败") from exc
    _check(
        actual == expected and reader.eof and not reader.unused_data, "VTU 运行号不匹配"
    )
    lo, hi = parts[0].span(1)
    return sha256(data[:lo] + data[hi:]).hexdigest()


def inspect(folder: Path, version: int) -> Record:
    root = folder.absolute()
    record = report(root, "P0001", version)
    case = record["conditions"]["four"]
    _check(case["simulated"] is True, "仅接受公开模拟复核样件")
    job = root / "validation/P0001" / case["attempt"] / "review/jobs" / case["job_id"]
    run = case["run_id"]
    frd = _bound_bytes(job / "run" / run / "ccx/model.frd", case["frd_sha256"])
    vtu = _bound_bytes(
        job / "results" / (case["vtu_sha256"][:24] + ".vtu"), case["vtu_sha256"]
    )
    digest, clock = frd_body(frd)
    return {
        "run_id": run,
        "attempt": case["attempt"],
        "frd_clock": clock,
        "frd_sha256": case["frd_sha256"],
        "vtu_sha256": case["vtu_sha256"],
        "validation_sha256": record["validation_sha256"],
        "shared": {
            "release_id": record["release"]["id"],
            "eight": record["sources"]["eight"],
            "review_sha256": case["review_sha256"],
            "inp_sha256": case["hashes"]["model.inp"],
            "mesh_sha256": case["input"]["mesh_sha256"],
            "solver_sha256": case["input"]["executable_sha256"],
            "dat_sha256": case["dat_sha256"],
            "frequencies_hz": case["frequencies_hz"],
            "frd_body_sha256": digest,
            "vtu_body_sha256": vtu_body(vtu, run),
        },
    }


def compare(a: Record, b: Record) -> Record:
    _check(
        a["run_id"] != b["run_id"] and a["attempt"] != b["attempt"],
        "需两个不同尝试和运行",
    )
    for field, value in a["shared"].items():
        _check(value == b["shared"][field], f"两次四孔实算不一致，{field}")
    return {
        "scope": "同一公开 R05 四孔复跑，排除 FRD 头部日期与时间、VTU 已逐一核对的运行号。仅验证重复性，独立工程验收待完成。",
        "runs": [{k: v for k, v in r.items() if k != "shared"} for r in (a, b)],
        "same": a["shared"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--first", type=Path, required=True)
    parser.add_argument("--second", type=Path, required=True)
    parser.add_argument("--versions", type=int, nargs=2, required=True)
    args = parser.parse_args()
    try:
        first = inspect(args.first, args.versions[0])
        second = inspect(args.second, args.versions[1])
        print(
            json.dumps(
                compare(first, second), ensure_ascii=False, allow_nan=False, indent=2
            )
        )
    except (ValueError, OSError, KeyError, RuntimeError, TypeError, IndexError) as exc:
        parser.exit(1, f"未能确认两次四孔实算一致，{exc}\n")


if __name__ == "__main__":
    main()
