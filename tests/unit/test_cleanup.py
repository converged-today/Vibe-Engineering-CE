"""第 08 章 AC-072。只使用 tmp_path 内的合成工程，与中断发布留下的会话对象。"""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from threading import Event
from typing import Any

import pytest
from fastapi.testclient import TestClient
from test_project_objects import _state
from vibe_engineering.api.app import create_app
from vibe_engineering.workspace import cleanup
from vibe_engineering.workspace.project import ProjectStore, ResyncRequired
from vibe_engineering.workspace.project_state import encode_state

URL = "/api/personal/cleanup/"
type Data = dict[str, Any]


def _body(key: str, **values: Any) -> bytes:
    state = _state()
    state["states"]["a"].update(description=key, **values)
    return encode_state(state)


def _setup(root: Path) -> tuple[ProjectStore, str]:
    project = ProjectStore(root / "project")
    project.save(0, _body("original"), "initial")
    project_id = project.snapshot()[2]
    assert project_id
    return project, project_id


def _orphan(project: ProjectStore, body: bytes) -> Path:
    # 模拟发布之后、SQLite 登记之前中断；不将夹具放在个人工作区。
    with project._open(write=True):
        return project.files.location(project.files.publish(body))


def test_confirm_protects_new_report_history_and_new_objects(tmp_path: Path) -> None:
    project, project_id = _setup(tmp_path)
    original = _body("original")
    assert project.save(1, original, "repeat") == 2
    temporary = _body("temporary")
    lost = _orphan(project, temporary)
    referenced = _orphan(project, _body("report"))
    registered = _orphan(project, _body("resume"))
    session = project.files.staging / ("session-" + "a" * 64 + ".part")
    session.write_bytes(temporary)
    keep = [session]
    for directory in ("data/cad", "jobs", "archive"):
        path = project.root / directory / sha256(temporary).hexdigest()
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(temporary)
        keep.append(path)
    app = create_app(project.root, agent_home=tmp_path / "agent")
    with TestClient(app, base_url="http://localhost") as client:
        session_info = client.get("/api/personal/session")
        headers = {
            k: session_info.headers[k] for k in ("x-ve-workspace", "x-ve-project-id")
        }

        def post(op: str, data: Data) -> Data:
            response = client.post(URL + op, json=data, headers=headers)
            assert response.status_code == 200, response.text
            return dict(response.json())

        preview = post("preview", {"revision": 2})
        assert preview["project_id"] == project_id and preview["revision"] == 2
        assert preview["protected"] == preview["staged"] == 1 and not preview["skipped"]
        assert preview["candidates"] == sorted(
            [
                {
                    "sha256": sha256(p.read_bytes()).hexdigest(),
                    "bytes": p.stat().st_size,
                }
                for p in (lost, referenced, registered)
            ],
            key=lambda r: str(r["sha256"]),
        )
        assert preview["bytes"] == sum(r["bytes"] for r in preview["candidates"])
        assert "temporary" not in str(preview)
        later = _orphan(project, _body("created after preview"))
        assert project.save(2, registered.read_bytes(), "resume") == 3
        digest = sha256(referenced.read_bytes()).hexdigest()
        fixed = {
            "report": {"locked": True, "evidence": {"attachments": [{"hash": digest}]}}
        }
        assert project.save(3, _body("locked", lib={"docs": fixed}), "report") == 4
        assert project.save(4, original, "back") == 5
        command = {"preview_id": preview["preview_id"], "confirmed": True}
        response = post("confirm", command)
        assert response == {
            "project_id": project_id,
            "revision": 5,
            "preview_id": preview["preview_id"],
            "removed": 1,
            "skipped": 2,
            "bytes": len(temporary),
        }
        assert post("confirm", command) == response
        assert not lost.exists() and all(p.read_bytes() == temporary for p in keep)
        assert all(p.exists() for p in (registered, referenced, later))
        assert project.read(1) == (1, original) and project.read() == (5, original)
        assert project.receipt("report") and project.events(0, 10)["cursor"] == 5
        again = post("preview", {"revision": 5})
        assert again["protected"] == 4 and len(again["candidates"]) == 1


def test_headers_confirmation_and_ephemeral_preview(tmp_path: Path) -> None:
    project, project_id = _setup(tmp_path)
    orphan = _orphan(project, _body("not authorized"))
    with TestClient(
        create_app(project.root, agent_home=tmp_path / "agent"),
        base_url="http://localhost",
    ) as c:
        workspace = c.get("/api/personal/session").headers["x-ve-workspace"]
        headers = {"x-ve-project-id": project_id, "x-ve-workspace": workspace}

        def post(
            data: Data, status: int, auth: dict[str, str] = headers, op: str = "confirm"
        ) -> Data:
            response = c.post(URL + op, headers=auth, json=data)
            assert response.status_code == status, response.text
            return dict(response.json())

        post({"revision": 2}, 409, op="preview")
        post({"revision": True}, 422, op="preview")
        post({"revision": 1, "file": "x"}, 422, op="preview")
        preview = post({"revision": 1}, 200, op="preview")
        command = {"preview_id": preview["preview_id"], "confirmed": True}
        for name, value in headers.items():
            post(command, 409, {name: value})
            post(command, 409, headers | {name: "foreign"})
        post(command | {"confirmed": 1}, 422)
        post(command | {"confirmed": False}, 422)
        post(command | {"candidates": preview["candidates"]}, 422)
        post(command | {"preview_id": "cleanup-" + "a" * 32}, 409)
        post(command | {"preview_id": "../bad"}, 422)
        assert (
            c.post(URL + "confirm", content=b"x" * 1025, headers=headers).status_code
            == 413
        )
        assert (
            c.post(
                URL + "preview", content=b'{"revision":1,"revision":1}', headers=headers
            ).status_code
            == 422
        )
    with TestClient(
        create_app(project.root, agent_home=tmp_path / "agent"),
        base_url="http://localhost",
    ) as restarted:
        assert (
            restarted.post(URL + "confirm", headers=headers, json=command).status_code
            == 409
        )
    assert orphan.is_file()


def test_indirect_references_created_after_preview(tmp_path: Path) -> None:
    project, owner = _setup(tmp_path)
    tool = cleanup.Cleanup(project)
    attachment = _orphan(project, _body("linked"))
    orphan = _orphan(project, _body("unused"))
    preview = tool.preview(owner, 1)
    assert len(preview["candidates"]) == 2
    child = sha256(attachment.read_bytes()).hexdigest().upper()
    report = _orphan(project, _body("report", evidence={"hash": child}))
    project.save(1, _body("new", report=sha256(report.read_bytes()).hexdigest()))
    receipt = tool.confirm(owner, preview["preview_id"])
    assert receipt["skipped"] == receipt["removed"] == 1
    assert not orphan.exists() and attachment.exists() and report.exists()
    assert tool.preview(owner, 2)["candidates"] == []


def test_changed_digest_identity_links_and_invalid_format(tmp_path: Path) -> None:
    project, owner = _setup(tmp_path)
    tool = cleanup.Cleanup(project)
    invalid = _orphan(project, b"not a session")
    changed = _orphan(project, _body("different bytes"))
    moved = _orphan(project, _body("same bytes"))
    linked = _orphan(project, _body("linked"))
    absent = _orphan(project, _body("absent"))
    outside = tmp_path / "unrelated"
    outside.write_bytes(linked.read_bytes())
    preview = tool.preview(owner, 1)
    assert preview["skipped"] == 1 and len(preview["candidates"]) == 4
    moved.rename(tmp_path / "moved")
    moved.write_bytes((tmp_path / "moved").read_bytes())
    wrong = b"x" * changed.stat().st_size
    changed.write_bytes(wrong)
    absent.unlink()
    linked.unlink()
    try:
        linked.symlink_to(outside)
    except OSError:
        linked.hardlink_to(outside)
    receipt = tool.confirm(owner, preview["preview_id"])
    assert receipt["skipped"] == 4 and receipt["bytes"] == receipt["removed"] == 0
    assert changed.read_bytes() == wrong and moved.is_file() and invalid.is_file()
    assert linked.read_bytes() == outside.read_bytes()


@pytest.mark.parametrize("damage", ["object", "gap", "identity", "expired"])
def test_damaged_history_prevents_removal(
    tmp_path: Path, damage: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    project, owner = _setup(tmp_path)
    project.save(1, _body("new"))
    tool = cleanup.Cleanup(project)
    orphan = _orphan(project, _body("candidate"))
    key = tool.preview(owner, 2)["preview_id"]
    if damage == "object":
        project.files.location(sha256(_body("original")).hexdigest()).write_bytes(b"x")
    elif damage == "gap":
        with closing(sqlite3.connect(project.files.database)) as db, db:
            db.execute("DELETE FROM checkpoint WHERE revision=1")
    elif damage == "expired":
        monkeypatch.setattr(cleanup, "monotonic", lambda: 1e30)
    else:
        owner = "other"
    with pytest.raises((ResyncRequired, OSError)):
        tool.confirm(owner, key)
    assert orphan.is_file()


def test_writer_lock_and_simultaneous_confirmations(tmp_path: Path) -> None:
    project, owner = _setup(tmp_path)
    tool = cleanup.Cleanup(project)
    body = _body("in flight")
    candidate = _orphan(project, body)
    other = _orphan(project, _body("unused"))
    preview = tool.preview(owner, 1)["preview_id"]
    started = Event()

    def confirm() -> Data:
        started.set()
        return tool.confirm(owner, preview)

    with ThreadPoolExecutor(max_workers=2) as executor:
        with project._open(write=True) as writer:
            first = executor.submit(confirm)
            assert started.wait(5)
            assert writer.save(1, body, "second") == 2
            second = executor.submit(confirm)
        receipt = first.result(timeout=5)
        assert receipt == second.result(timeout=5)
    assert receipt["skipped"] == receipt["removed"] == 1
    assert candidate.read_bytes() == body and not other.exists()
    assert project.read() == (2, body)
