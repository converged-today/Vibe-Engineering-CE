"""以派发前的已提交保存点还原 external-analysis.js、step-cases.js 的请求范围。"""

import json
import math
import re
from bisect import bisect_right
from collections.abc import Iterator
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
from typing import Any

from vibe_engineering.solver.job_catalog import Registration, timestamp
from vibe_engineering.solver.model_batches import Scope

from .project import Checkpoint, ProjectStore
from .project_state import decode

type Row = dict[str, Any]
_CONDITIONS = {
    "support",
    "connectors",
    "joint",
    "statics",
    "contact",
    "assembly",
    "friction",
    "spatial",
    "multifriction",
    "gap",
    "clamp",
}
_REQUEST = re.compile(r"(inp|step)\.([a-f0-9-]{36})\.([a-f0-9]{64})")
_DIGEST = re.compile("[a-f0-9]{64}")


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _settings(value: object) -> str:
    # JS 对象按 UTF-16 键排序，数组按原顺序；小数的指数切换点和 Python 不同。
    if isinstance(value, dict):

        def order(k: str) -> tuple[int, bytes]:
            if re.fullmatch(r"0|[1-9][0-9]{0,9}", k) and int(k) < 2**32 - 1:
                return int(k), b""
            return 2**32, k.encode("utf-16-be")

        return (
            "{"
            + ",".join(
                _json(k) + ":" + _settings(value[k]) for k in sorted(value, key=order)
            )
            + "}"
        )
    if isinstance(value, list):
        return "[" + ",".join(map(_settings, value)) + "]"
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("非有限数值")
        if not value:
            return "0"
        if 1e-6 <= abs(value) < 1e21:
            return format(Decimal(repr(value)), "f").removesuffix(".0")
        return repr(value).replace("e-0", "e-")
    return _json(value)


def _row(v: object) -> Row:
    return v if isinstance(v, dict) else {}


def _text(v: object) -> bool:
    return isinstance(v, str) and 0 < len(v) <= 1024 and bool(v.strip())


def _inp(
    node: Row, nodes: dict[str, Row], project: str, system: str, t: Row, nonce: str
) -> Row | None:
    records = node.get("externalSubmissions")
    if (
        node.get("type") != "analysis"
        or node.get("standalone")
        or node.get("counterpart")
        or not isinstance(records, list)
    ):
        return None
    matches = [_row(r) for r in records if _row(r).get("request_id") == t["request_id"]]
    if len(matches) != 1:
        return None
    record = matches[0]
    try:
        saved = Scope.model_validate(record.get("scope"))
    except ValueError:
        return None
    if saved.request(nonce) != t["request_id"]:
        return None
    scope = saved.model_dump()
    kind = {"静力分析": "static", "模态分析": "frequency"}.get(str(node.get("kind")))
    cases = node.get("cases") or [{"id": "default"}]
    if not isinstance(cases, list):
        return None
    part = nodes.get(scope["object_id"], {})
    selected = [i for i, c in enumerate(cases) if _row(c).get("id") == scope["case_id"]]
    if (
        not isinstance(scope.get("snapshot_id"), str)
        or scope["project_id"] != project
        or scope["system_id"] != system
        or scope["analysis_id"] != node["id"]
        or scope["analysis"] != kind
        or node.get("input") != scope["object_id"]
        or node.get("parent") != scope["object_id"]
        or part.get("type") not in ("part", "assembly")
        or part.get("standalone")
        or any(
            x.get("rev") != scope["revision"]
            or (x.get("vtSnap") or "") != scope["snapshot_id"]
            for x in (part, node)
        )
        or len(selected) != 1
        or _row(cases[selected[0]]).get("historic")
        or (selected[0] and not _row(cases[selected[0]]).get("externalCase"))
        or not _DIGEST.fullmatch(scope["source_sha256"])
        or any(
            t.get(k) != scope[k]
            for k in ("model_id", "analysis", "normalized_sha256", "input_sha256")
        )
        or any(
            record.get(k) is not None and record[k] != t.get(k)
            for k in ("job_id", "ticket_id", "run_id")
        )
    ):
        return None
    return {
        "object_id": scope["object_id"],
        "case_id": scope["case_id"],
        "revision": scope["revision"],
        "snapshot_id": scope["snapshot_id"],
    }


def _step(
    node: Row,
    state: Row,
    workspace: str,
    project: str,
    system: str,
    job: Registration,
    nonce: str,
) -> Row | None:
    record = _row(node.get("stepMesh"))
    versions = record.get("versions")
    index = record.get("selected")
    if (
        node.get("type") != "part"
        or not isinstance(versions, list)
        or type(index) is not int
        or not 0 <= index < len(versions)
    ):
        return None
    v = _row(versions[index])
    t = job.ticket
    kind = t.get("analysis") if job.source == "inp" else job.source
    if job.source in ("r05", "inp") and kind != "frequency":
        return None
    mesh_id = v.get("mesh_id")
    mesh = _row(v.get("mesh")).get("blob_sha256")
    step = _row(record.get("source")).get("blob_sha256")
    topology = _row(v.get("topology")).get("blob_sha256")
    if not all(
        isinstance(x, str) and _DIGEST.fullmatch(x)
        for x in (step, mesh, mesh_id, topology)
    ):
        return None
    if kind != "frequency" and t.get("mesh_id") != mesh_id:
        return None
    scope: Row = {"workspace": workspace, "project": project, "system": system}
    if "projectId" in state:
        scope["projectId"] = state["projectId"]
    scope.update(node=node["id"], rev=node.get("rev"))
    if "vtSnap" in node:
        scope["snap"] = node["vtSnap"]
    scope.update(
        caseId=node.get("meshCaseId") or node["id"],
        strategyId=node.get("meshStrategyId") or node["id"],
        index=index,
        step=step,
        meshId=mesh_id,
        mesh=mesh,
        topology=topology,
    )
    if not all(_text(scope[k]) for k in ("node", "rev", "caseId", "strategyId")):
        return None
    settings = _settings({k: v[k] for k in _CONDITIONS if k in v})
    evidence = [
        scope,
        kind,
        settings,
        t["model_id"],
        t["input_sha256"],
        t["normalized_sha256" if kind == "frequency" else "candidate_sha256"],
        nonce,
    ]
    actual = "step." + nonce + "." + sha256(_json(evidence).encode()).hexdigest()
    if actual != t["request_id"]:
        return None
    return {
        "case_id": scope["caseId"],
        "strategy_id": scope["strategyId"],
        "revision": scope["rev"],
        "snapshot_id": scope.get("snap") or "",
        "mesh_id": mesh_id,
    }


def origin(
    snapshot: Row, workspace: str, project: str, job: Registration
) -> Row | None:
    match = _REQUEST.fullmatch(job.ticket["request_id"])
    if not match or job.source == "r05":
        return None
    kind, nonce, _ = match.groups()
    if kind == "inp" and job.source != "inp":
        return None
    found = []
    for system, catalog, *_ in snapshot["systems"]:
        state = _row(snapshot["states"].get(system))
        nodes = {node["id"]: node for node in state.get("nodes", [])}
        for node in nodes.values():
            data = (
                _inp(node, nodes, project, system, job.ticket, nonce)
                if kind == "inp"
                else _step(node, state, workspace, project, system, job, nonce)
            )
            if data:
                found.append(
                    {
                        "catalog": catalog,
                        "system": system,
                        "node": node["id"],
                        **data,
                    }
                )
    return found[0] if len(found) == 1 else None


def associate(
    store: ProjectStore, workspace: str, project: str, jobs: list[Registration]
) -> Iterator[tuple[Registration, Row | None]]:
    # 按提交时间定位派发前最近保存点，其后新登记、换版、删件不能反向改变来源。
    # 不扫描所有历史快照内容，不持有数据库事务进行 JSON 解析或工况摘要运算。
    points: list[tuple[datetime, int]] = []
    if any(_REQUEST.fullmatch(j.ticket["request_id"]) for j in jobs):
        with store._open(expected_id=project) as current:
            for row in current.db.execute(current._select):
                point = Checkpoint.verified(row, project, current.db)
                points.append((timestamp(point.created_at), point.revision))
        points.sort()
    previous = 0
    snapshot: Row = {}
    for job in sorted(
        jobs, key=lambda j: timestamp(j.ticket["submitted_at"]), reverse=True
    ):
        evidence = None
        if _REQUEST.fullmatch(job.ticket["request_id"]):
            i = bisect_right(points, (timestamp(job.ticket["submitted_at"]), 2**63))
            if i:
                revision = points[i - 1][1]
                if previous != revision:
                    _, body = store.read(revision)
                    snapshot = _row(decode(body or b"{}"))
                    previous = revision
                evidence = origin(snapshot, workspace, project, job)
                if evidence:
                    evidence["checkpoint"] = revision
        yield job, evidence
