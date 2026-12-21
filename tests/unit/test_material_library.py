"""AC-030 个人材料修订与静力赋材、工程保存、旧运行的隔离。"""

import json
import os
import re
import sqlite3
import stat
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from threading import Barrier
from typing import Any

import pytest
from fastapi.testclient import TestClient
from vibe_engineering.api import material_library as library
from vibe_engineering.api.app import create_app
from vibe_engineering.solver.statics_schema import Conditions
from vibe_engineering.workspace.project_files import MAX_BODY_BYTES

URL = "/api/personal/materials"
SESSION = "/api/personal/session"
DB = Path("personal-materials/library.sqlite")
STEEL = {
    "name": "钢 A",
    "source": "内置参考 · V1 · 结构钢",
    "young_mpa": 205000,
    "poisson": 0.28,
    "density_kg_m3": 7870,
}
ALLOY: dict[str, Any] = {
    "name": "合金 B",
    "source": "自定义",
    "curve": [
        {"temperature_c": 0, "young_mpa": 120000, "poisson": 0, "density_kg_m3": 3000},
        {"temperature_c": 100, "young_mpa": 80000, "poisson": 0, "density_kg_m3": 2000},
    ],
}
CREATE = {"material": STEEL}
UPDATE = {"id": "1" * 16, "revision": 1, **CREATE}


def _client(workspace: Path) -> TestClient:
    return TestClient(create_app(workspace), base_url="http://127.0.0.1:8765")


def test_history_and_assignment_are_distinct(tmp_path: Path) -> None:
    root = tmp_path / "本机"
    with _client(root) as client:
        session = client.get(SESSION)
        assert session.headers["X-VE-Material-Library"] == "1"
        empty = client.get(URL)
        assert empty.json() == {"items": []}
        assert empty.headers["cache-control"] == "no-store"
        assert not root.exists()
        first = client.post(URL, json=CREATE).json()
        assert re.fullmatch("[0-9a-f]{16}", first["id"])
        assert first == {**CREATE, "revision": 1, "id": first["id"]}
        other = client.post(URL, json={"material": ALLOY}).json()
        assert other["id"] != first["id"] and other["revision"] == 1
        assert other["material"] == ALLOY
        rule = Conditions.model_validate(
            {
                "mesh_id": "a" * 64,
                "candidate_sha256": "0" * 64,
                "confirmed": True,
                "materials": [{"body": 1, **other["material"]}],
                "temperature_c": 50,
                "support_faces": [1],
                "loads": [],
                "gravity": {"direction": [0, 0, 1], "acceleration_m_s2": -9.81},
            }
        )
        system = {
            "nodes": [{"id": "engine", "statics": rule.model_dump(mode="json")}],
            "runs": [{"id": "R1", "input": rule.model_dump(mode="json")}],
            "enabled": {},
            "cadVersions": [],
        }
        state = {
            "index": "ice",
            "catalog": [["project", "项目"]],
            "states": {"ice": system},
            "systems": [["ice", "project", "总成", "ICE", "model"]],
        }
        assert client.put(
            SESSION, json={"expected_revision": 0, "state": state}
        ).is_success
        before = client.get(SESSION).json()
        revised = {**other, "material": {**ALLOY, "name": "新修订 B2"}}
        result = client.post(URL, json=revised)
        assert result.status_code == 200
        assert result.json() == {**revised, "revision": 2}
        assert client.post(URL, json=revised).status_code == 409
        assert client.post(URL, json=UPDATE).status_code == 409
    with _client(root) as restart:
        assert restart.get(URL).json() == {"items": [first, other, result.json()]}
        assert restart.get(SESSION).json() == before == {"revision": 1, "state": state}
        backup = restart.post("/api/personal/portable/export", json={"state": system})
        assert backup.status_code == 200
    with _client(tmp_path / "恢复") as restored:
        imported = restored.post(
            "/api/personal/portable/import", content=backup.content
        )
        assert imported.json() == {"state": system}
        assert restored.get(URL).json() == {"items": []}


def test_origin_workspace_and_shape_guards(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    with _client(root) as client:
        assert (
            client.post(
                URL, json=CREATE, headers={"Origin": "http://localhost:9999"}
            ).status_code
            == 403
        )
        for method in ("GET", "POST"):
            assert (
                client.request(
                    method, URL, headers={"X-VE-Workspace": "old"}
                ).status_code
                == 409
            )
            assert client.request(method, URL + "?file=x").status_code == 422
        assert client.post(URL, json=UPDATE).status_code == 409
        assert client.post(URL, content=b"{}").status_code == 422
        headers = {"content-type": "application/json"}
        assert (
            client.post(
                URL, headers=headers, content=b" " * (MAX_BODY_BYTES + 1)
            ).status_code
            == 413
        )
        steel = json.dumps(STEEL)
        invalid: list[str | bytes] = [
            b"\xff",
            b"[]",
            b"{",
            b'{"material":{}}',
            '{"material":' + steel + ',"material":' + steel + "}",
            '{"material":' + steel.replace("205000", "NaN") + "}",
            '{"material":' + steel.replace("7870", "1e10000") + "}",
            '{"material":' + steel.replace("7870", '1, "density_kg_m3":7870') + "}",
        ]
        for content in invalid:
            assert client.post(URL, content=content, headers=headers).status_code == 422
        assert not root.exists()


@pytest.mark.parametrize(
    "request_body",
    [
        {**CREATE, "id": UPDATE["id"]},
        {**CREATE, "revision": 1},
        {**CREATE, "id": None, "revision": None},
        {**CREATE, "run": True},
        {**UPDATE, "revision": True},
        {**UPDATE, "revision": "2"},
        {**UPDATE, "revision": 0},
        {**UPDATE, "id": "../../source.txt"},
        {**UPDATE, "id": "A" * 16},
    ],
)
def test_revision_requires_pair(tmp_path: Path, request_body: dict[str, Any]) -> None:
    with _client(tmp_path / "lib") as client:
        assert client.post(URL, json=request_body).status_code == 422
    assert not (tmp_path / "lib").exists()


@pytest.mark.parametrize(
    "changes",
    [
        {"body": 1},
        {"name": " "},
        {"source": "钢\n1"},
        {"source": None},
        {"density_kg_m3": None},
        {"density_kg_m3": -1},
        {"young_mpa": 0},
        {"young_mpa": "200000"},
        {"poisson": True},
        {"poisson": 0.5},
        {"curve": ALLOY["curve"]},
        {"confirmed": True},
    ],
)
def test_invalid_constants(tmp_path: Path, changes: dict[str, Any]) -> None:
    with _client(tmp_path) as client:
        res = client.post(URL, json={"material": {**STEEL, **changes}})
        assert res.status_code == 422 and res.json()["detail"]
    assert not (tmp_path / DB).exists()


def test_curve_points(tmp_path: Path) -> None:
    a, b = ALLOY["curve"]
    no_density = [{k: v for k, v in p.items() if k != "density_kg_m3"} for p in (a, b)]
    with _client(tmp_path) as client:
        for curve in (
            [a],
            [b, a],
            [a, a],
            [a, no_density[1]],
            [a, {**b, "poisson": None}],
        ):
            assert (
                client.post(
                    URL, json={"material": {**ALLOY, "curve": curve}}
                ).status_code
                == 422
            )
        dry = {**ALLOY, "curve": no_density}
        assert client.post(URL, json={"material": dry}).json()["material"] == dry
        assert len(client.get(URL).json()["items"]) == 1


@pytest.mark.parametrize("replacement", [None, 0, 2])
def test_concurrent_journal_removal_rechecks_only_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, replacement: int | None
) -> None:
    with _client(tmp_path) as client:
        first = client.post(URL, json=CREATE).json()
        database = tmp_path / DB
        journal = database.with_name(database.name + "-journal")
        original = Path.lstat
        calls = 0

        def during_commit(path: Path) -> os.stat_result:
            nonlocal calls
            if path != journal:
                return original(path)
            calls += 1
            links = 0 if calls == 1 else replacement
            if links is None:
                raise FileNotFoundError
            fields = list(original(database))
            fields[stat.ST_NLINK] = links
            return os.stat_result(fields)

        with monkeypatch.context() as patch:
            patch.setattr(Path, "lstat", during_commit)
            response = client.post(URL, json=first)
        assert calls == 2
        assert response.status_code == (200 if replacement is None else 503)
        items = client.get(URL).json()["items"]
        assert items == (
            [first, {**first, "revision": 2}] if replacement is None else [first]
        )


def test_multiple_writers(tmp_path: Path) -> None:
    root = tmp_path / "shared"
    gate = Barrier(4)

    def post(body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        with _client(root) as client:
            gate.wait(timeout=15)
            response = client.post(URL, json=body)
            return response.status_code, response.json()

    with ThreadPoolExecutor(max_workers=4) as pool:
        created = list(pool.map(post, [CREATE] * 4))
        assert all(code == 200 for code, _ in created)
        ids = {item["id"] for _, item in created}
        assert len(ids) == 4
        old = created[0][1]
        revised = list(
            pool.map(
                post, [{**old, "material": {**STEEL, "name": str(i)}} for i in range(4)]
            )
        )
    assert sorted(code for code, _ in revised) == [200, 409, 409, 409]
    with _client(root) as client:
        items = client.get(URL).json()["items"]
        assert len(items) == 5 and {item["id"] for item in items} == ids
        winner = next(item for code, item in revised if code == 200)
        assert (
            items[-1] == winner
            and winner["id"] == old["id"]
            and winner["revision"] == 2
        )


def test_capacity_and_rollback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _client(tmp_path) as client:
        first = client.post(URL, json=CREATE).json()
        with monkeypatch.context() as m:
            m.setattr(library, "_MAX_REVISIONS", 1)
            assert client.post(URL, json=first).status_code == 413
        with monkeypatch.context() as m:
            m.setattr(library, "_MAX_BYTES", 300)
            assert client.post(URL, json=first).status_code == 413
        append = library._append

        def fail(db: sqlite3.Connection, request: library._Copy) -> library._Item:
            append(db, request)
            raise OSError("写后提交失败")

        with monkeypatch.context() as m:
            m.setattr(library, "_append", fail)
            assert client.post(URL, json=first).status_code == 503
        assert client.get(URL).json() == {"items": [first]}
        assert client.post(URL, json=first).json()["revision"] == 2


@pytest.mark.parametrize(
    "fault",
    [
        "missing",
        "truncated",
        "checksum",
        "skip",
        "schema",
        "invalid",
        "wrong_folder_type",
    ],
)
def test_refuse_corrupt_store(tmp_path: Path, fault: str) -> None:
    db = tmp_path / DB
    with _client(tmp_path) as client:
        first = client.post(URL, json=CREATE).json()
        if fault == "missing":
            db.unlink()
        elif fault == "truncated":
            db.write_bytes(b"SQLite")
        elif fault == "wrong_folder_type":
            db.unlink()
            db.parent.rmdir()
            db.parent.write_bytes(b"not a directory")
        else:
            with closing(sqlite3.connect(db)) as connection, connection:
                if fault == "schema":
                    connection.execute("CREATE TABLE unmanaged(x)")
                else:
                    if fault == "skip":
                        first["revision"] = 2
                    if fault == "invalid":
                        first["material"]["body"] = 7
                    body = json.dumps([first]).encode()
                    digest = b"-" * 32 if fault == "checksum" else sha256(body).digest()
                    connection.execute(
                        "UPDATE library_v1 SET body=?,digest=?", (body, digest)
                    )
        before = {f: f.read_bytes() for f in tmp_path.rglob("*") if f.is_file()}
        for response in (client.get(URL), client.post(URL, json=CREATE)):
            assert response.status_code == 503
        assert {f: f.read_bytes() for f in tmp_path.rglob("*") if f.is_file()} == before


def test_reject_linked_database(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    with _client(root) as client:
        assert client.post(URL, json=CREATE).status_code == 200
        db = root / DB
        saved = db.read_bytes()
        try:
            (tmp_path / "alias").hardlink_to(db)
        except OSError:
            pytest.skip("当前环境禁止建立测试硬链接")
        assert (
            client.get(URL).status_code
            == client.post(URL, json=CREATE).status_code
            == 503
        )
        assert db.read_bytes() == saved
