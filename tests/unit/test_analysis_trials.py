"""AC-044、049。隔离的合成原件与回执验证，不启动任何求解器。"""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from vibe_engineering.workspace.analysis_trials import TrialStore
from vibe_engineering.workspace.project import ProjectStore

type Data = dict[str, Any]
SCOPE = {
    "project_id": "p",
    "system_id": "s",
    "object_id": "part",
    "analysis_id": "a",
    "analysis": "harmonic",
    "case_id": "c",
    "revision": "V1",
    "snapshot_id": "snap1",
}
INPUT = "a" * 64


def _unused(_: Data) -> Data:
    pytest.fail("不应再次调用模拟函数")


def test_roundtrip_and_replay(tmp_path: Path) -> None:
    store = TrialStore(tmp_path)
    assert store.list_tickets(SCOPE) == []
    with pytest.raises(KeyError):
        store.read("ticket-" + "1" * 32)
    assert not store.folder.exists()
    freeze = store.freeze(SCOPE, {"freq": [2.5, 30.0]}, INPUT)
    key = freeze["freeze_id"]

    def simulate(frozen: Data) -> Data:
        assert frozen == freeze
        frozen["params"]["freq"].clear()
        return {"unit": "Hz", "samples": [2.5, 30.0]}

    ticket = store.submit(key, INPUT, "first", simulate)
    assert ticket == {
        **freeze,
        "ticket_id": ticket["ticket_id"],
        "run_id": ticket["run_id"],
        "request_id": "first",
        "raw": {"samples": [2.5, 30.0], "unit": "Hz"},
        "output_sha256": sha256(b'{"samples":[2.5,30.0],"unit":"Hz"}').hexdigest(),
    }
    assert ticket["params"] == {"freq": [2.5, 30.0]}
    store = TrialStore(tmp_path)
    assert store.get(key) == freeze
    assert (
        store.read(ticket["ticket_id"])
        == store.submit(key, INPUT, "first", _unused)
        == ticket
    )
    assert store.list_tickets(SCOPE) == [
        {k: v for k, v in ticket.items() if k not in ("raw", "params")}
    ]
    with pytest.raises(ValueError):
        store.submit(key, "b" * 64, "first", _unused)
    other = store.freeze(SCOPE, freeze["params"], INPUT)
    with pytest.raises(ValueError):
        store.submit(other["freeze_id"], INPUT, "first", _unused)
    second = store.submit(key, INPUT, "second", simulate)
    assert (
        second["ticket_id"] != ticket["ticket_id"]
        and second["run_id"] != ticket["run_id"]
    )
    assert [t["request_id"] for t in store.list_tickets(SCOPE)] == ["second", "first"]
    assert ProjectStore(tmp_path).snapshot() == (0, None, None, 0)
    assert not (tmp_path / "data").exists()


def test_concurrent_freeze_and_resend(tmp_path: Path) -> None:
    calls = []

    def simulate(value: Data) -> Data:
        calls.append(value)
        return {"heat": 20.0}

    scope = SCOPE | {"analysis": "steady_heat", "revision": "", "snapshot_id": ""}
    with ThreadPoolExecutor(max_workers=6) as pool:
        frozen = list(
            pool.map(
                lambda i: TrialStore(tmp_path).freeze(scope, {"x": i}, INPUT), range(6)
            )
        )
        assert len({f["freeze_id"] for f in frozen}) == 6
        tickets = list(
            pool.map(
                lambda _: TrialStore(tmp_path).submit(
                    frozen[0]["freeze_id"], INPUT, "key", simulate
                ),
                range(6),
            )
        )
    assert tickets == [tickets[0]] * 6 and calls == [frozen[0]]


def test_scope_history_and_bound(tmp_path: Path) -> None:
    store = TrialStore(tmp_path)

    def add(scope: Data, key: str) -> None:
        frozen = store.freeze(scope, {}, INPUT)
        store.submit(frozen["freeze_id"], INPUT, key, lambda _: {"x": 1})

    add(SCOPE, "initial")
    for name in SCOPE:
        add(SCOPE | {name: "steady_heat" if name == "analysis" else "other"}, name)
    assert [t["request_id"] for t in store.list_tickets(SCOPE)] == ["initial"]
    history = store.list_tickets(SCOPE, include_history=True)
    assert [t["request_id"] for t in history] == ["snapshot_id", "revision", "initial"]
    assert history[1]["scope"] == SCOPE | {"revision": "other"}
    for i in range(100):
        add(SCOPE, str(i))
    assert [
        t["request_id"] for t in store.list_tickets(SCOPE, include_history=True)
    ] == [str(i) for i in reversed(range(100))]


def test_invalid_input_and_simulator_rollback(tmp_path: Path) -> None:
    store = TrialStore(tmp_path)
    for scope in (
        SCOPE | {"analysis": "modal"},
        SCOPE | {"extra": "field"},
        SCOPE | {"object_id": " "},
        {},
    ):
        with pytest.raises(ValueError):
            store.freeze(scope, {}, INPUT)
    with pytest.raises(ValueError):
        store.freeze(SCOPE, {"mass": float("nan")}, INPUT)
    with pytest.raises(ValueError):
        store.freeze(SCOPE, {}, INPUT.upper())
    with pytest.raises(ValueError):
        store.read("../../anything")
    assert not store.folder.exists()
    key = store.freeze(SCOPE, {}, INPUT)["freeze_id"]
    for request in ("", "not valid", "long" * 33):
        with pytest.raises(ValueError):
            store.submit(key, INPUT, request, _unused)
    with pytest.raises(ValueError):
        store.submit(key, INPUT, "first", lambda _: {"oversize": "x" * 1048576})
    with pytest.raises(ValueError):
        store.submit(key, INPUT, "first", lambda _: {"value": float("inf")})

    def fail(_: Data) -> Data:
        raise ValueError("输入未覆盖")

    with pytest.raises(ValueError, match="输入未覆盖"):
        store.submit(key, INPUT, "first", fail)
    assert store.list_tickets(SCOPE) == []
    assert store.submit(key, INPUT, "first", lambda _: {"ok": 1})["raw"] == {"ok": 1}


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE frozen SET body=x'7b7d'",
        "DELETE FROM frozen",
        "UPDATE ticket SET raw=x'7b7d'",
        "UPDATE ticket SET run_id='run-00000000000000000000000000000000'",
        "UPDATE ticket SET request_id='changed'",
        "UPDATE ticket SET digest=zeroblob(32)",
    ],
)
def test_damage_blocks_replay_and_read(tmp_path: Path, statement: str) -> None:
    store = TrialStore(tmp_path)
    key = store.freeze(SCOPE, {}, INPUT)["freeze_id"]
    ticket = store.submit(key, INPUT, "first", lambda _: {"source": "test"})
    with closing(sqlite3.connect(store.folder / "archive.sqlite")) as db, db:
        db.execute(statement)
    with pytest.raises(OSError):
        store.read(ticket["ticket_id"])
    with pytest.raises(OSError):
        store.list_tickets(SCOPE)
    with pytest.raises(OSError):
        store.submit(key, INPUT, "first", _unused)


def test_directory_and_sidecar_guard(tmp_path: Path) -> None:
    store = TrialStore(tmp_path)
    outside = tmp_path / "external"
    outside.mkdir()
    try:
        store.folder.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("当前测试环境无法创建符号链接")
    with pytest.raises(OSError):
        store.freeze(SCOPE, {}, INPUT)
    assert not list(outside.iterdir())
    store.folder.unlink()
    freeze = store.freeze(SCOPE, {}, INPUT)
    path = store.folder / "archive.sqlite"
    (store.folder / "archive.sqlite-journal").symlink_to(outside / "file")
    with pytest.raises(OSError):
        store.submit(freeze["freeze_id"], INPUT, "first", _unused)
    (store.folder / "archive.sqlite-journal").unlink()
    (outside / "file").hardlink_to(path)
    with pytest.raises(OSError):
        store.get(freeze["freeze_id"])
