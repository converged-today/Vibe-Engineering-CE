"""只读导出已完成八孔、四孔计算的指定提案评审快照。标准输出仅含 JSON。"""

import argparse
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from hashlib import sha256
from io import TextIOWrapper
from pathlib import Path
from typing import Any

type Record = dict[str, Any]
_CASES = ("eight", "four")
_R04_REVIEW = "b62c51b08ceca5a8a807c636885c21bbf4ea96c78ee2635d51d0fb8a563fd05e"
_EIGHT_INPUT = "a7c2f96eb676bd0e16a0a25349118f7f789524d98d1361c497632db75e24dda2"


def _check(ok: object, reason: str) -> None:
    if not ok:
        raise ValueError(reason)


def _bound_bytes(path: Path, expected: str) -> bytes:
    from vibe_engineering.cad.trace import _read

    raw = _read(path)
    _check(sha256(raw).hexdigest() == expected, f"核验期间 {path.name} 已变化")
    return raw


def _bound(path: Path, expected: str) -> Record:
    from vibe_engineering.cad.trace import _record

    return _record(_bound_bytes(path, expected))


def _baseline(folder: Path, state: Record) -> Record:
    from vibe_engineering.cad.release import native_dir

    release = state["release"]
    native = native_dir(folder, release)
    geo = _bound(native / "geometry.json", release["geometry_sha256"])
    base = state["base"]
    row = geo["revisions"]["R04"]
    _check(
        base["revision"] == "R04"
        and base["run_id"] == "Rztnykz9i"
        and base["review_sha256"] == _R04_REVIEW
        and base["native_sha256"] == release["base_sha256"] == row["native_sha256"]
        and base["step_sha256"] == row["step_sha256"]
        and base["design_mass_kg"] == row["mass_kg"]
        and base["volume_mm3"] == row["volume_mm3"],
        "提案基线与发布件的 R04 来源不一致",
    )
    # R04 只列基线引用。当前提案未附那次历史运行的场文件。
    return {
        k: base[k]
        for k in (
            "revision",
            "run_id",
            "review_sha256",
            "native_sha256",
            "step_sha256",
            "design_mass_kg",
            "volume_mm3",
        )
    }


def _proofs(
    folder: Path, eight: Record, four: Record, four_path: Path
) -> dict[str, Record]:
    from vibe_engineering.cad.four_trace import verify_four
    from vibe_engineering.cad.iteration import _evidence
    from vibe_engineering.cad.trace import _read, _record

    # 只调用纯读取函数。不初始化 Iterations，不打开写锁或调用会恢复中断任务的 read。
    proofs = {
        "eight": _evidence(folder, eight)["trace"],
        "four": verify_four(four_path, four),
    }
    # 创建运行时允许尚无清单，导出已完成的运行时必须能读回原清单。
    provenance = folder / "jobs" / eight["attempt"] / "provenance.json"
    _check(_record(_read(provenance)) == proofs["eight"], "八孔运行来源与原清单不符")
    a, b = eight["review"], four["review"]
    _check(
        all(
            a[k] == b[k]
            for k in (
                "step_sha256",
                "geometry_sha256",
                "mesh_sha256",
                "nodes",
                "elements",
                "units",
                "design_mass_kg",
                "material",
                "loads",
                "request",
            )
        )
        and a["sha256"] != b["sha256"]
        and a["inp_sha256"] != b["inp_sha256"]
        and len(
            {
                proofs["eight"]["run_id"],
                proofs["four"]["run_id"],
                eight["base"]["run_id"],
            }
        )
        == 3,
        "两工况没有绑定同一设计和网格，或混用了冻结输入及运行",
    )
    return proofs


def _replay(book: Record, proposal: str, sources: Record) -> Record:
    from vibe_engineering.flow.decision import _hash, evaluate
    from vibe_engineering.flow.validation import check_activity

    events = book["entries"][proposal]["events"]
    head, main = book["head"], book["mainline"]
    _check(
        isinstance(events, list)
        and len(events) <= book["serial"]
        and sources["proposal_id"] == proposal
        and sources["base_id"] == "R04",
        "验证历史与提案或基线不符",
    )
    # 此工作区只有一次主线推进。合入提案的全部事件都必须基于 R04。
    prior_head = "R04"
    seen: set[str] = set()
    for i, event in enumerate(events, 1):
        if event["head"] != prior_head:
            _check(
                main is not None
                and main["proposal_id"] != proposal
                and prior_head == "R04"
                and event["head"] == head,
                f"第 {i} 条评审事件的主线指针不符",
            )
            prior_head = head
        # 工况完成前的历史保留空来源。已完成的同一运行不得在后续事件中消失。
        original = event["sources"]
        seen.update(case for case in _CASES if original[case] is not None)
        expected = {**sources, **{case: None for case in _CASES if case not in seen}}
        _check(
            _hash(original) == _hash(expected)
            and ("four" not in seen or "eight" in seen),
            f"第 {i} 条评审事件与发布件或指定运行不一致",
        )
    decision = evaluate(events, sources, head)
    check_activity(events)
    return decision


def _history(book: Record, proposal: str, sources: Record) -> Record:
    from vibe_engineering.flow.decision import _hash
    from vibe_engineering.flow.validation import _snapshot

    head, main = book["head"], book["mainline"]
    # 先查整个验证空间，不能因当前提案未合入而忽略其他提案的残留合入事件。
    merges = [
        (key, i)
        for key, item in book["entries"].items()
        for i, event in enumerate(item["events"])
        if event["action"] == "merge"
    ]
    if main is None:
        _check(head == "R04" and not merges, "主线指针与合入历史不符")
        return _replay(book, proposal, sources)

    key = main["proposal_id"]
    _check(
        len(merges) == 1
        and merges[0][0] == key
        and merges[0][1] == len(book["entries"][key]["events"]) - 1,
        "主线必须指向唯一且位于提案末尾的合入事件",
    )
    event = book["entries"][key]["events"][-1]
    _check(
        _hash(main) == _hash(_snapshot(event))
        and head == main["sources"]["release_id"]
        and (key == proposal) == (head == sources["release_id"]),
        "主线与合入事件或发布件不符",
    )
    # 按原顺序复算全部事件，包括批准后改判据再恢复的情况。
    merged = _replay(book, key, sources if key == proposal else main["sources"])
    _check(
        merged["stage"] == "merged"
        and not merged["blockers"]
        and _hash(main["decision"]) == _hash(merged),
        "主线与批准后合入的对象不符",
    )
    return merged if key == proposal else _replay(book, proposal, sources)


def _check_field_headers(review: Path, proof: Record, result: Record) -> None:
    """只核对归档的 FRD 和 VTU 场头。振型向量不重新归一化或配对。"""
    job = review / "jobs" / proof["job_id"]
    hashes = proof["hashes"]
    frd = _bound_bytes(
        job / "run" / proof["run_id"] / "ccx" / "model.frd", hashes["model.frd"]
    )
    modes = re.findall(rb"(?m)^ +1PMODE +(\d+) *\r?$", frd)
    frames = re.findall(rb"(?m)^ +100CL +\d+ +(\S+) +(\d+) ", frd)
    fields = result["fields"]
    _check(
        len(modes) == len(frames) == frd.count(b"-4  DISP") == len(fields) == 6
        and all(
            int(mode) == field["mode"]
            and float(hz) == field["frd_hz"]
            and int(nodes) == field["covered_nodes"]
            for mode, (hz, nodes), field in zip(modes, frames, fields, strict=True)
        ),
        "FRD 振型阶次、频率或节点数与结果场摘要不符",
    )
    digest = hashes["model.vtu"]
    raw = _bound_bytes(job / "results" / (digest[:24] + ".vtu"), digest)
    try:
        pieces = ET.fromstring(raw).findall("UnstructuredGrid/Piece")
    except ET.ParseError as exc:
        raise ValueError("VTU 场文件格式不符") from exc
    mesh = result["input"]["mesh"]
    _check(
        len(pieces) == 1
        and pieces[0].get("NumberOfPoints") == str(mesh["nodes"])
        and pieces[0].get("NumberOfCells") == str(mesh["elements"]),
        "VTU 网格规模与原输入不符",
    )
    for field in fields:
        arrays = pieces[0].findall(f"PointData/DataArray[@Name='{field['field']}']")
        _check(
            len(arrays) == 1
            and arrays[0].get("NumberOfComponents") == "3"
            and (arrays[0].text or "").strip(),
            f"VTU 缺少有效的三分量振型场 {field['field']}",
        )


def _condition(
    path: Path, state: Record, proof: Record, metric: Record, case: str
) -> Record:
    hashes = proof["hashes"]
    result = _bound(path / "result.json", hashes["result.json"])
    ticket = _bound(path / "ticket.json", hashes["ticket.json"])["ticket"]
    audit = _bound(path.parent / "audit.json", hashes["audit.json"])
    original = result["input"]
    submission = original["target"]["submission"]
    _check(
        result["units"] == original["units"] == submission["units"]
        and submission["solver"] == ticket["solver"],
        "结果单位或求解器与原输入不符",
    )
    _check_field_headers(path, proof, result)
    if case == "eight":
        _check(
            audit["physical_digest"] == _EIGHT_INPUT, "八孔实际求解输入不符合公开模板"
        )
    # 票据号在各自队列中编号，跨工况可能相同。始终同时保留目录、运行与输入。
    return {
        **metric,
        "raw_hz": state["result"]["frequencies_hz"][0],
        "candidate_hz": state["result"]["frequencies_hz"][0]
        if metric["status"] == "candidate"
        else None,
        "current_hz": metric["value_hz"],
        "attempt": state["attempt"],
        "job_id": proof["job_id"],
        "ticket_id": proof["ticket_id"],
        "ticket": ticket,
        "simulated": proof["simulated"],
        "reviewer": state["reviewer"],
        "review_sha256": hashes["review.json"],
        "inp_sha256": hashes["R05.inp"],
        "input": {
            **state["review"],
            "source": original["source"],
            "rib_mm": original["rib_mm"],
            "volume_mm3": original["volume_mm3"],
            "source_sha256": original["source_sha256"],
            "mesh": original["mesh"],
            "supports": audit["constraints"],
            "physical_digest": audit["physical_digest"],
            "fingerprint": original["target"]["fingerprint"],
            "solver": submission["solver"],
            "solver_version": result["solver_version"],
            "executable_sha256": submission["executable_sha256"],
            "adapter_version": submission["adapter_version"],
            "backend_sha256": original["backend_sha256"],
        },
        "frequencies_hz": state["result"]["frequencies_hz"],
        "fields": result["fields"],
        "result_scope": result["scope"],
        "warnings": result["warnings"],
        "result_sha256": hashes["result.json"],
        "dat_sha256": hashes["model.dat"],
        "frd_sha256": hashes["model.frd"],
        "vtu_sha256": hashes["model.vtu"],
        "hashes": hashes,
    }


def _report(workspace: Path, proposal: str, version: int) -> Record:
    from vibe_engineering.cad.trace import _read, _record
    from vibe_engineering.flow.validation import _source

    _check(
        isinstance(proposal, str) and re.fullmatch(r"P[0-9]{4,8}", proposal),
        "提案编号无效",
    )
    _check(type(version) is int and version > 0, "验证版本无效")
    root = Path(os.path.abspath(workspace))
    folder = root / "proposals" / proposal
    state_file, book_file = folder / "state.json", root / "validation.json"
    state_raw, book_raw = _read(state_file), _read(book_file)
    eight, book = _record(state_raw), _record(book_raw)
    _check(
        type(book["schema"]) is int
        and book["schema"] == 1
        and type(book["serial"]) is int
        and book["serial"] >= 0
        and eight["id"] == proposal
        and type(eight["version"]) is int
        and isinstance(eight["events"], list)
        and eight["version"] == len(eight["events"]) > 0
        and version == book["serial"] + eight["version"],
        "验证版本或提案不符，请重新核对当前快照",
    )
    item = book["entries"][proposal]
    four = item["four"]
    for name, state in (("八孔", eight), ("四孔", four)):
        _check(
            state["phase"] == "completed" and state["error"] is None,
            f"{name}工况尚未完成",
        )
        _check(re.fullmatch("[0-9a-f]{16}", state["attempt"]), f"{name}作业编号无效")
    actions = [event["action"] for event in eight["events"]]
    _check(
        eight["draft"] is None
        and eight["adopted"] is True
        and not eight.get("unverified")
        and actions[0] == "base"
        and actions.count("published") == 1
        and actions[actions.index("published") - 1] == "draft"
        and actions[-6:]
        == ["adopted", "preparing", "prepared", "confirmed", "running", "completed"],
        "提案记录与发布、采用或运行阶段不符",
    )
    base = _baseline(folder, eight)
    release = eight["release"]
    paths = {
        "eight": folder / "jobs" / eight["attempt"] / "review",
        "four": root / "validation" / proposal / four["attempt"] / "review",
    }
    states = {"eight": eight, "four": four}
    proofs = _proofs(folder, eight, four, paths["four"])
    sources = {
        "proposal_id": proposal,
        "release_id": release["id"],
        "base_id": "R04",
        "base_mass_kg": base["design_mass_kg"],
        "mass_kg": release["design_mass_kg"],
        "material_revision": release["material_revision"],
        "step_sha256": release["step_sha256"],
        "native_sha256": release["native_sha256"],
        **{case: _source({**states[case], "trace": proofs[case]}) for case in _CASES},
    }
    decision = _history(book, proposal, sources)
    conditions = {
        case: _condition(
            paths[case], states[case], proofs[case], decision["metrics"][case], case
        )
        for case in _CASES
    }
    _check(
        all(
            row["input"][key] == release[key]
            for row in conditions.values()
            for key in ("volume_mm3", "rib_mm")
        ),
        "原输入的体积或加强筋宽度与发布件不符",
    )
    _check(
        proofs == _proofs(folder, eight, four, paths["four"])
        and _read(state_file) == state_raw
        and _read(book_file) == book_raw,
        "导出期间提案或证据发生变化",
    )
    return {
        "schema": 1,
        "proposal_id": proposal,
        "version": version,
        "scope": "本机公开端盖 R05 评审快照。模拟复核仅供演练，未作独立工程参照验收。",
        "verification": "两工况冻结输入、运行、票据、文件摘要、DAT 六阶频率与 FRD/VTU 场头。未重新计算振型向量。R04 仅列基线引用。",
        "simulated": decision["simulated"],
        "head": book["head"],
        "mainline": book["mainline"],
        "base": base,
        "release": release,
        "sources": sources,
        "policy": {
            "limit_hz": decision["limit_hz"],
            "eight_required": True,
            "four_required": decision["four_required"],
            "metric": "first_frequency",
            "unit": "Hz",
            "comparison": ">=",
        },
        "budget": {
            **decision["mass"],
            "others_source": "PRD §2.1 其余部件样例合计，未提供逐件明细",
        },
        "decision": decision,
        "worst": decision["worst"],
        "conditions": conditions,
        "events": item["events"],
        "proposal_events": eight["events"],
        "state_sha256": sha256(state_raw).hexdigest(),
        "validation_sha256": sha256(book_raw).hexdigest(),
    }


def report(workspace: Path, proposal: str, version: int) -> Record:
    """仅查指定版本。任何来源缺失或不一致均拒绝导出。"""
    try:
        snapshot = _report(workspace, proposal, version)
        json.dumps(snapshot, allow_nan=False)
        return snapshot
    except (
        KeyError,
        IndexError,
        TypeError,
        AttributeError,
        ArithmeticError,
        RuntimeError,
    ) as exc:
        raise ValueError("评审快照或原证据结构不完整") from exc


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--proposal", required=True)
    parser.add_argument("--version", type=int, required=True, help="验证版本")
    args = parser.parse_args(argv)
    try:
        snapshot = report(args.workspace, args.proposal, args.version)
        print(json.dumps(snapshot, ensure_ascii=False, indent=2, allow_nan=False))
    except (ValueError, OSError) as exc:
        parser.exit(1, f"无法导出评审快照，{exc}\n")


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    if isinstance(sys.stdout, TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    main()
