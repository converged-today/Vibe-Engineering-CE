"""第 07 章。对已保存的 VibeCAE 草稿预览及应用提取阶数，授权与提交由宿主负责。"""

import json
import re
from copy import deepcopy
from dataclasses import dataclass
from hashlib import sha256
from typing import Any

from vibe_engineering.solver.model_input import MAX_MODES

type Record = dict[str, Any]


def _record(value: object) -> Record:
    if isinstance(value, dict):
        return value
    raise ValueError("模态设置不完整，请打开目标工况核对并保存。")


def _rows(value: object) -> list[Record]:
    if not isinstance(value, list) or not all(isinstance(x, dict) for x in value):
        raise ValueError("工程记录格式异常，请核对目标工况。")
    return value


def _one(rows: list[Record], identity: object, label: str) -> Record:
    if not isinstance(identity, str) or not identity.strip():
        raise ValueError(f"{label}标识缺失，请人工复核。")
    found = [row for row in rows if row.get("id") == identity]
    if len(found) != 1:
        raise ValueError(f"{label}缺失或有歧义，请人工复核。")
    return found[0]


def _index(value: object) -> list[Any]:
    if isinstance(value, str):
        try:
            parts = json.loads(value)
            if isinstance(parts, list):
                return parts
        except (ValueError, RecursionError):
            pass
    raise ValueError("设置索引无效，请重新打开模态分析并核对版本。")


def _condition(system: Record, node: Record, case_id: str) -> Record | None:
    cases = _rows(node.get("cases", []))
    first = cases[0].get("id") if cases else "default"
    selected = _record(system.get("activeCase", {})).get(node["id"]) or first
    if case_id != selected:
        raise ValueError("当前工况与目标不符，请重新选择。")
    if not cases:
        if case_id != "default":
            raise ValueError("找不到目标工况。")
        return None
    case = _one(cases, case_id, "工况")
    if (
        case.get("historic")
        or case.get("readOnly")
        or (
            case is not cases[0]
            and (
                case.get("externalCase") is not True
                or system.get("systemKey")
                or node.get("standalone")
                or node.get("counterpart")
            )
        )
    ):
        raise ValueError("历史工况只读，请选择可编辑工况。")
    if case.get("rev", node.get("rev")) != node.get("rev"):
        raise ValueError("工况与分析的设计版本不一致。")
    return case


def _configuration(
    system: Record, node: Record, source: Record, target: Record
) -> tuple[Record, Record, Record | None]:
    # 对应 cae.js 的 Struct27.mount。次工况独立配置，共享几何范围。
    views = _record(system.get("cae"))
    view = _record(views.get(node["id"]))
    key = view.get("key")
    if not isinstance(key, str) or not key:
        raise ValueError("未保存模态设置，请先打开目标工况。")
    if any(
        other is not node and other.get("vtCaeKey") == key for other in system["nodes"]
    ) or any(
        uid != node["id"] and isinstance(row, dict) and row.get("key") == key
        for uid, row in views.items()
    ):
        raise ValueError("多个节点指向同一设置，归属有歧义，请人工复核。")
    parts = _index(key)
    rev, snap = node["rev"], node.get("vtSnap")
    trial = re.search(r"-T\d+$", rev)
    if trial and (not isinstance(snap, str) or not snap.strip()):
        raise ValueError("方案缺少设计快照，请先核对设计版本。")
    suffix = [snap] if trial else []
    if len(parts) != 7 + len(suffix):
        raise ValueError("设置索引与设计版本不符。")
    branch, rib = system.get("projectId") or "local", parts[6]
    pid = source["id"]
    if pid == "engine" and (system.get("systemKey") or rib is not None):
        pid = "drive"
    member = node.get("member") or ""
    slot = target["id"] if target is not node else member
    if (
        parts != [branch, node["id"], pid, "frequency", rev, slot, rib, *suffix]
        or node.get("vtCaeKey", key) != key
        or view.get("pid") != pid
        or view.get("rev") != rev
        or _index(view.get("scope")) != [branch, pid, rev, member, rib, *suffix]
        or (pid == "block" and rib is not None and system.get("rib", rib) != rib)
        or (rib is not None and type(rib) not in (int, float))
    ):
        raise ValueError("模态配置与当前对象、工况或设计版本不符，请重新核对。")
    db = _record(system.get("ceData"))
    config = _record(_record(db.get("configs")).get(key))
    version = config.get("version")
    if type(version) is not int or not 1 <= version < 2**53 - 1:
        raise ValueError("模态配置版本无效。")
    mesh = config.get("mesh")
    if (
        not isinstance(mesh, str)
        or view.get("mesh") != mesh
        or target.get("mesh", "") != mesh
        or config.get("remesh")
    ):
        raise ValueError("网格已变化或待重划，请重新核对。")
    if not mesh:
        return view, config, None
    record = _one(_rows(db.get("meshes")), mesh, "网格")
    if (
        record.get("scope") != view["scope"]
        or _record(record.get("input")).get("scope") != view["scope"]
    ):
        raise ValueError("网格与当前几何版本不符，请重新核对。")
    return view, config, record


def _control(config: Record, modes: int) -> Record:
    rows = _rows(config.get("nodes"))
    control = _one(rows, "control", "仿真控制")
    if (
        control.get("uid") != "control"
        or sum(r.get("uid") == "control" for r in rows) != 1
    ):
        raise ValueError("仿真控制标识有歧义，请人工复核。")
    values = _record(control.get("v"))
    if control.get("disabled") or values.get("scope") not in ("最低阶次", "中心频率"):
        raise ValueError("当前仿真控制未启用提取阶数。")
    before = values.get("modes")
    if type(before) is not int or before < 1:
        raise ValueError("原提取阶数缺失或无效。")
    for row in rows:
        if row.get("id") == "numerics" and not row.get("disabled"):
            settings = _record(row.get("v"))
            dimension = settings.get("dimension")
            if (
                settings.get("eigensolver") != "QZ"
                and settings.get("subspace") == "指定维数"
                and (type(dimension) is not int or dimension <= modes)
            ):
                raise ValueError("子空间维数应大于请求的阶数。")
    return values


@dataclass(frozen=True)
class _Change:
    preview: Record
    config: Record
    control: Record
    target: Record
    primary: Record | None


def _resolve(
    state: Record, system_id: str, node_id: str, case_id: str, modes: int
) -> _Change:
    if type(modes) is not int or not 1 <= modes <= MAX_MODES:
        raise ValueError(f"提取阶数须为 1 至 {MAX_MODES} 的整数。")
    if not all(isinstance(x, str) and x.strip() for x in (system_id, node_id, case_id)):
        raise ValueError("请明确指定系统、模态分析和工况。")
    if _record(state).get("index") != system_id:
        raise ValueError("当前系统已变化，请重新核对。")
    system = _record(_record(state.get("states")).get(system_id))
    nodes = _rows(system.get("nodes"))
    node = _one(nodes, node_id, "分析节点")
    if node.get("type") != "analysis" or node.get("kind") != "模态分析":
        raise ValueError("仅支持模态分析的提取阶数。")
    case = _condition(system, node, case_id)
    primary = case if case is not None and case is node["cases"][0] else None
    target = node if case is None or primary is not None else case
    for item in (node, case or {}):
        if item.get("mappingIssue") or item.get("status") == "待复核":
            raise ValueError("选区映射有歧义或待复核，请人工确认后重新预览。")
        if item.get("historic") or item.get("readOnly") or item.get("frozen"):
            raise ValueError("历史或冻结输入只读。")
    for tab in _rows(system.get("tabs", [])):
        if tab.get("key") == system.get("active") and (
            tab.get("vtLook")
            or tab.get("k")
            in ("archive", "caeHistory", "cadHistory", "evidence", "staticResult")
        ):
            raise ValueError("历史查看只读，请返回当前工作页。")
    source = _one(nodes, node.get("input") or node.get("parent"), "几何对象")
    parts = _record(_record(system.get("vt", {})).get("parts", {}))
    part = _record(parts.get(source["id"], {}))
    rev = node.get("rev")
    if (
        source.get("type") not in ("part", "assembly")
        or not isinstance(rev, str)
        or not rev.strip()
        or source.get("rev") != rev
        or part.get("active", rev) != rev
        or source.get("vtSnap") != node.get("vtSnap")
    ):
        raise ValueError("分析引用与当前设计版本或快照不符。")
    view, config, mesh = _configuration(system, node, source, target)
    values = _control(config, modes)
    # 摘要绑定新值与原输入，排除面板焦点、对话和独立运行记录。
    evidence = [
        system_id,
        system.get("systemKey"),
        node_id,
        case_id,
        modes,
        source,
        {k: v for k, v in node.items() if k not in ("cases", "externalSubmissions")},
        case,
        view["key"],
        view["scope"],
        config,
        mesh,
        [
            e
            for e in _rows(system.get("edges", []))
            if e.get("b") == node_id and e.get("kind") == "data"
        ],
    ]
    try:
        data = json.dumps(
            evidence, sort_keys=True, allow_nan=False, separators=(",", ":")
        ).encode()
    except (ValueError, TypeError, RecursionError):
        raise ValueError("模态输入格式异常，无法核对证据。") from None
    preview = {
        "before": values["modes"],
        "after": modes,
        "evidence": sha256(data).hexdigest(),
        "revision": rev,
        "version": config["version"],
        "mesh": config["mesh"],
    }
    return _Change(preview, config, values, target, primary)


def propose(
    state: Record, system_id: str, node_id: str, case_id: str, modes: int
) -> Record:
    """只读预览。摘要用于核对输入，授权由宿主另行检查。"""
    return _resolve(state, system_id, node_id, case_id, modes).preview


def apply_modes(
    state: Record, system_id: str, node_id: str, case_id: str, modes: int, evidence: str
) -> Record:
    """返回完整会话副本，宿主按原基版只提交目标系统。"""
    updated = deepcopy(state)
    change = _resolve(updated, system_id, node_id, case_id, modes)
    if change.preview["evidence"] != evidence:
        raise ValueError("原建议已失效，系统、工况、网格或输入发生变化，请重新预览。")
    if change.preview["before"] == modes:
        raise ValueError("提取阶数未变化，无需重复应用。")
    change.control["modes"] = modes
    change.config["version"] += 1
    change.target.update(status="待复算", value="")
    change.target.pop("vtRun", None)
    if change.primary is not None:
        change.primary["value"] = ""
        if "status" in change.primary:
            change.primary["status"] = "待复算"
    return updated
