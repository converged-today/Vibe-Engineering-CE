"""旧库迁移和新会话提交共用的状态结构及版本 1.0 编码规则。"""

import json
from typing import Any


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs) or "__proto__" in result:
        raise ValueError
    return result


def _check_depth(value: object, depth: int = 0) -> None:
    if depth > 64:
        raise ValueError
    if isinstance(value, (list, dict)):
        for item in value.values() if isinstance(value, dict) else value:
            _check_depth(item, depth + 1)


def _ids(rows: object, width: int) -> set[str]:
    if not isinstance(rows, list) or not rows:
        raise ValueError
    ids: set[str] = set()
    for row in rows:
        if (
            not isinstance(row, list)
            or len(row) < width
            or not all(isinstance(v, str) and v.strip() for v in row[:width])
            or row[0] in ids
        ):
            raise ValueError
        ids.add(row[0])
    return ids


def decode(data: bytes | bytearray) -> object:
    return json.loads(data.decode("utf-8"), object_pairs_hook=_unique)


def encode_state(state: object) -> bytes:
    if not isinstance(state, dict) or not state:
        raise ValueError
    _check_depth(state)
    # shell.js 仅为已打开的系统创建状态，目录中可有尚未打开的系统。
    projects = _ids(state.get("catalog"), 2)
    systems = _ids(state.get("systems"), 5)
    index, states = state.get("index"), state.get("states")
    if (
        not isinstance(index, str)
        or not isinstance(states, dict)
        or index not in states
        or not states.keys() <= systems
        or any(row[1] not in projects for row in state["systems"])
    ):
        raise ValueError
    for item in states.values():
        nodes = item.get("nodes") if isinstance(item, dict) else None
        if not isinstance(nodes, list) or not nodes:
            raise ValueError
        seen: set[str] = set()
        for node in nodes:
            key = node.get("id") if isinstance(node, dict) else None
            if not isinstance(key, str) or not key.strip() or key in seen:
                raise ValueError
            seen.add(key)
    return json.dumps(
        state,
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
