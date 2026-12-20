"""公开端盖的逐指标采信、质量预算与合入条件。调用方负责重取证据和原子保存。"""

import json
import re
from copy import deepcopy
from dataclasses import dataclass, field
from decimal import Decimal, localcontext
from hashlib import sha256
from typing import Any

type Record = dict[str, Any]

_PART_LIMIT = Decimal("1.50")
_ASSEMBLY_LIMIT = Decimal("23.10")
_OTHERS = Decimal("21.54")
_CASES = ("eight", "four")
_NAMES = {"eight": "八孔固定", "four": "四孔固定"}


def _require(ok: object, message: str) -> None:
    if not ok:
        raise ValueError(message)


def _text(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip() or not value.isprintable():
        raise ValueError(f"{name} 不能为空或含控制字符")
    return value


def _number(value: object, name: str) -> Decimal:
    _require(type(value) in (int, float), f"{name} 需要有效数值")
    number = Decimal(str(value))
    _require(number.is_finite() and number >= 0, f"{name} 需要非负有限值")
    _require(
        Decimal(str(float(number))) == number, f"{name} 无法以 JSON 浮点数无损表示"
    )
    return number


def _hash(data: object) -> str:
    try:
        encoded = json.dumps(
            data,
            ensure_ascii=False,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        )
    except (TypeError, RecursionError) as exc:
        raise ValueError("记录必须为 JSON 数据") from exc
    return sha256(encoded.encode()).hexdigest()


def _digest(value: object, name: str) -> None:
    _require(
        isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value),
        f"{name} 摘要无效",
    )


def _check_sources(sources: Record) -> None:
    _require(isinstance(sources, dict), "缺少提案来源")
    for key in ("proposal_id", "release_id", "base_id", "material_revision"):
        _text(sources.get(key), key)
    _require(sources["release_id"] != sources["base_id"], "发布件与基线标识冲突")
    for key in ("step_sha256", "native_sha256"):
        _digest(sources.get(key), key)
    for key in ("base_mass_kg", "mass_kg"):
        _require(_number(sources.get(key), key) > 0, "设计质量须大于零")
    for case in _CASES:
        _require(case in sources, "缺少工况来源")
        run = sources[case]
        if run is None:
            continue
        _require(isinstance(run, dict), "运行来源无效")
        _text(run.get("run_id"), "运行号")
        for key in ("review_sha256", "inp_sha256"):
            _digest(run.get(key), key)
        _number(run.get("hz"), "一阶频率")
        _require(type(run.get("simulated")) is bool, "运行缺少演练标记")
    if sources["eight"] and sources["four"]:
        _require(
            sources["eight"]["run_id"] != sources["four"]["run_id"],
            "八孔与四孔不可共用运行",
        )


@dataclass
class _State:
    limit: Decimal = Decimal(500)
    four_required: bool = False
    # 每个工况仅绑定自己的运行。补算四孔不改变八孔的采信。
    choices: dict[str, tuple[str, str]] = field(default_factory=dict)
    stage: str = "open"
    reviewed: str | None = None
    simulated_merge: bool = False


def _binding(sources: Record, case: str) -> str:
    design = {k: v for k, v in sources.items() if k not in _CASES}
    return _hash([design, case, "first_frequency", "Hz", sources[case]])


def _budget(sources: Record, blockers: list[str]) -> Record:
    # PRD §2.1 仅给出其余位置的样例合计，不从分析数量、网格或算例质量推算。
    part = _number(sources["mass_kg"], "前端盖设计质量")
    total = part + _OTHERS
    if part > _PART_LIMIT:
        blockers.append("前端盖设计质量超过 1.50 kg")
    if total > _ASSEMBLY_LIMIT:
        blockers.append("总成质量超过 23.10 kg 样例预算")
    return {
        "part_kg": float(part),
        "part_limit_kg": float(_PART_LIMIT),
        "part_margin_kg": float(_PART_LIMIT - part),
        "others_kg": float(_OTHERS),
        "total_kg": float(total),
        "total_limit_kg": float(_ASSEMBLY_LIMIT),
        "total_margin_kg": float(_ASSEMBLY_LIMIT - total),
        "passed": part <= _PART_LIMIT and total <= _ASSEMBLY_LIMIT,
    }


def _metric(state: _State, sources: Record, case: str) -> Record:
    run = sources[case]
    status = "missing" if run is None else "candidate"
    value = margin = None
    previous = state.choices.get(case)
    if run and previous and previous[0] == _binding(sources, case):
        if previous[1] == "return_metric":
            status = "returned"
        else:
            value = _number(run["hz"], "一阶频率")
            margin = value - state.limit
            status = "passed" if margin >= 0 else "failed"
    return {
        "required": case == "eight" or state.four_required,
        "status": status,
        "value_hz": float(value) if value is not None else None,
        "margin_hz": float(margin) if margin is not None else None,
        "run_id": run["run_id"] if run else None,
    }


def _summary(state: _State, sources: Record, head: str) -> Record:
    blockers: list[str] = []
    mass = _budget(sources, blockers)
    metrics = {case: _metric(state, sources, case) for case in _CASES}
    reasons = {
        "missing": "缺少运行证据",
        "candidate": "待采信",
        "returned": "已退回",
        "failed": "未达标",
    }
    accepted = {}
    for case, metric in metrics.items():
        if not metric["required"]:
            continue
        if metric["status"] != "passed":
            blockers.append(_NAMES[case] + "一阶频率" + reasons[metric["status"]])
        if metric["value_hz"] is not None:
            accepted[case] = metric["value_hz"]
    stage = state.stage
    if stage == "merged":
        if head != sources["release_id"] or state.reviewed != _hash(sources):
            blockers.append("当前主线或证据与合入记录不一致")
    else:
        if head != sources["base_id"] or head != "R04":
            blockers.append("主线已推进，请基于新基线复核")
        if stage == "approved" and (blockers or state.reviewed != _hash(sources)):
            stage = "open"
    return {
        "limit_hz": float(state.limit),
        "four_required": state.four_required,
        "metrics": metrics,
        "mass": mass,
        # 两工况使用同一下限，直接比较原值以免大下限下的余量转浮点后相同。
        "worst": min(accepted, key=accepted.__getitem__) if accepted else None,
        "blockers": blockers,
        "can_approve": not blockers and stage in ("open", "returned"),
        "can_merge": not blockers and stage == "approved",
        "stage": stage,
        "simulated": state.simulated_merge
        or any(sources[k] and sources[k]["simulated"] for k in _CASES),
    }


def _apply(
    state: _State, sources: Record, head: str, action: str, args: Record
) -> Record:
    before = _summary(state, sources, head)
    _require(before["stage"] != "merged", "已合入的提案只读")
    _require(isinstance(args, dict), "操作参数无效")
    if action in ("accept", "return_metric"):
        fields = {"condition", "run_id", "reason"}
    elif action == "policy":
        fields = {"limit_hz", "four_required"}
    elif action in ("approve", "return_review", "merge"):
        fields = {"reason"}
    else:
        raise ValueError("未知评审操作")
    _require(args.keys() == fields, "操作参数缺失或存在多余字段")
    if "reason" in fields:
        _require(isinstance(args["reason"], str), "理由须为文本")
        if action in ("return_metric", "return_review"):
            _require(args["reason"].strip(), "退回须填写理由")

    if action in ("accept", "return_metric"):
        case = args["condition"]
        _require(case in _CASES, "工况无效")
        metric = before["metrics"][case]
        _require(
            metric["run_id"] and args["run_id"] == metric["run_id"], "运行与工况不符"
        )
        _require(metric["status"] == "candidate", "该运行不是待采信候选")
        state.choices[case] = (_binding(sources, case), action)
        state.stage = "open"
    elif action == "policy":
        threshold = _number(args["limit_hz"], "频率下限")
        required = args["four_required"]
        _require(type(required) is bool, "四孔必验设置须为布尔值")
        _require(
            (threshold, required) != (state.limit, state.four_required), "判据没有变化"
        )
        state.limit, state.four_required = threshold, required
        state.stage = "open"
    elif action == "return_review":
        state.stage = "returned"
    elif action == "approve":
        _require(before["can_approve"], "尚未满足评审批准条件")
        state.stage = "approved"
        state.reviewed = _hash(sources)
    else:
        _require(before["can_merge"], "合入前须核对基线、有效批准及全部必验证据")
        state.stage = "merged"
        state.simulated_merge = before["simulated"]
        head = sources["release_id"]
    return _summary(state, sources, head)


def _replay(events: list[Record], sources: Record, head: str) -> _State:
    _require(isinstance(events, list), "评审历史格式无效")
    _text(head, "主线")
    _check_sources(sources)
    state = _State()
    for event in events:
        _require(isinstance(event, dict), "评审事件格式无效")
        _require(
            {"action", "args", "sources", "head", "decision"} <= event.keys(),
            "评审事件缺少原始记录",
        )
        old = event["sources"]
        _check_sources(old)
        _require(old["proposal_id"] == sources["proposal_id"], "提案历史不符")
        result = _apply(
            state,
            old,
            _text(event.get("head"), "历史主线"),
            event["action"],
            event["args"],
        )
        _require(
            _hash(event.get("decision")) == _hash(result), "历史判定与原证据或判据不符"
        )
    return state


def evaluate(events: list[Record], sources: Record, head: str) -> Record:
    """按历史判据重放，再用调用方重新核验的当前来源和主线计算可执行操作。"""
    with localcontext() as ctx:
        ctx.prec = 50
        return _summary(_replay(events, sources, head), sources, head)


def decide(
    events: list[Record], sources: Record, head: str, action: str, args: Record
) -> Record:
    """产生一条独立事件。时间、序号和合入时主线的实际移动由存储事务负责。"""
    with localcontext() as ctx:
        ctx.prec = 50
        state = _replay(events, sources, head)
        decision = _apply(state, sources, head, action, args)
    return {
        "action": action,
        "args": deepcopy(args),
        "sources": deepcopy(sources),
        "head": head,
        "decision": decision,
    }
