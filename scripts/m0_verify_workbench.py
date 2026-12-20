"""用外部给定的摘要核对离线工作台、同次在线读数与回归报告。不执行 HTML。"""

import argparse
import json
import re
from base64 import b64decode
from hashlib import sha256
from pathlib import Path
from typing import Any

type Record = dict[str, Any]
REVS = ("R04", "R05")
DISPLAY = ("button", "overlay", "comparison")
NEGATIVE_CASES = {
    "original",
    "wrong-run",
    "missing-index",
    "missing-frd",
    "missing-vtu",
    "missing-field",
    "broken-submission",
    "mixed-dat",
    "mixed-frd",
    "mixed-dat-index",
    "mixed-frd-index",
    "mixed-metrics",
    "mixed-vtu",
}


def require(condition: object, reason: str) -> None:
    if not condition:
        raise ValueError(reason)


def pinned(path: Path, expected: str) -> bytes:
    buf = path.read_bytes()
    require(sha256(buf).hexdigest() == expected.lower(), f"文件摘要不符 {path.name}")
    return buf


def rows(data: Record, rev: str) -> Record:
    [run] = [row for row in data["runs"] if row["revision"] == rev]
    return dict(run)


def check_report(root: Path, html_sha: str, manifest_sha: str) -> Record:
    """只用固定文件名，不跟随报告内的绝对路径。"""
    proof = root / "evidence"

    def read(name: str) -> Record:
        return dict(json.loads((proof / name).read_bytes()))

    manifest = json.loads(pinned(proof / "archive-manifest.json", manifest_sha))
    html = pinned(root / "Workbench.html", html_sha)
    [block] = re.findall(
        rb'<script id="ve-offline" type="application/json">([^<]+)</script>', html
    )
    items = json.loads(block)
    files = manifest["sha256"]
    require(
        set(items) == set(files) == {"comparison.json", "R04.json", "R05.json"},
        "嵌入数据清单不完整",
    )
    for name, entry in items.items():
        digest = sha256(b64decode(entry["base64"], validate=True)).hexdigest()
        require(digest == entry["sha256"] == files[name], f"内嵌文件不符 {name}")
    report = json.loads(pinned(proof / "comparison.json", files["comparison.json"]))
    web = json.loads((root / "roundtrip.json").read_bytes())
    sampling = json.loads((root / "sampling.json").read_bytes())
    offline = read("offline.json")
    require(
        web["ok"] is True and web["errors"] == [] and len(web["runs"]) == 2,
        "在线读数检查未通过",
    )
    require(
        offline["htmlSha"] == html_sha.lower()
        and not offline["errors"]
        and offline["syntheticEntry"] is False
        and len(offline["requests"]) == 1
        and offline["requests"][0][1].startswith("file:///")
        and len(offline["runs"]) == 2,
        "离线检查不符",
    )

    def pairing(rows: list[Record]) -> list[tuple[Any, ...]]:
        return [(g["modes04"], g["modes05"], g["status"]) for g in rows]

    planes = [(s["z_mm"], s["offset_xy_mm"], s["points"]) for s in sampling["slices"]]
    require(
        planes == [(z, 0, 2264) for z in (0, 1, 3, 5, 6)] + [(0, 1, 2248)]
        and all(
            s["unchanged_pairing"] is True
            and pairing(s["groups"]) == pairing(report["groups"])
            for s in sampling["slices"]
        ),
        "采样位置或配对发生变化",
    )
    counts: dict[str, int] = {}
    for index, rev in enumerate(REVS):
        entry = report[rev.lower()]
        rid = entry["run_id"]
        frozen = entry["review_sha256"]
        binding = manifest["runs"][rev]
        online = rows(web, rev)
        local = rows(offline, rev)
        view = read(f"view-{rev}.json")
        recovery = read(f"recover-{rev}.json")
        negative = read(f"negative-{rev}.json")
        for record in (binding, online, recovery, negative):
            require(
                (record["run_id"], record["review_sha256"]) == (rid, frozen),
                f"{rev} 在线或回归运行错配",
            )
        for record in (local, view):
            require(
                (record["run"], record["reviewSha"]) == (rid, frozen),
                f"{rev} 查看页运行错配",
            )
        require(
            negative["other"]["run_id"] == report[REVS[1 - index].lower()]["run_id"]
            and negative["other"]["review_sha256"]
            == report[REVS[1 - index].lower()]["review_sha256"]
            and set(negative["checks"]) == NEGATIVE_CASES
            and negative["source_files_unchanged"] > 0,
            f"{rev} 交叉反例不完整",
        )
        results = entry["result_sha256"]
        [vtu] = [v for k, v in results.items() if k.endswith(".vtu")]
        require(
            sampling["run_ids"][index] == rid
            and sampling["review_sha256"][index] == frozen
            and sampling["vtu_sha256"][index]
            == vtu
            == local["vtuSha"]
            == view["vtuSha"],
            f"{rev} 场文件不符",
        )
        require(
            online["inp"]["sha256"]
            == entry["source_sha256"][rev + ".inp"]
            == results[f"run/{rid}/ccx/model.inp"]
            and online["dat"]["sha256"]
            == view["datSha"]
            == results[f"run/{rid}/ccx/model.dat"],
            f"{rev} 原始表或输入错配",
        )
        require(
            recovery["sha256"] == results
            and set(recovery["restored_result_sha256"])
            == {"restored", "restored-field"}
            and len(set(recovery["restored_result_sha256"].values())) == 1
            and recovery["source_files_unchanged"] > 0,
            f"{rev} 恢复证据不符",
        )
        freqs = entry["frequencies_hz"]
        require(
            len(freqs) == 6
            and local["hz"] == freqs
            and len(view["modes"]) == len(online["modes"]) == 6,
            f"{rev} 六阶数据不全",
        )
        for i, hz in enumerate(freqs):
            mode = online["modes"][i]
            single = view["modes"][i]
            require(
                mode["mode"] == single["mode"] == i + 1
                and single["covered"] == entry["nodes"]
                and mode["run_id"] == rid
                and mode["ok"] is True
                and mode["dat_raw"] == entry["dat_hz"][i]
                and single["hz"] == hz == float(mode["dat_raw"]) == mode["dat_hz"]
                and all(
                    mode[k]["ok"] is True
                    and float(mode[k]["text"]) == mode[k]["hz"] == hz
                    for k in DISPLAY
                ),
                f"{rev} 第 {i + 1} 阶显示与原表不符",
            )
        counts[rev] = len(freqs) * len(DISPLAY)
    moved = read("relocate-R05.json")
    require(
        moved["ok"] is True
        and moved["run_id"] == report["r05"]["run_id"]
        and moved["review_sha256"] == report["r05"]["review_sha256"]
        and moved["copy_unchanged"]
        and moved["source_unchanged"]
        and moved["zip"]["source_unchanged"]
        and moved["zip"]["copy_unchanged"],
        "R05 移位证据不符",
    )
    return {
        "runs": sampling["run_ids"],
        "display_checks": counts,
        "scope": "仅核对本轮查阅与回归记录，不作工程放行",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--html-sha256", required=True)
    parser.add_argument("--manifest-sha256", required=True)
    args = parser.parse_args()
    try:
        print(
            json.dumps(
                check_report(args.root, args.html_sha256, args.manifest_sha256),
                ensure_ascii=False,
            )
        )
    except (ValueError, KeyError, IndexError, TypeError, OSError) as exc:
        parser.exit(1, f"交付核验失败，{exc}\n")
