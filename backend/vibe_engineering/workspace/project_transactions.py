"""第 08、09 章。以稳定 ID 合并工作台结构编辑，归属、输入与普通关联分开校验。"""

from graphlib import CycleError, TopologicalSorter
from typing import Any

from . import project_bindings
from .project_state import InvalidPatch, ObjectConflict, ObjectTransaction, _canonical

type Data = dict[str, Any]
type Edge = tuple[str, str, str]


def _row(value: object) -> Data:
    return value if isinstance(value, dict) else {}


def _positions(state: Data) -> Data:
    return _row(_row(state.get("graph")).get("pos"))


def _edges(state: Data) -> dict[Edge, Data]:
    rows = state.get("edges")
    if not isinstance(rows, list):
        return {}
    # 历史 PUT 允许早期工作台的非标准行，读取事件时不为它们补造关联。
    return {
        (e["kind"], e["a"], e["b"]): e
        for e in rows
        if isinstance(e, dict)
        and e.get("kind") in ("data", "reference")
        and all(isinstance(e.get(k), str) and e[k].strip() for k in ("a", "b"))
    }


def changes(system: str, old: object, new: object) -> tuple[list[Data], list[Data]]:
    before, after = _row(old), _row(new)
    left, right = _edges(before), _edges(after)
    relations = []
    for edge in sorted(left.keys() | right.keys()):
        if _canonical(left.get(edge)) == _canonical(right.get(edge)):
            continue
        kind, a, b = edge
        relations.append(
            {
                "system_id": system,
                "kind": kind,
                "source_id": a,
                "target_id": b,
                "change": "created"
                if edge not in left
                else "deleted"
                if edge not in right
                else "updated",
            }
        )
    previous = {n["id"]: n for n in before.get("nodes", [])}
    current = {n["id"]: n for n in after.get("nodes", [])}
    first, last = _positions(before), _positions(after)
    moves = []
    for key in sorted(previous.keys() & current.keys()):
        if previous[key].get("parent") != current[key].get("parent"):
            moves.append({"system_id": system, "object_id": key, "kind": "parent"})
        if _canonical(first.get(key)) != _canonical(last.get(key)):
            moves.append({"system_id": system, "object_id": key, "kind": "position"})
    return relations, moves


def undo_target(state: Data, tx: ObjectTransaction) -> str | None:
    if "edges" not in tx.fields and "edges" not in tx.unset:
        return None
    old, new = _edges(state), _edges(tx.fields)
    # 依赖链上的下游节点在数组中可能更靠前，以实际变动的输入口定位撤销前的保存点。
    targets = {
        edge[2]
        for edge in old.keys() | new.keys()
        if edge[0] == "data" and _canonical(old.get(edge)) != _canonical(new.get(edge))
    }
    for node in state["nodes"]:
        if node["id"] not in targets:
            continue
        updated = tx.upserts.get(node["id"])
        if updated and project_bindings.version(updated) < project_bindings.version(
            node
        ):
            return str(node["id"])
    return None


def _affected(before: Data, after: Data) -> set[str]:
    old, new = _edges(before), _edges(after)
    original = {n["id"]: n.get("inputVersion") for n in before["nodes"]}
    versions = {n["id"]: n.get("inputVersion") for n in after["nodes"]}
    downstream: dict[str, set[str]] = {}
    keys: set[str] = set()
    for edge in old.keys() | new.keys():
        kind, a, b = edge
        if kind != "data":
            continue
        if edge in new:
            downstream.setdefault(a, set()).add(b)
        if _canonical(old.get(edge)) != _canonical(new.get(edge)) and (
            edge in old
            or "input" in new.get(edge, {})
            or b in original
            and original[b] != versions.get(b)
        ):
            keys.add(b)
    pending = list(keys)
    while pending:
        for key in downstream.get(pending.pop(), set()) - keys:
            keys.add(key)
            pending.append(key)
    return keys


def _validate(
    before: Data, state: Data, removed: set[str], restore: Data | None
) -> None:
    old = {n["id"]: n for n in before["nodes"]}
    nodes = {n["id"]: n for n in state["nodes"]}
    ownership: TopologicalSorter[str] = TopologicalSorter()
    inputs: TopologicalSorter[str] = TopologicalSorter()
    for key, node in nodes.items():
        if key in old and node.get("type") != old[key].get("type"):
            raise InvalidPatch("不能更换已有对象的类型。")
        for field in ("parent", "input", "meshCaseOf", "meshStrategyOf", "forAnalysis"):
            owner = node.get(field)
            if owner in (None, ""):
                continue
            if not isinstance(owner, str) or owner not in nodes or owner == key:
                raise InvalidPatch("节点归属或引用对象不存在。")
            if field == "parent":
                ownership.add(key, owner)
            elif field == "input":
                inputs.add(key, owner)
    if "engine" in removed or "engine" in nodes and nodes["engine"].get("parent"):
        raise InvalidPatch("工程根节点不能删除或移动。")
    if removed:
        if state.get("selected") in removed:
            raise InvalidPatch("已删除节点仍被选中。")
        for section in ("jobs", "runs"):
            if any(_row(row).get("node") in removed for row in state.get(section, [])):
                raise InvalidPatch("作业或历史运行仍引用已删除节点。")
    left, right = _edges(before), _edges(state)
    edges = state.get("edges", [])
    if not isinstance(edges, list) or len(edges) != len(right):
        raise InvalidPatch("关联重复或包含非法类型。")
    affected = _affected(before, state)
    detached = {
        b
        for kind, a, b in left.keys() - right.keys()
        if kind == "data"
        and old.get(a, {}).get("type") in ("part", "assembly")
        and old.get(b, {}).get("type") == "analysis"
    }
    if restore is not None:

        def incoming(snapshot: Data) -> bytes:
            return _canonical(
                [
                    e
                    for (kind, _, b), e in sorted(_edges(snapshot).items())
                    if kind == "data" and b in affected
                ]
            )

        if not affected or incoming(state) != incoming(restore):
            raise InvalidPatch("撤销的关联与原保存点不匹配。")
        original = {n["id"]: n for n in restore["nodes"]}
    for key in affected - removed:
        target = nodes[key]
        if any(
            job.get("node") == key
            and (
                job.get("status") in ("queued", "running")
                or job.get("status") == "blocked"
                and job.get("waiting")
            )
            for job in before.get("jobs", [])
        ):
            raise InvalidPatch("目标仍有排队或执行中的作业。")
        if restore is not None:
            if project_bindings.version(target) + 1 != project_bindings.version(
                old[key]
            ):
                raise InvalidPatch("撤销必须恢复上一次输入。")
            project_bindings.verify_restore(original[key], target)
        elif (
            project_bindings.version(target) != project_bindings.version(old[key]) + 1
            or target.get("status") not in ("待复核", "待补输入")
            or target.get("value") != ""
            or target.get("vtRun")
            or target.get("exampleValue")
        ):
            raise InvalidPatch("绑定和下游输入失效标记必须同时保存。")
    ids: set[str] = set()
    ports: set[tuple[str, str]] = set()
    geometry: dict[str, str] = {}
    for (kind, a, b), edge in right.items():
        if a == b or a not in nodes or b not in nodes:
            raise InvalidPatch("关联端点不存在或连接了自身。")
        if "id" in edge:
            identity = edge["id"]
            if not isinstance(identity, str) or not identity.strip() or identity in ids:
                raise InvalidPatch("关联 ID 无效或重复。")
            ids.add(identity)
        if kind == "reference":
            continue
        inputs.add(b, a)
        if "input" in edge or "unit" in edge or "dataType" in edge:
            if (restore is None or b not in affected) and _canonical(
                edge
            ) != _canonical(left.get((kind, a, b))):
                project_bindings.verify(
                    before, edge, old.get(a, nodes[a]), old.get(b, nodes[b])
                )
            port = edge.get("input")
            if not isinstance(port, str) or (
                (b, port) in ports and port not in {"metric", "evidence"}
            ):
                raise InvalidPatch("同一输入口不能绑定多个来源。")
            ports.add((b, port))
            if port == "geometry":
                if b in geometry:
                    raise InvalidPatch("同一几何输入不能绑定多个来源。")
                geometry[b] = a
                if (
                    b in affected
                    and nodes[b].get("type") == "analysis"
                    and nodes[b].get("input") != a
                ):
                    raise InvalidPatch("几何绑定与目标输入不一致。")
        elif edge.get("label") == "几何输入":
            if b in geometry:
                raise InvalidPatch("同一几何输入不能绑定多个来源。")
            geometry[b] = a
            if (
                _canonical(edge) != _canonical(left.get((kind, a, b)))
                and (restore is None or b not in affected)
                and (
                    nodes[a].get("type") not in ("part", "assembly")
                    or nodes[b].get("type") != "analysis"
                    or nodes[b].get("input") != a
                    or b in old
                    and not old[b].get("standalone")
                )
            ):
                raise InvalidPatch("几何输入须声明受支持的数据端口。")
        elif _canonical(edge) != _canonical(left.get((kind, a, b))) and (
            restore is None or b not in affected
        ):
            raise InvalidPatch("新增数据连接须声明受支持的数据端口。")
    for key in old.keys() & nodes.keys():
        node = nodes[key]
        if restore is not None and key in affected:
            continue
        if (
            node.get("input") == ""
            and "geometry" in node.get("flowMissing", [])
            and key not in geometry
            and key in detached
        ):
            continue
        if key in detached and key not in geometry:
            raise InvalidPatch("断开几何输入须清空绑定并标记待补输入。")
        if node.get("input") != old[key].get("input") and (
            not node.get("input") or geometry.get(key) != node["input"]
        ):
            raise InvalidPatch("几何输入与绑定必须同时修改。")
    try:
        ownership.prepare()
        inputs.prepare()
    except CycleError as exc:
        raise InvalidPatch("归属或输入依赖形成循环。") from exc


def apply(state: Data, tx: ObjectTransaction, restore: Data | None) -> Data:
    nodes = {n["id"]: n for n in state["nodes"]}
    removed = set(tx.remove)
    if not removed <= nodes.keys() or not set(tx.unset) <= state.keys():
        raise InvalidPatch("要删除的节点或字段不存在。")
    for key in removed:
        del nodes[key]
    nodes.update(tx.upserts)
    if not nodes or tx.order is not None and set(tx.order) != nodes.keys():
        raise InvalidPatch("节点顺序与提交后的对象列表不一致。")
    result = {**state, **tx.fields, "nodes": [nodes[k] for k in tx.order or nodes]}
    for field in tx.unset:
        del result[field]
    try:
        _validate(state, result, removed, restore)
    except (TypeError, KeyError, AttributeError, IndexError) as exc:
        raise InvalidPatch("节点或关联字段无效。") from exc
    return result


def check_base(
    system: str,
    revision: int,
    tx: ObjectTransaction,
    old: Data,
    current: Data,
    modified: set[str],
    restore: Data | None,
) -> None:
    """仅在原图未重排、字段及依赖未被其他窗口改动时合并独立编辑。"""
    prior = {n["id"]: n for n in old.get("nodes", [])}
    nodes = {n["id"]: n for n in current.get("nodes", [])}
    keys = tx.upserts.keys() | set(tx.remove)
    changed = tx.fields.keys() | set(tx.unset)
    if (
        list(prior) != list(nodes)
        or any(
            any(prior[k].get(f) != nodes[k].get(f) for f in ("type", "parent", "input"))
            for k in nodes
        )
        or any(
            (k in old) != (k in current)
            or _canonical(old.get(k)) != _canonical(current.get(k))
            for k in changed | {"edges"}
        )
    ):
        raise ObjectConflict(revision, system, keys)
    # 文档、版本、工况等聚合副本与节点一起变化时，不在未知快照上拼接。
    if changed - {
        "edges",
        "graph",
        "selected",
        "active",
        "tabs",
        "fold",
        "activeCase",
        "treeTab",
    } and _canonical(old) != _canonical(current):
        raise ObjectConflict(revision, system, keys)
    candidate = apply(old, tx, restore)
    relations, moves = changes(system, old, candidate)
    for edge in relations:
        keys.update((edge["source_id"], edge["target_id"]))
    keys.update(move["object_id"] for move in moves)
    for node in tx.upserts.values():
        for field in ("parent", "input", "meshCaseOf", "meshStrategyOf", "forAnalysis"):
            ref = node.get(field)
            if ref:
                keys.add(ref)
    conflicts = {
        k
        for k in keys
        if k in modified or _canonical(prior.get(k)) != _canonical(nodes.get(k))
    }
    if conflicts:
        raise ObjectConflict(revision, system, conflicts)
