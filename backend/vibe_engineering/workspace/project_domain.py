"""工作台已提交的业务状态差异。仅记录标识和摘要，不推断真实求解、授权或文件有效性。"""

import re
from collections.abc import Iterator
from hashlib import sha256
from typing import Any

from .project_state import _canonical

type Data = dict[str, Any]


def _row(value: object) -> Data:
    return value if isinstance(value, dict) else {}


def _key(value: object) -> str:
    return value if isinstance(value, str) and value.strip() else ""


def _index(rows: object, field: str = "id") -> dict[str, Data]:
    # 旧工程的可选集合不受节点约束。缺失或重复的标识无法用来判定变更。
    result: dict[str, Data] = {}
    if isinstance(rows, list):
        for item in rows:
            row = _row(item)
            key = _key(row.get(field))
            if key:
                result[key] = row if key not in result else {}
    return result


def _event(kind: str, system: str, ident: str, ref: object, **fields: str) -> Data:
    return {
        "kind": kind,
        "system_id": system,
        "object_id": ident,
        "reference_sha256": sha256(_canonical([kind, system, ident, ref])).hexdigest(),
        **fields,
    }


def _promoted(system: str, ident: str, old: Data, new: Data) -> Iterator[Data]:
    previous, current = _row(old.get("entries")), _row(new.get("entries"))
    if not previous:
        return
    for rev in sorted(current.keys() - previous.keys()):
        entry = _row(current[rev])
        records = entry.get("records")
        if (
            not re.fullmatch(r"[VR][0-9]{1,12}", rev)
            or entry.get("trial")
            or not isinstance(records, list)
            or len(records) != 1
        ):
            continue
        record = _row(records[0])
        origin, source = _key(record.get("origin")), _key(record.get("source"))
        snap = _key(record.get("id"))
        trial = _row(current.get(origin))
        if (
            not snap
            or not source
            or record.get("rev") != rev
            or entry.get("source") != source
            or not re.fullmatch(r"[VR][0-9]{1,12}-T[0-9]{1,12}", origin)
            or not trial.get("trial")
            or _index(trial.get("records")).get(source, {}).get("rev") != origin
        ):
            continue
        yield _event(
            "design.promoted",
            system,
            ident,
            [source, snap],
            from_revision=origin,
            to_revision=rev,
        )


def _positions(node: Data, part: Data) -> dict[str, tuple[str, str]]:
    positions = node.get(
        "assemblyPositions", [{"number": "01", "rev": part.get("adopted")}]
    )
    if not isinstance(positions, list):
        return {}
    result = {}
    for i, item in enumerate(positions, 1):
        pos = _row(item)
        rev, num = _key(pos.get("rev")), str(i).zfill(2)
        entry = _row(_row(part.get("entries")).get(rev))
        records = entry.get("records")
        if (
            not re.fullmatch(r"[VR][0-9]{1,12}", rev)
            or pos.get("number") != num
            or entry.get("trial")
            or not isinstance(records, list)
            or len(records) != 1
            or (i == 1 and part.get("adopted") != rev)
        ):
            return {}
        record = _row(records[0])
        snap = _key(record.get("id"))
        if (
            not snap
            or record.get("rev") != rev
            or (
                "assemblyPositions" in node
                and (pos.get("parent") != node.get("parent") or pos.get("snap") != snap)
            )
        ):
            return {}
        result[num] = (rev, snap)
    return result


def _adopted(
    system: str,
    ident: str,
    left: dict[str, Data],
    right: dict[str, Data],
    old: Data,
    new: Data,
) -> Iterator[Data]:
    prior, current = left[ident], right[ident]
    parent = _key(current.get("parent"))
    before, after = left.get(parent, {}), right.get(parent, {})
    if (
        not parent
        or prior.get("parent") != parent
        or before.get("type") != "assembly"
        or after.get("type") != "assembly"
        or not _key(after.get("rev"))
        or before.get("rev") == after.get("rev")
    ):
        return
    previous = _positions(prior, old)
    for number, (rev, snap) in _positions(current, new).items():
        if number in previous and previous[number][0] != rev:
            yield _event(
                "assembly.adopted",
                system,
                ident,
                [parent, number, snap],
                from_revision=previous[number][0],
                to_revision=rev,
                position=number,
            )


def _external(
    system: str, ident: str, old: Data, new: Data, project_id: str | None
) -> Iterator[Data]:
    anchors = _index(old.get("externalSubmissions"), "request_id")
    current = _index(new.get("externalSubmissions"), "request_id")
    for key, anchor in current.items():
        prior = anchors.get(key)
        if not prior or not project_id:
            continue
        scope = _row(anchor.get("scope"))
        history, decisions = prior.get("decisions", []), anchor.get("decisions")
        if (
            not isinstance(history, list)
            or not isinstance(decisions, list)
            or len(decisions) <= len(history)
            or decisions[: len(history)] != history
            or prior.get("scope") != scope
            or scope.get("project_id") != project_id
            or scope.get("system_id") != system
            or scope.get("analysis_id") != ident
        ):
            continue
        for decision in decisions[len(history) :]:
            proof = _row(_row(decision).get("proof"))
            ref = current.get(_key(proof.get("request_id")), {})
            reviewed = _row(decision).get("reviewed")
            if (
                ref.get("scope") != scope
                or proof.get("scope") != scope
                or not isinstance(reviewed, list)
                or proof.get("run_id") not in reviewed
                or not _key(_row(decision).get("reason"))
                or not all(
                    _key(proof.get(k)) and ref.get(k) == proof[k]
                    for k in ("job_id", "run_id", "ticket_id")
                )
                or not _key(proof.get("extraction_id"))
            ):
                continue
            yield _event(
                "result.accepted",
                system,
                ident,
                [proof["run_id"], proof["extraction_id"]],
                origin="external",
            )


def changes(
    system: str, before: object, after: object, project_id: str | None
) -> Iterator[Data]:
    """只比较同系统连续存在的两份状态。首存、导入新系统和删除均不补记业务操作。"""
    old, new = _row(before), _row(after)
    if not old or not new:
        return
    left, right = _index(old.get("nodes")), _index(new.get("nodes"))
    a = _row(_row(old.get("vt")).get("parts"))
    b = _row(_row(new.get("vt")).get("parts"))
    docs = _row(_row(new.get("lib")).get("docs"))
    for ident, node in sorted(right.items()):
        kind = node.get("type")
        if kind == "doc" and ident not in left:
            doc = _row(docs.get(ident))
            evidence = _row(doc.get("evidence"))
            source = _key(_row(evidence.get("document")).get("id"))
            if (
                doc.get("locked") is True
                and doc.get("kind") == "md"
                and _key(doc.get("at"))
                and doc["at"] == evidence.get("lockedAt")
                and evidence.get("system") == system
                and left.get(source, {}).get("type") == "doc"
                and _key(doc.get("body"))
            ):
                yield _event(
                    "report.locked", system, ident, [source, ident], source_id=source
                )
        elif kind == "part" and left.get(ident, {}).get("type") == kind:
            previous, current = _row(a.get(ident)), _row(b.get(ident))
            yield from _promoted(system, ident, previous, current)
            yield from _adopted(system, ident, left, right, previous, current)
        elif kind == "analysis" and left.get(ident, {}).get("type") == kind:
            yield from _external(system, ident, left[ident], node, project_id)
    previous_runs = _index(old.get("runs"))
    for key, run in sorted(_index(new.get("runs")).items()):
        ident = _key(run.get("node"))
        prior = previous_runs.get(key)
        if (
            run.get("accepted") is True
            and right.get(ident, {}).get("type") == "analysis"
            and not any(run.get(k) for k in ("trial", "frozen", "sourceRun"))
            and (
                run.get("source") == "demo"
                or run.get("demo") is True
                and prior is not None
            )
            and (
                prior is None
                or prior.get("node") == ident
                and prior.get("accepted") is False
            )
        ):
            yield _event("result.accepted", system, ident, key, origin="demo")
