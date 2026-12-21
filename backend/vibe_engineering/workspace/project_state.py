"""旧库迁移和新会话提交共用的状态结构及版本 1.0 编码规则。"""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from hashlib import sha256
from typing import Any, Self


class Conflict(Exception):
    def __init__(self, revision: int) -> None:
        self.revision = revision


class InvalidPatch(Exception):
    pass


class ObjectConflict(Conflict):
    def __init__(self, revision: int, system: str, keys: set[str]) -> None:
        super().__init__(revision)
        self.system = system
        self.keys = sorted(keys)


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
    return _canonical(state)


def _canonical(state: object) -> bytes:
    return json.dumps(
        state,
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _metadata(state: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in state.items() if k not in {"states", "index"}}


@dataclass(frozen=True)
class NodeUpdate:
    base: int
    node: dict[str, Any]


def _updates(
    value: object, expected: int, states: dict[str, Any]
) -> dict[str, dict[str, NodeUpdate]]:
    if not isinstance(value, dict) or value.keys() & states.keys():
        raise ValueError
    result: dict[str, dict[str, NodeUpdate]] = {}
    for system, updates in value.items():
        if not system.strip() or not isinstance(updates, dict) or not updates:
            raise ValueError
        result[system] = {}
        for key, update in updates.items():
            if (
                not key.strip()
                or not isinstance(update, dict)
                or update.keys() != {"base", "node"}
            ):
                raise ValueError
            base, node = update["base"], update["node"]
            if (
                type(base) is not int
                or not 0 < base <= expected
                or not isinstance(node, dict)
                or node.get("id") != key
            ):
                raise ValueError
            result[system][key] = NodeUpdate(base, node)
    return result


def _unique_ids(value: object) -> bool:
    return (
        isinstance(value, list)
        and all(isinstance(k, str) and k.strip() for k in value)
        and len(set(value)) == len(value)
    )


@dataclass(frozen=True)
class ObjectTransaction:
    base: int
    upserts: dict[str, dict[str, Any]]
    remove: list[str]
    fields: dict[str, Any]
    unset: list[str]
    order: list[str] | None

    @classmethod
    def parse(cls, data: object, expected: int) -> Self:
        if not isinstance(data, dict) or data.keys() - {
            "base",
            "upserts",
            "remove",
            "fields",
            "unset",
            "order",
        }:
            raise ValueError
        base = data.get("base")
        upserts, remove = data.get("upserts", {}), data.get("remove", [])
        fields, unset = data.get("fields", {}), data.get("unset", [])
        order = data.get("order")
        if (
            type(base) is not int
            or not 0 < base <= expected
            or not isinstance(upserts, dict)
            or any(
                not key.strip() or not isinstance(node, dict) or node.get("id") != key
                for key, node in upserts.items()
            )
            or not _unique_ids(remove)
            or upserts.keys() & set(remove)
            or not isinstance(fields, dict)
            or any(not key.strip() for key in fields)
            or not _unique_ids(unset)
            or fields.keys() & set(unset)
            or "nodes" in fields
            or "nodes" in unset
            or "order" in data
            and (not order or not _unique_ids(order))
            or not (upserts or remove or fields or unset or order)
        ):
            raise ValueError
        return cls(base, upserts, remove, fields, unset, order)


@dataclass(frozen=True)
class SessionPatch:
    expected: int
    states: dict[str, Any]
    metadata: dict[str, Any] | None
    index: str | None
    bases: dict[str, int]
    metadata_base: int
    fingerprint: str
    objects: dict[str, dict[str, NodeUpdate]] = field(default_factory=dict)
    transactions: dict[str, ObjectTransaction] = field(default_factory=dict)

    @classmethod
    def parse(cls, data: bytearray) -> Self:
        obj = decode(data)
        if not isinstance(obj, dict) or obj.keys() - {
            "expected_revision",
            "states",
            "objects",
            "transactions",
            "index",
            "metadata",
            "bases",
        }:
            raise ValueError
        expected, states = obj.get("expected_revision"), obj.get("states")
        metadata, index = obj.get("metadata"), obj.get("index")
        bases = obj.get("bases", {})
        if (
            type(expected) is not int
            or not 0 <= expected < 2**63
            or not isinstance(states, dict)
            or not all(
                key.strip() and (v is None or isinstance(v, dict))
                for key, v in states.items()
            )
            or (
                "metadata" in obj
                and (
                    not isinstance(metadata, dict)
                    or metadata.keys() & {"states", "index"}
                )
            )
            or ("index" in obj and not isinstance(index, str))
            or not (
                states
                or metadata
                or index
                or obj.get("objects")
                or obj.get("transactions")
            )
            or not isinstance(bases, dict)
            or bases.keys() - {"states", "metadata"}
            or ("metadata" in bases and metadata is None)
        ):
            raise ValueError
        versions, version = bases.get("states", {}), bases.get("metadata", expected)
        if (
            not isinstance(versions, dict)
            or versions.keys() - states.keys()
            or any(
                type(v) is not int or not 0 <= v <= expected
                for v in [version, *versions.values()]
            )
        ):
            raise ValueError
        objects = _updates(obj.get("objects", {}), expected, states)
        transactions = obj.get("transactions", {})
        if not isinstance(transactions, dict) or any(
            not key.strip() or key in states or key in objects for key in transactions
        ):
            raise ValueError
        return cls(
            expected,
            states,
            metadata,
            index,
            versions,
            version,
            sha256(_canonical(obj)).hexdigest(),
            objects,
            {
                key: ObjectTransaction.parse(tx, expected)
                for key, tx in transactions.items()
            },
        )

    def merge(
        self,
        revision: int,
        head: bytes | None,
        read: Callable[[int], bytes] | None = None,
    ) -> bytes:
        if self.objects or self.transactions:
            # 节点更新须先由工程事务逐个核对基版、业务指纹和当前版本。
            raise InvalidPatch
        if self.expected > revision:
            raise Conflict(revision)
        current = decode(head) if head else {}
        if not isinstance(current, dict):
            raise OSError("工作台保存点结构损坏")
        states = current.get("states", {})
        metadata = _metadata(current)
        # 回执只推进写入对象的已知版本。按基版分组，每个旧保存点只读一次。
        groups: dict[int, list[str]] = {}
        for key in self.states:
            groups.setdefault(self.bases.get(key, self.expected), []).append(key)
        if self.metadata is not None:
            groups.setdefault(self.metadata_base, [])
        for base, keys in groups.items():
            if base == revision:
                continue
            if base and read is None:
                raise Conflict(revision)
            old = decode(read(base)) if base and read else {}
            if not isinstance(old, dict):
                raise OSError("工作台基版结构损坏")
            if (
                self.metadata is not None
                and base == self.metadata_base
                and _canonical(_metadata(old)) != _canonical(metadata)
            ):
                raise Conflict(revision)
            # JSON 的 false、0、0.0 含义不同，不使用 Python 宽松相等比较。
            previous = old.get("states", {})
            for key in keys:
                if _canonical(previous.get(key)) != _canonical(states.get(key)):
                    raise Conflict(revision)
        for key, value in self.states.items():
            if value is None:
                states.pop(key, None)
            else:
                states[key] = value
        merged = self.metadata if self.metadata is not None else metadata
        index = self.index if self.index is not None else current.get("index")
        try:
            return encode_state({**merged, "states": states, "index": index})
        except (ValueError, RecursionError) as exc:
            raise InvalidPatch from exc
