"""第 05、09 章。真实工程保存点、持久票据与调度器，Gmsh 只用合成四面体。"""

import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from typing import Any
from unittest.mock import patch
from uuid import uuid4

import anyio
import pytest
from fastapi.testclient import TestClient
from test_statics import _tetra
from vibe_engineering.api import step_mesh as api
from vibe_engineering.api.app import create_app
from vibe_engineering.solver import mesh_plans, r05, step_mesh
from vibe_engineering.solver.scheduler import LocalScheduler
from vibe_engineering.workspace.portable import BlobStore

ROOT = "/api/personal/"
URL = ROOT + "step-mesh/plans/"
type Data = dict[str, Any]


class Worker:
    def __init__(self) -> None:
        self.calls: list[float] = []
        self.fail: set[float] = set()
        self.hold = Event()
        self.started = Event()

    async def run(
        self,
        gmsh: Path,
        folder: Path,
        size: float,
        order: int,
        fineness: int,
        disconnected: step_mesh.Disconnected,
    ) -> step_mesh._Metrics:
        self.calls.append(size)
        self.started.set()
        with anyio.fail_after(6):
            while self.hold.is_set():
                if await disconnected():
                    raise step_mesh.CancelledMesh
                await anyio.sleep(0.01)
        if size in self.fail:
            raise step_mesh.RejectedMesh("synthetic", {})
        summary, mesh, topology = _tetra(order)
        (folder / "mesh.inp").write_bytes(mesh)
        (folder / "topology.json").write_bytes(topology)
        fields = summary.model_dump(include=set(step_mesh._Metrics.model_fields))
        return step_mesh._Metrics.model_validate(
            {**fields, "size_mm": size or 2.0, "strategy": "default"}
        )


class Lab:
    def __init__(self, base: Path, worker: Worker) -> None:
        self.base, self.worker = base, worker
        self.root = base / "workspace"
        self.open()
        source = b"synthetic STEP"
        info = self.http.post(ROOT + "step-mesh", headers=self.headers, content=source)
        assert info.status_code == 200, info.text
        summary = info.json()
        blobs = BlobStore(self.root)
        key = summary["input_sha256"]
        path = step_mesh.mesh_root(self.root) / summary["mesh_id"]
        files = {
            key: source,
            summary["mesh_sha256"]: (path / "mesh.inp").read_bytes(),
            summary["topology_sha256"]: (path / "topology.json").read_bytes(),
        }
        with blobs.staging() as folder:
            for name, content in files.items():
                (folder / name).write_bytes(content)
            blobs.publish(
                folder, {name: len(content) for name, content in files.items()}
            )
        selected = {
            "mesh_id": summary["mesh_id"],
            "mesh": {"blob_sha256": summary["mesh_sha256"]},
            "topology": {"blob_sha256": summary["topology_sha256"]},
            "settings": {"size_mm": 0, "order": "1", "fineness": "5"},
        }
        self.node = {
            "id": "n",
            "type": "part",
            "rev": "V1",
            "name": "零件",
            "stepMesh": {
                "source": {"blob_sha256": key},
                "selected": 0,
                "versions": [selected],
            },
        }
        self.system: Data = {
            "tabs": [{"key": "stepMesh:n", "k": "stepMesh", "id": "n"}],
            "active": "stepMesh:n",
            "nodes": [self.node],
            "edges": [],
            "runs": [],
            "jobs": [],
        }
        self.state: Data = {
            "index": "s",
            "catalog": [["c", "计划", "user"]],
            "systems": [["s", "c", "原系统", "S", "part", 0, "user"]],
            "states": {"s": self.system},
        }
        self.revision = 0
        self.save()
        self.ref = {"system_id": "s", "node_id": "n", "plan_id": str(uuid4())}
        self.targets = [
            {"target": k, "size_mm": 1.0, "order": 1, "fineness": 5}
            for k in ("frequency", "static")
        ]
        worker.calls.clear()
        worker.started.clear()

    def open(self) -> None:
        app = create_app(
            self.root,
            solver=self.base / "absent",
            agent_home=self.base / "agent",
            gmsh=self.base / "gmsh",
        )
        self.scheduler: LocalScheduler = app.state.scheduler
        self.scheduler.configure(paused=True)
        self.http = TestClient(app, base_url="http://localhost")
        self.http.__enter__()
        self.headers = self.scope()

    def scope(self) -> dict[str, str]:
        return {
            k: v
            for k, v in self.http.get(ROOT + "session").headers.items()
            if k in ("x-ve-workspace", "x-ve-project-id")
        }

    def close(self) -> None:
        self.worker.hold.clear()
        self.http.__exit__(None, None, None)
        self.scheduler.shutdown(wait=True)

    def save(self) -> None:
        r = self.http.put(
            ROOT + "session",
            json={"expected_revision": self.revision, "state": self.state},
        )
        assert r.status_code == 200, r.text
        self.revision += 1
        self.headers = self.scope()

    def post(self, op: str, command: Data, status: int = 200) -> Data:
        r = self.http.post(URL + op, json=command, headers=self.headers)
        assert r.status_code == status, r.text[:240]
        return dict(r.json())

    def command(self) -> Data:
        cmd = {**self.ref, "revision": self.revision, "targets": self.targets}
        plan = self.post("preview", cmd)
        return {**cmd, "confirmed": True, "plan_sha256": plan["plan_sha256"]}

    def change(self, plan: Data, **kwargs: Any) -> Data:
        return {
            **self.ref,
            "revision": self.revision,
            "request_id": str(uuid4()),
            "confirmed": True,
            "plan_sha256": plan["plan_sha256"],
            "state_sha256": plan["state_sha256"],
            **kwargs,
        }

    def finish(self) -> Data:
        self.scheduler.configure(paused=False)
        for _ in range(250):
            status = self.scheduler.state()
            if not status.running and not status.queued:
                break
            time.sleep(0.01)
        assert not self.scheduler.state().running
        return self.post("read", self.ref)


@pytest.fixture
def lab(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Lab]:
    worker = Worker()
    monkeypatch.setattr(r05, "check_solver", lambda _: None)
    monkeypatch.setattr(api, "check_gmsh", lambda _: None)
    monkeypatch.setattr(step_mesh, "check_gmsh", lambda _: None)
    monkeypatch.setattr(step_mesh, "inspect_source", lambda _: "mm")
    monkeypatch.setattr(step_mesh, "_run", worker.run)
    with patch(
        "subprocess.Popen", side_effect=AssertionError("禁止启动外部程序")
    ) as launch:
        instance = Lab(tmp_path, worker)
        try:
            yield instance
        finally:
            instance.close()
        launch.assert_not_called()


def test_shared_once_and_late_cancellation(lab: Lab) -> None:
    cmd = lab.command()
    assert not lab.worker.calls and not lab.scheduler.state().queued
    with ThreadPoolExecutor(max_workers=2) as pool:
        plan, other = pool.map(lambda _: lab.post("submit", cmd), range(2))
    assert plan == other and lab.scheduler.state().queued == 1
    (first,) = plan["attempts"]
    assert list(plan["groups"].values()) == [["frequency", "static"]]
    cancel = lab.change(plan, tickets={"frequency": first["ticket_id"]})
    remaining = lab.post("cancel", cancel)
    assert lab.post("cancel", cancel) == remaining
    lab.post("cancel", lab.change(plan, tickets={"static": first["ticket_id"]}), 409)
    assert lab.scheduler.state().queued == 1
    done = lab.finish()
    assert done["attempts"][0]["status"] == "completed"
    assert lab.worker.calls == [1.0]
    lab.close()
    lab.open()
    assert lab.post("read", lab.ref) == done == lab.post("submit", cmd)
    assert lab.post("history", {"node_id": "n", "system_id": "s"})["plans"] == [done]
    assert not lab.scheduler.state().queued and lab.worker.calls == [1.0]
    events = mesh_plans.events(lab.root, lab.headers["x-ve-project-id"])
    assert [r["kind"] for r in events] == [
        "mesh.queued",
        "mesh.target_canceled",
        "mesh.started",
        "mesh.prepared",
    ]
    assert not mesh_plans.events(lab.root, "another")


def test_independent_failure_retry_only_one_group(lab: Lab) -> None:
    lab.targets[1]["size_mm"] = 3.0
    lab.worker.fail.add(1.0)
    original = lab.post("submit", lab.command())
    assert lab.scheduler.state().queued == 2
    done = lab.finish()
    bad, good = done["attempts"]
    assert (
        bad["status"] == "failed"
        and bad["summary"] is None
        and good["status"] == "completed"
    )
    lab.post("retry", lab.change(done, ticket_id=good["ticket_id"]), 409)
    lab.worker.fail.clear()
    cmd = lab.change(done, ticket_id=bad["ticket_id"])
    lab.post("retry", cmd)
    result = lab.finish()
    assert lab.post("retry", cmd) == result
    assert result["attempts"][:2] == done["attempts"]
    assert result["attempts"][-1]["status"] == "completed"
    assert lab.worker.calls == [1.0, 3.0, 1.0]
    lab.post("retry", lab.change(result, ticket_id=bad["ticket_id"]), 409)
    lab.post("submit", {**lab.command(), "targets": original["targets"][::-1]}, 409)


def test_preparation_is_not_released_after_restart(lab: Lab) -> None:
    cmd = lab.command()
    queued = lab.post("submit", cmd)
    lab.close()
    assert mesh_plans.startup_hold(lab.root) == "unverified"
    lab.open()
    assert lab.post("submit", cmd)["attempts"][0]["status"] == "unknown"
    lab.post(
        "retry", lab.change(queued, ticket_id=queued["attempts"][0]["ticket_id"]), 409
    )
    assert not lab.scheduler.state().queued and not lab.worker.calls


@pytest.mark.parametrize("running", [False, True])
def test_last_consumer_cancel(lab: Lab, running: bool) -> None:
    plan = lab.post("submit", lab.command())
    if running:
        lab.worker.hold.set()
        lab.scheduler.configure(paused=False)
        assert lab.worker.started.wait(2)
        plan = lab.post("read", lab.ref)
    (task,) = plan["attempts"]
    cancel = lab.change(
        plan, tickets={k: task["ticket_id"] for k in ("frequency", "static")}
    )
    lab.post("cancel", cancel)
    done = lab.finish()
    assert done["attempts"][0]["status"] == "canceled"
    assert lab.worker.calls == ([1.0] if running else [])


def test_stale_authority_or_input(lab: Lab) -> None:
    cmd = lab.command()
    bad: list[Data] = [{"command": "arbitrary"}, {"confirmed": 1}, {"confirmed": False}]
    for changes in bad:
        lab.post("submit", {**cmd, **changes}, 422)
    assert (
        lab.http.post(
            URL + "submit",
            headers={"x-ve-workspace": lab.headers["x-ve-workspace"]},
            json=cmd,
        ).status_code
        == 422
    )
    lab.node["rev"] = "V2"
    lab.save()
    lab.post("submit", cmd, 409)
    lab.post("submit", {**cmd, "revision": lab.revision}, 409)
    lab.system["enabled"] = {"Gmsh": False}
    lab.save()
    lab.post("submit", {**cmd, "revision": lab.revision}, 409)
    assert not lab.worker.calls and not lab.scheduler.state().queued
