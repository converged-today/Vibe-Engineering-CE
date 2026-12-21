"""按系统和节点 ID 追踪业务内容。对象版本、设计 V/T 和工程修订各自独立。"""

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, replace
from hashlib import sha256
from typing import Any, NamedTuple, Self

from vibe_engineering.workspace import project_transactions
from vibe_engineering.workspace.project_state import (
    Conflict,
    InvalidPatch,
    ObjectConflict,
    SessionPatch,
    _canonical,
    decode,
)

# 图树表的选择、折叠、相机、标签页和缓存不进入对象指纹。
_UI = {
    "selected",
    "active",
    "view",
    "fold",
    "expanded",
    "collapsed",
    "position",
    "pos",
    "camera",
    "tabs",
    "vtLook",
    "vtPin",
    "editing",
    "hover",
    "focused",
}
# trials.js 的 project() 会按当前查看的 V/T 将 CAD 和分析投影到活动节点。
_CAD = {
    "rev",
    "vtSnap",
    "scDraft",
    "scDirty",
    "emptySC",
    "modelRef",
    "rib",
    "mass",
    "scDemo",
}
_ANALYSIS = {
    "rev",
    "vtSnap",
    "inputVersion",
    "mappingIssue",
    "solver",
    "status",
    "value",
    "mesh",
    "vtCaeKey",
    "vtRun",
    "vtSource",
}
_ENTRY = {"key", "base", "trial", "name", "source", "parent", "records"}
_EXTERNAL = {"externalMesh", "externalBinding", "solver"}


def _row(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _external_inputs(
    node: dict[str, Any], part: dict[str, Any], entries: dict[str, Any]
) -> dict[str, Any] | None:
    # trials.js 的活动方案只认节点，非活动方案只认对应版本的缓存。
    # 焦点、结果和旧副本中的 externalSubmissions 都不属于方案输入。
    active = part.get("active") or node.get("rev")
    if not isinstance(active, str) or active not in entries:
        return None
    inputs: dict[str, Any] = {}
    schema = node.get("externalCaseSchema")
    upgraded = type(schema) is int and schema == 1
    for rev, entry in entries.items():
        saved = _row(_row(entry).get("states"))
        analysis = node if rev == active else _row(saved.get(node["id"]))
        configured = "externalMesh" in analysis or "externalBinding" in analysis
        cases = analysis.get("cases")
        conditions = []
        for i, case in enumerate(cases if isinstance(cases, list) else []):
            item = _row(case)
            if item.get("historic") or (i and item.get("externalCase") is not True):
                continue
            if item.get("externalCase") is True:
                upgraded = True
                configured = True
            elif "externalMesh" in item or "externalBinding" in item:
                configured = True
            conditions.append(
                {
                    k: v
                    for k, v in item.items()
                    if k in _EXTERNAL or k in {"id", "name", "externalCase"}
                }
            )
        # 未配置的空视图不因缺省求解器或一次 remember() 增加版本。
        if configured:
            inputs[rev] = {k: v for k, v in analysis.items() if k in _EXTERNAL}
            inputs[rev]["cases"] = conditions
    # 旧单工况记录必须仍能按原摘要回读。首次主动采用新格式才切换算法。
    return inputs if upgraded else None


def _fingerprint(state: dict[str, Any], node: dict[str, Any]) -> str:
    key, kind = node["id"], node.get("type")
    source = {k: v for k, v in node.items() if k not in _UI}
    fields: dict[str, Any] = {"node": source}
    lib = _row(state.get("lib"))
    if kind == "req":
        fields["requirement"] = _row(lib.get("req")).get(key)
    if kind == "doc":
        doc = _row(_row(lib.get("docs")).get(key))
        fields["document"] = {
            k: v for k, v in doc.items() if k not in {"editing", "draft"}
        }
    parts = _row(_row(state.get("vt")).get("parts"))
    owner = key if kind == "part" else node.get("input") or node.get("parent")
    part = _row(parts.get(owner)) if isinstance(owner, str) else {}
    entries = _row(part.get("entries"))
    if entries and kind == "part":
        for field in _CAD:
            source.pop(field, None)
        fields["adopted"] = part.get("adopted")
        fields["designs"] = {
            ident: {k: v for k, v in _row(entry).items() if k in _ENTRY}
            for ident, entry in entries.items()
        }
    if entries and kind == "analysis":
        for field in _ANALYSIS:
            source.pop(field, None)
        inputs = _external_inputs(node, part, entries)
        if inputs is not None:
            for field in ("externalMesh", "externalBinding", "cases"):
                source.pop(field, None)
            fields["externalInputs"] = inputs
        elif isinstance(source.get("cases"), list):
            source["cases"] = [
                {k: v for k, v in _row(case).items() if k not in {"rev", "value"}}
                for case in source["cases"]
            ]
    return sha256(_canonical(fields)).hexdigest()


def _nodes(system: object) -> dict[str, str]:
    state = _row(system)
    fingerprints = {n["id"]: _fingerprint(state, n) for n in state.get("nodes", [])}
    # 旧边没有版本化端口，保持其历史指纹。普通关联和画布位置不改变输入。
    bindings: dict[str, list[dict[str, Any]]] = {}
    edges = state.get("edges")
    for edge in edges if isinstance(edges, list) else []:
        if (
            isinstance(edge, dict)
            and edge.get("kind") == "data"
            and "targetVersion" in edge
            and isinstance(edge.get("b"), str)
            and edge["b"] in fingerprints
        ):
            bindings.setdefault(edge["b"], []).append(
                {k: v for k, v in edge.items() if k != "label"}
            )
    for key, values in bindings.items():
        fingerprints[key] = sha256(
            _canonical([fingerprints[key], sorted(values, key=_canonical)])
        ).hexdigest()
    return fingerprints


class ObjectDelta(NamedTuple):
    system: str
    previous: dict[str, str]
    current: dict[str, str]


def prepare_objects(
    previous: dict[str, Any],
    current: dict[str, Any],
    systems: list[str],
    *,
    initial: bool,
    patch: bool,
) -> list[ObjectDelta]:
    # 旧库首次新保存按本次可证实的节点建立基线，未触及的系统沿用原件。
    keys = sorted(previous.keys() | current.keys()) if initial else systems
    return [
        ObjectDelta(
            key,
            _nodes(previous.get(key)),
            _nodes(current.get(key, previous.get(key) if patch else None)),
        )
        for key in keys
    ]


class Version(NamedTuple):
    system: str
    key: str
    version: int
    revision: int
    change: str
    sha256: str | None

    def digest(self, project_id: str) -> bytes:
        return sha256(_canonical([project_id, *self])).digest()

    @classmethod
    def verified(
        cls, project_id: str, row: tuple[str, str, int, int, str, str | None, bytes]
    ) -> Self:
        value = cls(*row[:-1])
        if value.digest(project_id) != row[-1]:
            raise OSError("对象版本登记损坏")
        return value


@dataclass(frozen=True)
class ObjectIndex:
    db: sqlite3.Connection
    project_id: str

    def start(self) -> int | None:
        if not any(
            row[1] == "object_start"
            for row in self.db.execute("PRAGMA table_info(project)")
        ):
            return None
        revision = self.db.execute("SELECT object_start FROM project").fetchone()[0]
        first = self.db.execute("SELECT min(revision) FROM object_version").fetchone()[
            0
        ]
        if type(revision) is not int or revision <= 0 or revision != first:
            raise OSError("对象索引起点损坏")
        return revision

    def at(
        self, system: str, revision: int, expected: dict[str, str]
    ) -> dict[str, Version]:
        rows = self.db.execute(
            "SELECT v.* FROM object_version v JOIN ("
            "SELECT object_id, max(version) AS last FROM object_version "
            "WHERE system_id=? AND revision<=? GROUP BY object_id"
            ") AS latest ON latest.object_id=v.object_id AND latest.last=v.version "
            "WHERE v.system_id=?",
            (system, revision, system),
        )
        versions = {row[1]: Version.verified(self.project_id, row) for row in rows}
        if {
            k: v.sha256 for k, v in versions.items() if v.change != "deleted"
        } != expected:
            raise OSError("对象索引与保存点不符")
        return versions

    def append(
        self, revision: int, deltas: list[ObjectDelta]
    ) -> list[dict[str, object]]:
        initial = self.start() is None
        if initial:
            self.db.execute("ALTER TABLE project ADD COLUMN object_start INTEGER")
            self.db.execute("UPDATE project SET object_start=?", (revision,))
            self.db.execute(
                "CREATE TABLE object_version("
                "system_id TEXT NOT NULL, object_id TEXT NOT NULL, version INTEGER NOT NULL, "
                "revision INTEGER NOT NULL, change TEXT NOT NULL, sha256 TEXT, digest BLOB NOT NULL, "
                "PRIMARY KEY(system_id,object_id,version), UNIQUE(system_id,object_id,revision)) STRICT"
            )
            self.db.execute("CREATE INDEX object_revision ON object_version(revision)")
        changes: list[dict[str, object]] = []
        for system, before, after in deltas:
            previous = {} if initial else self.at(system, revision - 1, before)
            if not initial and before == after:
                continue
            for key in sorted(before.keys() | after.keys()):
                if key not in after:
                    change = "deleted"
                elif key not in before:
                    change = "created"
                elif before[key] != after[key]:
                    change = "updated"
                elif initial:
                    change = "baseline"
                else:
                    continue
                number = previous[key].version + 1 if key in previous else 1
                item = Version(system, key, number, revision, change, after.get(key))
                self.db.execute(
                    "INSERT INTO object_version VALUES(?,?,?,?,?,?,?)",
                    (*item, item.digest(self.project_id)),
                )
                changes.append(
                    {
                        "system_id": system,
                        "object_id": key,
                        "version": number,
                        "change": change,
                    }
                )
            self.at(system, revision, after)
        return changes

    def history(
        self, system: str, key: str, after: int, limit: int
    ) -> tuple[int, list[dict[str, object]]]:
        if self.start() is None:
            return 0, []
        end = self.db.execute(
            "SELECT coalesce(max(version),0) FROM object_version "
            "WHERE system_id=? AND object_id=?",
            (system, key),
        ).fetchone()[0]
        if after >= end:
            return end, []
        rows = self.db.execute(
            "SELECT * FROM object_version WHERE system_id=? AND object_id=? AND version>? "
            "ORDER BY version LIMIT ?",
            (system, key, after, min(limit, end - after)),
        )
        results: list[dict[str, object]] = []
        for row in rows:
            item = Version.verified(self.project_id, row)
            if item.version != after + len(results) + 1:
                raise OSError("对象版本不连续")
            results.append(
                {
                    "revision": item.revision,
                    "version": item.version,
                    "change": item.change,
                    "sha256": item.sha256,
                }
            )
        if len(results) != min(limit, end - after):
            raise OSError("对象版本缺失")
        return end, results

    def restore_point(
        self, system: str, key: str, base: int, digest: str
    ) -> int | None:
        # 连续撤销时，最近一次操作本身可能就是撤销。按原对象摘要回查。
        row = self.db.execute(
            "SELECT * FROM object_version WHERE system_id=? AND object_id=? "
            "AND revision<? AND sha256=? ORDER BY version DESC LIMIT 1",
            (system, key, base, digest),
        ).fetchone()
        return Version.verified(self.project_id, row).revision if row else None


def resolve_nodes(
    patch: SessionPatch,
    revision: int,
    head: bytes | None,
    read: Callable[[int], bytes] | None = None,
    index: ObjectIndex | None = None,
) -> SessionPatch:
    """以最新系统为底稿替换已核对的节点。保留未触及的顺序、内容和界面状态。"""
    if not patch.objects and not patch.transactions:
        return patch
    if patch.expected > revision or head is None:
        raise Conflict(revision)
    current = _row(decode(head))
    states = current["states"]
    owners = {row[0]: row[1] for row in current["systems"]}
    expanded = patch.states.copy()
    bases = patch.bases.copy()
    # 同一基版只读取一次，校验完成前不修改工作台或原始增量请求。
    checks: dict[int, dict[str, dict[str, Any]]] = {}
    indexed = index is not None and index.start() is not None
    for base in {tx.base for tx in patch.transactions.values()}:
        old = current
        if base != revision:
            if read is None:
                raise Conflict(revision)
            old = _row(decode(read(base)))
        old_owners = {row[0]: row[1] for row in old["systems"]}
        for system, tx in patch.transactions.items():
            if tx.base != base:
                continue
            state = states.get(system)
            prior = old["states"].get(system)
            if not state or not prior or owners.get(system) != old_owners.get(system):
                if base != revision:
                    raise ObjectConflict(
                        revision, system, set(tx.upserts) | set(tx.remove)
                    )
                raise InvalidPatch
            restore = None
            undo = project_transactions.undo_target(prior, tx)
            if undo is not None:
                # 恢复旧输入须能回读被撤销的编辑之前的原件，不能仅凭客户端降版。
                if index is None or not indexed or read is None:
                    raise InvalidPatch("无法核验要撤销的输入版本。")
                point = index.at(system, base, _nodes(prior)).get(undo)
                if not point or base <= 1:
                    raise InvalidPatch("缺少撤销前的原始保存点。")
                wanted = _nodes({**prior, **tx.fields, "nodes": [tx.upserts[undo]]})[
                    undo
                ]
                previous = index.restore_point(system, undo, base, wanted)
                source = _row(decode(read(previous or max(1, point.revision - 1))))
                restore = source["states"].get(system)
                if not restore or {row[0]: row[1] for row in source["systems"]}.get(
                    system
                ) != owners.get(system):
                    raise InvalidPatch("没有可恢复的原工况。")
            if base != revision:
                old_fingerprints = _nodes(prior)
                now = _nodes(state)
                modified = {
                    k for k in old_fingerprints if old_fingerprints[k] != now.get(k)
                }
                if indexed and index is not None:
                    modified.update(
                        k
                        for k, v in index.at(system, revision, now).items()
                        if v.revision > base and v.change != "baseline"
                    )
                project_transactions.check_base(
                    system, revision, tx, prior, state, modified, restore
                )
            expanded[system] = project_transactions.apply(state, tx, restore)
            bases[system] = revision
    for system, updates in patch.objects.items():
        state = states.get(system, {})
        nodes = state.get("nodes", [])
        existing = {node["id"]: node for node in nodes}
        versions = {}
        if (
            indexed
            and index is not None
            and any(u.base < revision for u in updates.values())
        ):
            versions = index.at(system, revision, _nodes(state))
        for key, update in updates.items():
            node = existing.get(key)
            if node is None:
                if update.base < revision:
                    raise Conflict(revision)
                raise InvalidPatch
            if update.base < revision:
                # 删除再创建和改后撤回仍属于新的对象版本。旧库首次登记的
                # baseline 只说明索引从此开始，不能推断此前的升版记录。
                latest = versions.get(key)
                if (
                    latest
                    and latest.revision > update.base
                    and latest.change != "baseline"
                ):
                    raise Conflict(revision)
                checks.setdefault(update.base, {}).setdefault(system, {})[key] = node
            fixed = {"id", "type", "parent", "input"}
            if _canonical({k: node[k] for k in fixed if k in node}) != _canonical(
                {k: update.node[k] for k in fixed if k in update.node}
            ):
                raise InvalidPatch
        expanded[system] = {
            **state,
            "nodes": [
                updates[n["id"]].node if n["id"] in updates else n for n in nodes
            ],
        }
        bases[system] = revision
    for base, systems in checks.items():
        if read is None:
            raise Conflict(revision)
        old = _row(decode(read(base)))
        old_owners = {row[0]: row[1] for row in old["systems"]}
        for system, targets in systems.items():
            if owners.get(system) != old_owners.get(system):
                raise Conflict(revision)
            prior = old["states"].get(system, {})
            original = {n["id"]: n for n in prior.get("nodes", [])}
            for key, node in targets.items():
                before = original.get(key)
                if (
                    before is None
                    or _canonical(before) != _canonical(node)
                    or _fingerprint(prior, before) != _fingerprint(states[system], node)
                ):
                    raise Conflict(revision)
    # 保留原始规范化请求摘要。合并结果取决于当前头部，不能用来识别重送。
    return replace(patch, states=expanded, bases=bases, objects={}, transactions={})


def describe(
    system_id: str, revision: int, body: bytes | None, index: ObjectIndex | None
) -> dict[str, object]:
    state = _row(decode(body)) if body else {}
    system = _row(_row(state.get("states")).get(system_id))
    fingerprints = _nodes(system)
    start = index.start() if index else None
    indexed = start is not None and revision >= start
    versions = index.at(system_id, revision, fingerprints) if index and indexed else {}
    objects = []
    for node in system.get("nodes", []):
        key = node["id"]
        version = versions.get(key)
        objects.append(
            {
                "object_id": key,
                **{
                    k: node[k] if isinstance(node.get(k), str) else None
                    for k in ("name", "type", "parent", "rev")
                },
                "sha256": fingerprints[key],
                "version": version.version if version else None,
                "changed_revision": version.revision if version else None,
            }
        )
    return {
        "project_id": index.project_id if index else None,
        "revision": revision,
        "system_id": system_id,
        "indexed": indexed,
        "objects": objects,
    }
