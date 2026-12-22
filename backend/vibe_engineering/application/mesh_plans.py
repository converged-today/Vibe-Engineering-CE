"""STEP 共享准备。确认后按配方派发一次；取消的是使用关系，最后一个使用者才能停止准备。"""

import sqlite3
from io import BytesIO
from pathlib import Path
from threading import Lock, RLock
from typing import Any

import anyio

from vibe_engineering.solver import mesh_plans as m
from vibe_engineering.solver import r05, step_mesh
from vibe_engineering.solver.jobs import _now
from vibe_engineering.solver.scheduler import DispatchKey, LocalScheduler
from vibe_engineering.solver.step_source import MAX_STEP, InvalidStep
from vibe_engineering.workspace.portable import BlobStore, CorruptBlob, MissingBlob
from vibe_engineering.workspace.project import ProjectStore
from vibe_engineering.workspace.project_state import decode

type Data = dict[str, Any]


class MeshPlans:
    def __init__(
        self, workspace: Path, gmsh: Path, scheduler: LocalScheduler, gate: Lock
    ):
        self.workspace, self.gmsh, self.scheduler, self.gate = (
            workspace,
            gmsh,
            scheduler,
            gate,
        )
        self.store = ProjectStore(workspace)
        self.blobs = BlobStore(workspace)
        self.root = step_mesh.mesh_root(workspace)
        self._active: set[str] = set()
        self._lock = RLock()

    def _source(self, sha: str) -> bytes:
        if self.blobs.verify(sha) > MAX_STEP:
            raise ValueError("STEP 原件过大。")
        stream = BytesIO()
        self.blobs.read(sha, stream)
        return stream.getvalue()

    def _spec(
        self, command: m.Preview, project: str, catalog: str, s: Data, node: Data
    ) -> m.Spec:
        if s.get("enabled", {}).get("Gmsh", True) is not True:
            raise ValueError("本工程已停用 Gmsh。")
        record = node["stepMesh"]
        selected = record["selected"]
        if type(selected) is not int or selected < 0:
            raise ValueError("原网格版本不正确。")
        v = record["versions"][selected]
        sha = record["source"]["blob_sha256"]
        self._source(sha)
        original, _ = step_mesh.read_mesh(self.root, v["mesh_id"])
        if (
            not original.topology_sha256
            or original.input_sha256 != sha
            or original.mesh_sha256 != v["mesh"]["blob_sha256"]
            or original.topology_sha256 != v["topology"]["blob_sha256"]
        ):
            raise ValueError("原网格或面拓扑不匹配。")
        step_mesh.check_gmsh(self.gmsh)
        # 工作页条件并不进入新工况，但改动来源、配方或设计后必须重新预览。
        scope = [
            node.get(k)
            for k in (
                "rev",
                "vtSnap",
                "parent",
                "stepMesh",
                "meshCaseId",
                "meshStrategyId",
                "nativeRevision",
                "parametricRevision",
                "stepReplay",
                "coverReplay",
                "stepEdit",
            )
        ]
        return m.Spec(
            **command.model_dump(include=set(m.Preview.model_fields)),
            project_id=project,
            catalog=catalog,
            source_sha256=sha,
            source_mesh_id=original.mesh_id,
            source_revision=node["rev"],
            scope_sha256=m.digest(scope),
        )

    def _current(
        self, body: bytes, command: m.History, write: bool
    ) -> tuple[str, Data, Data]:
        data = decode(body)
        if not isinstance(data, dict) or data["index"] != command.system_id:
            raise ValueError("请先打开原系统。")
        system = command.system_id
        (row,) = [r for r in data["systems"] if r[0] == system]
        s = data["states"][system]
        (node,) = [n for n in s["nodes"] if n["id"] == command.node_id]
        if (
            row[6] != "user"
            or s.get("systemKey")
            or s.get("recoveredFrom")
            or node["type"] != "part"
        ):
            raise ValueError("请在自建系统的原 STEP 工作页操作。")
        if write:
            (tab,) = [t for t in s["tabs"] if t["key"] == s["active"]]
            if (
                tab["k"] != "stepMesh"
                or tab["id"] != node["id"]
                or any(
                    o.get(k)
                    for o in (tab, node)
                    for k in ("vtLook", "historic", "readOnly", "mappingIssue")
                )
            ):
                raise ValueError("请回到原可编辑 STEP 网格工作页。")
        return row[1], s, node

    def _key(self, a: m.Attempt) -> DispatchKey:
        return (
            m.folder(self.workspace) / a.job_id,
            a.ticket_id,
            bytes.fromhex(a.mesh_id),
        )

    def _queue(self, plan_id: str, a: m.Attempt) -> None:
        self._active.add(a.job_id)

        def abandon() -> None:
            with self._lock:
                self._active.discard(a.job_id)

        def execute() -> None:
            try:
                self._execute(plan_id, a.job_id)
            finally:
                abandon()

        try:
            self.scheduler.submit(
                execute, abandon=abandon, key=self._key(a), resources=m.BUDGET
            )
        except (RuntimeError, ValueError):
            abandon()

    @staticmethod
    def _lookup(db: sqlite3.Connection, key: str) -> m.Plan:
        result = next(m.plans(db, key), None)
        if not result:
            raise LookupError
        return result

    def _execute(self, plan_id: str, job_id: str) -> None:
        def current(db: sqlite3.Connection) -> tuple[m.Plan, m.Attempt]:
            plan = self._lookup(db, plan_id)
            (a,) = [x for x in plan.attempts if x.job_id == job_id]
            return plan, a

        # 与普通 STEP 生成共享单个 Gmsh 入口，等待时仍可撤销。
        with self.gate:
            with self._lock, m.store(self.workspace, write=True) as db:
                plan, a = current(db)
                if a.status != "queued":
                    return
                if not plan.consumers(a.mesh_id):
                    a.status = "canceled"
                    a.finished_at = _now()
                    m.save(db, plan)
                    return
                a.status = "running"
                a.started_at = _now()
                m.save(db, plan)
            spec = plan.spec
            req = next(
                t for t in spec.targets if t.identity(spec.source_sha256) == a.mesh_id
            )

            def interrupted() -> bool:
                with self._lock, m.store(self.workspace) as db:
                    latest, task = current(db)
                    return not latest.consumers(task.mesh_id)

            async def disconnected() -> bool:
                return await anyio.to_thread.run_sync(interrupted)

            async def generate() -> step_mesh.MeshSummary:
                source = await anyio.to_thread.run_sync(
                    self._source, spec.source_sha256
                )
                return await step_mesh.create_mesh(
                    self.root,
                    self.gmsh,
                    source,
                    req.size_mm,
                    req.order,
                    req.fineness,
                    disconnected,
                )

            summary = None
            message = "网格生成失败，请检查本机 Gmsh 和原件。"
            try:
                result = anyio.run(generate)
                stored, _ = step_mesh.read_mesh(self.root, a.mesh_id)
                original, _ = step_mesh.read_mesh(self.root, spec.source_mesh_id)
                if (
                    stored != result
                    or result.mesh_id != a.mesh_id
                    or result.input_sha256 != spec.source_sha256
                    or not result.topology_sha256
                    or result.solids != original.solids
                    or result.source_unit != original.source_unit
                    or abs(result.volume_mm3 / original.volume_mm3 - 1) >= 1e-5
                ):
                    raise step_mesh.DamagedMesh
                summary = result
            except step_mesh.RejectedMesh:
                message = "网格质量未通过，未交付工况。请调整参数后另建计划。"
            except InvalidStep:
                message = "STEP 无法按该设置生成，请核对实体与网格尺寸。"
            except step_mesh.CancelledMesh:
                message = "生成中断，请核对准备记录。"
            except (
                ValueError,
                OSError,
                LookupError,
                step_mesh.DamagedMesh,
                CorruptBlob,
                MissingBlob,
            ):
                pass
            with self._lock, m.store(self.workspace, write=True) as db:
                plan, a = current(db)
                if a.status != "running":
                    return
                if not plan.consumers(a.mesh_id):
                    a.status = "canceled"
                elif summary is None:
                    a.status = "failed"
                    a.message = message
                else:
                    a.status = "completed"
                    a.summary = summary
                a.finished_at = _now()
                m.save(db, plan)

    def _withdraw(self, plan: m.Plan, command: m.Cancel) -> None:
        affected = []
        for key in plan.spec.groups:
            consumers = plan.consumers(key)
            a = plan.latest(key)
            removed = [k for k in consumers if k in command.tickets]
            if not removed:
                continue
            if (
                a.status not in m.ACTIVE
                or a.job_id not in self._active
                or any(command.tickets[k] != a.ticket_id for k in removed)
            ):
                raise ValueError("准备阶段已变化，请重新核对撤销影响。")
            affected.extend(removed)
        if set(affected) != set(command.tickets):
            raise ValueError("目标或票据已变化。")
        plan.withdrawals.append(m.Withdrawal(**command.model_dump()))
        for key in plan.spec.groups:
            a = plan.latest(key)
            if (
                a.status == "queued"
                and not plan.consumers(key)
                and a.ticket_id in command.tickets.values()
                and self.scheduler.withdraw(self._key(a)) == "withdrawn"
            ):
                self._active.discard(a.job_id)
                a.status = "canceled"
                a.finished_at = _now()

    def _matches(
        self, plan: m.Plan, project: str, catalog: str, command: m.History
    ) -> bool:
        s = plan.spec
        return (s.project_id, s.catalog, s.system_id, s.node_id) == (
            project,
            catalog,
            command.system_id,
            command.node_id,
        )

    def control(self, project: str, command: m.History) -> Data:
        write = isinstance(command, (m.Preview, m.Change))
        create = isinstance(command, (m.Confirm, m.Change))
        with self._lock:
            fresh: list[m.Attempt] = []
            with self.store._open(expected_id=project, write=create) as point:
                catalog, s, node = self._current(
                    point.read(point.revision), command, write
                )
                if isinstance(command, m.Preview) and not isinstance(
                    command, m.Confirm
                ):
                    if point.revision != command.revision:
                        raise ValueError("工程已更新，请重新预览。")
                    return self._spec(command, project, catalog, s, node).preview()
                if not m.folder(self.workspace).exists() and not isinstance(
                    command, m.Confirm
                ):
                    if isinstance(command, m.Read):
                        raise LookupError
                    return {"plans": []}
                with m.store(self.workspace, write=create) as db:
                    if not isinstance(command, m.Read):
                        records = []
                        for item in m.plans(db):
                            if self._matches(item, project, catalog, command):
                                records.append(item.receipt(self._active))
                                if len(records) == 20:
                                    break
                        return {"plans": records}
                    prior = next(m.plans(db, command.plan_id), None)
                    if prior and not self._matches(prior, project, catalog, command):
                        raise ValueError("计划归属不符。")
                    if isinstance(command, m.Confirm):
                        if prior:
                            expected = m.Confirm(
                                **prior.spec.model_dump(
                                    include=set(m.Preview.model_fields)
                                ),
                                confirmed=True,
                                plan_sha256=prior.spec.checksum,
                            )
                            if command != expected:
                                raise ValueError("计划号已用于不同的确认。")
                            return prior.receipt(self._active)
                        if point.revision != command.revision:
                            raise ValueError("工程已更新，请重新预览。")
                        spec = self._spec(command, project, catalog, s, node)
                        if spec.checksum != command.plan_sha256:
                            raise ValueError("网格准备已变化，请重新预览。")
                        fresh = [
                            m.Attempt(
                                mesh_id=k,
                                request_id=command.plan_id,
                                checkpoint=point.revision,
                            )
                            for k in spec.groups
                        ]
                        plan = m.Plan(spec=spec, attempts=fresh)
                    else:
                        if not prior:
                            raise LookupError
                        plan = prior
                        if not isinstance(command, m.Change):
                            return plan.receipt(self._active)
                        if command.plan_sha256 != plan.spec.checksum:
                            raise ValueError("计划已变化。")
                        if self._replay(plan, command):
                            return plan.receipt(self._active)
                        if command.state_sha256 != m.digest(plan.model_dump()):
                            raise ValueError("准备状态已变化，请重新核对影响。")
                        if point.revision != command.revision:
                            raise ValueError("工程已更新，请重新核对。")
                        if isinstance(command, m.Cancel):
                            self._withdraw(plan, command)
                        elif isinstance(command, m.Retry):
                            if (
                                self._spec(plan.spec, project, catalog, s, node)
                                != plan.spec
                            ):
                                raise ValueError("工况或原件已变化，请新建计划。")
                            old = next(
                                (
                                    a
                                    for a in plan.attempts
                                    if a.ticket_id == command.ticket_id
                                ),
                                None,
                            )
                            if (
                                not old
                                or old.status != "failed"
                                or plan.latest(old.mesh_id) != old
                                or not plan.consumers(old.mesh_id)
                            ):
                                raise ValueError("只可重试最新失败的准备任务。")
                            fresh = [
                                m.Attempt(
                                    mesh_id=old.mesh_id,
                                    request_id=command.request_id,
                                    checkpoint=point.revision,
                                    retry_of=old.ticket_id,
                                    prior_state=command.state_sha256,
                                )
                            ]
                            plan.attempts.extend(fresh)
                    if fresh:
                        for other in m.plans(db):
                            if not self._matches(other, project, catalog, command):
                                continue
                            if any(
                                a.status in m.ACTIVE and a.mesh_id == b.mesh_id
                                for a in other.attempts
                                for b in fresh
                            ):
                                raise ValueError(
                                    "该网格已有活动或待核实的准备，请回查原计划。"
                                )
                        for a in fresh:
                            path = self._key(a)[0]
                            path.mkdir()
                            r05.check_path(path, directory=True)
                    m.save(db, plan)
            for a in fresh:
                self._queue(plan.spec.plan_id, a)
            return plan.receipt(self._active)

    @staticmethod
    def _replay(plan: m.Plan, command: m.Change) -> bool:
        for w in plan.withdrawals:
            if command.request_id == w.request_id:
                if command.model_dump() != w.model_dump(exclude={"at"}):
                    raise ValueError("请求号已使用。")
                return True
        for a in plan.attempts:
            if command.request_id == a.request_id:
                if (
                    not isinstance(command, m.Retry)
                    or a.retry_of != command.ticket_id
                    or a.checkpoint != command.revision
                    or a.prior_state != command.state_sha256
                ):
                    raise ValueError("请求号已使用。")
                return True
        return False
