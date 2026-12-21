"""AC-037/038 调度设置只在已配置服务内生效，不调用任何外部程序。"""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from vibe_engineering.api.app import create_app
from vibe_engineering.solver import r05

BASE = "http://localhost"
URL = "/api/personal/scheduler"
HEADER = "X-VE-Workspace"


def test_scheduler_requires_local_solver_and_fresh_settings(tmp_path: Path) -> None:
    root = tmp_path / "isolated"
    with TestClient(create_app(root), base_url=BASE) as client:
        assert client.get(URL).status_code == 404
    with patch.object(r05, "check_solver"):
        app = create_app(root, solver=tmp_path / "fake")
    with TestClient(app, base_url=BASE) as client:
        initial = client.get(URL)
        headers = {HEADER: initial.headers[HEADER]}
        token = initial.json()["token"]
        assert initial.json() == {
            "max_running": 1,
            "cpu_threads": 8,
            "memory_mib": 16384,
            "reserve_disk_mib": 0,
            "used_cpu_threads": 0,
            "used_memory_mib": 0,
            "pending": [],
            "paused": False,
            "queued": 0,
            "running": 0,
            "token": token,
        }
        update = {"max_running": 2, "paused": True, "token": token}
        assert client.patch(URL, json=update).status_code == 422
        assert (
            client.patch(URL, headers={HEADER: "wrong"}, json=update).status_code == 409
        )
        for invalid in [{"max_running": v} for v in (False, "2", 0, 9, 1.25)] + [
            {"paused": 0},
            {"running": 1},
        ]:
            assert (
                client.patch(
                    URL, headers=headers, json={**update, **invalid}
                ).status_code
                == 422
            )
        assert client.get(URL).json() == initial.json()

        def write(value: int) -> int:
            return client.patch(
                URL, headers=headers, json={**update, "max_running": value}
            ).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(write, [2, 3])) == [200, 409]
        saved = client.get(URL).json()
        assert saved["paused"] and saved["token"] != token
        assert (
            client.patch(
                URL, headers=headers, json={**update, "paused": False}
            ).status_code
            == 409
        )
        assert client.get(URL).json() == saved
    with patch.object(r05, "check_solver"):
        app = create_app(root, solver=tmp_path / "fake")
    with TestClient(app, base_url=BASE) as client:
        assert not client.get(URL).json()["paused"]
        assert (
            client.patch(
                URL, headers=headers, json={**update, "token": saved["token"]}
            ).status_code
            == 409
        )
    assert not root.exists()


def test_budget_limits_and_legacy_clients(tmp_path: Path) -> None:
    with patch.object(r05, "check_solver"):
        app = create_app(tmp_path, solver=tmp_path / "no-ccx")
    with TestClient(app, base_url=BASE) as client:
        initial = client.get(URL)
        client.headers[HEADER] = initial.headers[HEADER]
        update = {
            "token": initial.json()["token"],
            "max_running": 3,
            "paused": True,
            "cpu_threads": 6,
            "memory_mib": 8192,
            "reserve_disk_mib": 1536,
        }
        invalid_budgets: list[dict[str, object]] = [
            {"cpu_threads": 0},
            {"cpu_threads": True},
            {"cpu_threads": 1025},
            {"memory_mib": 0},
            {"memory_mib": "128"},
            {"memory_mib": 1048577},
            {"reserve_disk_mib": -1},
            {"reserve_disk_mib": None},
            {"reserve_disk_mib": 1048577},
            {"used_memory_mib": 0},
            {"path": "/tmp"},
        ]
        for bad in invalid_budgets:
            assert client.patch(URL, json={**update, **bad}).status_code == 422
        assert (
            client.patch(
                URL, json={k: v for k, v in update.items() if k != "memory_mib"}
            ).status_code
            == 422
        )
        duplicate = json.dumps(update)[:-1] + ',"paused":false}'
        assert (
            client.patch(
                URL, content=duplicate, headers={"content-type": "application/json"}
            ).status_code
            == 422
        )
        assert client.patch(URL + "?start=1", json=update).status_code == 422
        assert client.get(URL).json() == initial.json()
        response = client.patch(URL, json=update)
        assert response.status_code == 200
        saved = response.json()
        assert saved["token"] != update["token"]
        assert client.patch(URL, json=update).status_code == 409
        legacy = {"max_running": 1, "paused": True, "token": saved["token"]}
        old = client.patch(URL, json=legacy).json()
        for field in ("cpu_threads", "memory_mib", "reserve_disk_mib"):
            assert saved[field] == old[field] == update[field]
        assert old["max_running"] == 1


def test_priority_is_queue_only_and_requires_original_ticket(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    deck = tmp_path / "synthetic.inp"
    deck.write_bytes(b"synthetic queue fixture")
    monkeypatch.setattr(r05, "INPUTS", {r05.digest(deck)})
    monkeypatch.setattr(r05, "check_solver", lambda solver: None)
    app = create_app(tmp_path / "isolated", solver=tmp_path / "no-ccx", deck=deck)
    queue = "/api/personal/jobs"
    priority = URL + "/priority"
    with (
        patch.object(
            r05, "solve", side_effect=AssertionError("must not launch")
        ) as solve,
        TestClient(app, base_url=BASE) as client,
    ):
        initial = client.get(URL)
        headers = {HEADER: initial.headers[HEADER]}
        paused = client.patch(
            URL,
            json={"max_running": 1, "paused": True, "token": initial.json()["token"]},
            headers=headers,
        ).json()
        jobs = [
            client.post(queue, json={"request_id": rid}, headers=headers).json()
            for rid in ("a", "b", "c")
        ]
        ids = [j["job_id"] for j in jobs]
        status = client.get(URL).json()
        assert status["queued"] == 3 and status["token"] == paused["token"]
        assert [j["job_id"] for j in status["pending"]] == ids
        for item in status["pending"]:
            assert (
                item["cpu_threads"] == 1
                and item["memory_mib"] == 2048
                and item["disk_mib"] == 64
            )
            assert "暂停" in item["reason"]
        assert str(tmp_path) not in json.dumps(status)
        command = {
            "job_id": ids[2],
            "ticket_id": jobs[2]["ticket_id"],
            "action": "up",
            "token": status["token"],
        }
        assert client.post(priority, json=command).status_code == 422
        assert (
            client.post(priority, headers={HEADER: "other"}, json=command).status_code
            == 409
        )
        invalid_moves: list[dict[str, object]] = [
            {"action": "force"},
            {"max_running": 2},
            {"job_id": "../job"},
        ]
        for change in invalid_moves:
            assert (
                client.post(
                    priority, headers=headers, json={**command, **change}
                ).status_code
                == 422
            )
        assert (
            client.post(
                priority,
                headers=headers,
                json={**command, "ticket_id": jobs[0]["ticket_id"]},
            ).status_code
            == 409
        )
        first = client.post(priority, headers=headers, json=command).json()
        assert [p["job_id"] for p in first["pending"]] == [ids[0], ids[2], ids[1]]
        assert client.post(priority, headers=headers, json=command).status_code == 409
        command.update(token=first["token"], action="top")
        top = client.post(priority, headers=headers, json=command).json()
        assert [p["job_id"] for p in top["pending"]] == [ids[2], ids[0], ids[1]]
        for job in jobs:
            assert client.get(queue + "/" + job["job_id"]).json() == job
        cancel = {k: jobs[2][k] for k in ("ticket_id", "request_id", "input_sha256")}
        assert (
            client.post(
                queue + "/" + ids[2] + "/cancel", headers=headers, json=cancel
            ).json()["status"]
            == "canceled"
        )
        assert (
            client.post(
                priority, headers=headers, json={**command, "token": top["token"]}
            ).status_code
            == 409
        )
        low = {
            "max_running": 2,
            "cpu_threads": 8,
            "memory_mib": 256,
            "reserve_disk_mib": 0,
            "paused": False,
            "token": top["token"],
        }
        limited = client.patch(URL, headers=headers, json=low).json()
        assert limited["queued"] == 2 and all(
            "超过上限，至少需要 2048 MiB 内存" in j["reason"]
            for j in limited["pending"]
        )
        assert not solve.called
    assert not solve.called
