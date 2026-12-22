"""第 05 章。在当前 Flow 内复用同一份只读网格准备，按工况核对冻结输入。"""

import logging
from io import BytesIO
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from vibe_engineering.solver import external_mesh as mesh
from vibe_engineering.solver import model_batches as batches
from vibe_engineering.solver import model_jobs as jobs
from vibe_engineering.solver.external_binding import Mesh
from vibe_engineering.solver.job_summary import ModelJobSummary
from vibe_engineering.solver.model_input import MAX_INPUT
from vibe_engineering.solver.r05 import SOLVER_SHA256
from vibe_engineering.solver.trial_models import digest
from vibe_engineering.workspace.portable import BlobStore, CorruptBlob, MissingBlob
from vibe_engineering.workspace.project import ProjectStore, ResyncRequired
from vibe_engineering.workspace.project_state import decode

from .analysis_trials import _check_geometry

type Data = dict[str, Any]
type Prepared = dict[str, tuple[Data, set[int], Mesh]]
_KINDS = {"静力分析": "static", "模态分析": "frequency"}


def _one(items: list[Data], key: str, value: str) -> Data:
    found = [item for item in items if item.get(key) == value]
    if len(found) != 1:
        raise ValueError("请核对当前工作页、来源对象、分析和工况。")
    return found[0]


def _confirmed(node: Data, owner: Data, member: batches.Member) -> None:
    rows = node.get("externalSubmissions", [])
    row = _one(rows, "request_id", member.request_id)
    if row.get("scope") != member.scope.model_dump() or set(row) - {
        "request_id",
        "scope",
        "archive",
    }:
        raise ValueError("工况的确认身份已变化。")
    archive = next(
        (
            r["archive"]
            for r in rows
            if r.get("archive")
            and all(
                r.get("scope", {}).get(k) == getattr(member.scope, k)
                for k in (
                    "project_id",
                    "system_id",
                    "object_id",
                    "analysis_id",
                    "analysis",
                    "model_id",
                    "source_sha256",
                    "unit",
                )
            )
        ),
        None,
    )
    if (
        not archive
        or archive["name"] != owner["externalMesh"]["name"]
        or archive["source"] != owner["externalMesh"]["source"]
        or digest(archive["binding"]) != digest(owner["externalBinding"])
    ):
        raise ValueError("原请求缺少一致的原件和冻结输入。")


def _member(
    store: BlobStore,
    prepared: Prepared,
    project: str,
    s: Data,
    command: batches.Preview,
    target: batches.Target,
) -> batches.Member:
    node = _one(s["nodes"], "id", target.analysis_id)
    part = _one(s["nodes"], "id", node["input"])
    cases = node.get("cases") or [{"id": "default", "name": "默认工况"}]
    case = _one(cases, "id", target.case_id)
    owner = node if case is cases[0] else case
    if (
        node["type"] != "analysis"
        or part["type"] not in ("assembly", "part")
        or part["id"] != node["parent"]
        or not node.get("rev")
        or node["rev"] != part["rev"]
        or case.get("rev", node["rev"]) != node["rev"]
        or (node.get("vtSnap") or "") != (part.get("vtSnap") or "")
        or (owner is case and case.get("externalCase") is not True)
        or (owner.get("solver") or node.get("solver")) != "CalculiX"
        or any(
            obj.get(k)
            for obj in (node, part, case)
            for k in (
                "historic",
                "counterpart",
                "standalone",
                "readOnly",
                "mappingIssue",
                "flowMissing",
                "vtLook",
            )
        )
    ):
        raise ValueError("批次只接受当前设计上独立、可编辑的 CalculiX 静力和模态工况。")
    edges = [e for e in s["edges"] if e.get("kind") == "data" and e["b"] == node["id"]]
    # 早期自动几何边未指定工况，可供副本引用。显式端口只属于绑定时的目标工况。
    explicit = any(
        e.keys() & {"targetCaseId", "input", "output", "port", "dataType"}
        for e in edges
    )
    _check_geometry(
        edges,
        part,
        {"revision": node["rev"], "case_id": target.case_id if explicit else "default"},
    )
    item = owner["externalMesh"]
    binding = owner["externalBinding"]
    model = jobs.FrozenModel.model_validate(binding["model"])
    if _KINDS.get(node["kind"]) != model.analysis:
        raise ValueError("冻结输入和目标分析类型不匹配。")
    scope = batches.Scope(
        project_id=project,
        system_id=command.system_id,
        object_id=part["id"],
        analysis_id=node["id"],
        case_id=case["id"],
        revision=node["rev"],
        snapshot_id=node.get("vtSnap") or "",
        analysis=model.analysis,
        source_sha256=item["source"]["blob_sha256"],
        unit=item["unit"],
        model_id=model.model_id,
        input_sha256=model.input_sha256,
        normalized_sha256=model.normalized_sha256,
    )
    key = digest(
        [
            project,
            scope.system_id,
            part["id"],
            scope.revision,
            scope.snapshot_id,
            part.get("inputVersion"),
            scope.source_sha256,
            scope.unit,
        ]
    )
    if key not in prepared:
        source = scope.source_sha256
        if store.verify(source) > MAX_INPUT:
            raise ValueError("外部网格超过 2 MiB。")
        raw = BytesIO()
        store.read(source, raw)
        prepared[key] = mesh._read(raw.getvalue(), mesh._SCALE[scope.unit])
    mesh.check_owner(owner, scope.source_sha256, scope.unit, prepared[key])
    member = batches.Member(
        scope=scope,
        name=f"{node.get('name') or node['id']} · {case.get('name') or case['id']}",
        request_id=scope.request(command.batch_id),
        mesh_key=key,
        model=model,
        settings_sha256=digest(
            [
                binding,
                item["name"],
                node.get("inputVersion"),
                case.get("inputVersion"),
                case.get("strategyId"),
                edges,
            ]
        ),
    )
    if isinstance(command, batches.Confirm):
        _confirmed(node, owner, member)
    return member


class BatchService:
    def __init__(self, workspace: Path, queue: jobs.ModelQueue):
        self.store = ProjectStore(workspace)
        self.blobs = BlobStore(workspace)
        self.queue = queue

    def _state(
        self, project: str, system: str, revision: int | None = None
    ) -> tuple[str, Data]:
        try:
            with self.store._open(expected_id=project) as current:
                if revision is not None and current.revision != revision:
                    raise ValueError("工程已更新，请重新预览。")
                state = decode(current.read(current.revision))
            if not isinstance(state, dict):
                raise TypeError("工程状态无效。")
            rows = [row for row in state["systems"] if row[0] == system]
            s = state["states"][system]
            if (
                len(rows) != 1
                or rows[0][6] != "user"
                or state["index"] != system
                or s.get("systemKey")
                or s.get("recoveredFrom")
            ):
                raise ValueError("请先打开原自建系统。")
            if revision is not None:
                tab = _one(s["tabs"], "key", s["active"])
                if tab["k"] != "flow" or any(
                    tab.get(k) for k in ("vtLook", "readOnly", "historic")
                ):
                    raise ValueError("请回到当前可编辑 Flow 复核批次。")
            return rows[0][1], s
        except (ResyncRequired, KeyError, IndexError, AttributeError, TypeError) as exc:
            raise ValueError("工程、工作页或系统已变化。") from exc

    def _plan(self, project: str, command: batches.Preview) -> batches.Plan:
        catalog, s = self._state(project, command.system_id, command.revision)
        enabled = s.get("enabled", {})
        if not isinstance(enabled, dict) or enabled.get("CalculiX", True) is not True:
            raise ValueError("当前工程已停用 CalculiX，请先重新连接。")
        prepared: Prepared = {}
        try:
            members = [
                _member(self.blobs, prepared, project, s, command, t)
                for t in command.targets
            ]
            return batches.Plan(
                **command.model_dump(include=set(batches.Selection.model_fields)),
                project_id=project,
                catalog=catalog,
                members=members,
                solver_sha256=SOLVER_SHA256,
            )
        except (
            KeyError,
            IndexError,
            TypeError,
            AttributeError,
            ArithmeticError,
            MissingBlob,
            CorruptBlob,
            ValidationError,
        ) as exc:
            raise ValueError("未找到可复核的外部网格、设计版本或冻结绑定。") from exc

    def preview(self, project: str, command: batches.Preview) -> Data:
        plan = self._plan(project, command)
        with jobs._lock, self.queue._db() as db:
            if batches.registered(db, plan.batch_id):
                raise ValueError("批次已登记，请回查。")
            batches.validate(self.queue, db, plan)
        return {**plan.model_dump(), "plan_sha256": plan.digest}

    def submit(self, project: str, command: batches.Confirm) -> Data:
        if not command.confirmed:
            raise ValueError("请明确确认冻结输入。")
        self._state(project, command.system_id)
        with jobs._lock, self.queue._db() as db:
            prior = batches.registered(db, command.batch_id)
            if prior:
                if (
                    prior.plan.digest != command.plan_sha256
                    or prior.plan.project_id != project
                    or prior.revision != command.revision
                    or any(
                        getattr(command, k) != getattr(prior.plan, k)
                        for k in batches.Selection.model_fields
                    )
                ):
                    raise ValueError("请求号已用于其他计划。")
                return batches.describe(self.queue, db, prior)
        plan = self._plan(project, command)
        if plan.digest != command.plan_sha256:
            raise ValueError("批次预览已变化，请重新核对。")
        # 复核前后检查同一修订。登记全部成功后才能向宿主提交，重送只读已登记的票据。
        with jobs._lock:
            try:
                with (
                    self.store._open(write=True, expected_id=project) as current,
                    self.queue._db(write=True) as db,
                ):
                    prior = batches.registered(db, command.batch_id)
                    if (
                        prior
                        and prior.plan == plan
                        and prior.revision == command.revision
                    ):
                        return batches.describe(self.queue, db, prior)
                    if prior or current.revision != command.revision:
                        raise ValueError("工程或批次已更新，请回查原批次。")
                    receipt, rows = batches.insert(
                        self.queue, db, plan, command.revision
                    )
            except ResyncRequired as exc:
                raise ValueError("工程已切换。") from exc
            for row in rows:
                try:
                    self.queue.schedule_registered(row)
                except OSError:
                    logging.getLogger(__name__).exception(
                        "批次已登记，作业未进入调度器"
                    )
                    row.status = "unknown"
            receipt["jobs"] = [
                ModelJobSummary.model_validate(t).model_dump() for t in rows
            ]
            return receipt

    def cancel(self, project: str, command: batches.Withdraw) -> Data:
        self._state(project, command.system_id, command.revision)
        try:
            with (
                jobs._lock,
                self.store._open(write=True, expected_id=project) as current,
                self.queue._db(write=True) as db,
            ):
                row = batches.registered(db, command.batch_id)
                if (
                    not row
                    or row.plan.project_id != project
                    or row.plan.system_id != command.system_id
                    or current.revision != command.revision
                ):
                    raise ValueError("工程或原批次已变化。")
                return batches.withdraw(self.queue, db, row, command)
        except ResyncRequired as exc:
            raise ValueError("工程已切换。") from exc

    def history(self, project: str, command: batches.History) -> Data:
        self._state(project, command.system_id)
        requested = command.batch_id if isinstance(command, batches.Read) else None
        if self.queue.root.exists():
            with jobs._lock, self.queue._db() as db:
                if requested:
                    row = batches.registered(db, requested)
                    if (
                        row
                        and row.plan.project_id == project
                        and row.plan.system_id == command.system_id
                    ):
                        return batches.describe(self.queue, db, row)
                elif db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='model_batches'"
                ).fetchone():
                    ids = db.execute(
                        "SELECT batch_id FROM model_batches WHERE project_id=? AND system_id=? ORDER BY rowid DESC LIMIT 20",
                        (project, command.system_id),
                    )
                    result = []
                    for (key,) in ids:
                        row = batches.registered(db, key)
                        if not row:
                            raise OSError("批次登记缺失。")
                        result.append(batches.describe(self.queue, db, row))
                    return {"batches": result}
        if requested:
            raise LookupError
        return {"batches": []}
