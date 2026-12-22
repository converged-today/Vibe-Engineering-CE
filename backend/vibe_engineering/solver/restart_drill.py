"""第 05 章 §7。单自由度断点演练，独立于实算、工程备份和结果采信。"""

import json
import math
import platform
import sqlite3
import sys
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from vibe_engineering.workspace.project import ProjectStore
from vibe_engineering.workspace.project_files import entry, transaction

from .jobs import _now
from .model_paths import Digest

ADAPTER = "drill.verlet/1"
INPUT = {
    "mass_kg": 1,
    "stiffness_n_m": 100,
    "x0_m": 0.01,
    "v0_m_s": 0,
    "dt_s": 0.001,
    "steps": 500,
}
CUTS = (100, 250)
type Identifier = Annotated[
    str,
    Field(
        pattern=r"^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$"
    ),
]
type Data = dict[str, Any]


class History(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class Begin(History):
    request_id: Identifier
    confirmed: Literal[True]


class Resume(Begin):
    attempt_id: Identifier
    input_sha256: Digest
    checkpoint_sha256: Digest
    step: int


def _digest(value: object) -> str:
    return sha256(
        json.dumps(
            value, sort_keys=True, allow_nan=False, separators=(",", ":")
        ).encode()
    ).hexdigest()


def _runtime() -> str:
    return _digest(
        [
            ADAPTER,
            sys.implementation.name,
            list(sys.version_info[:3]),
            sys.platform,
            platform.machine(),
        ]
    )


def _integrate(start: int, end: int, x: float, v: float) -> Data:
    """Velocity Verlet。检查点位移和速度均处于完整时间步。"""
    k = INPUT["stiffness_n_m"] / INPUT["mass_kg"]
    dt = INPUT["dt_s"]
    for _ in range(start, end):
        v -= 0.5 * dt * k * x
        x += dt * v
        v -= 0.5 * dt * k * x
    return {"step": end, "x_m": x, "v_m_s": v}


def _attempt(project: str, cmd: Begin, parent: Data | None) -> Data:
    attempt: Data = {
        "project_id": project,
        "adapter": ADAPTER,
        "runtime_sha256": _runtime(),
        "input_sha256": _digest(INPUT),
        "attempt_id": str(uuid4()),
        "created_at": _now(),
        "command": cmd.model_dump(),
    }
    if not isinstance(cmd, Resume):
        attempt["status"] = "interrupted"
        points = []
        step, x, v = 0, INPUT["x0_m"], INPUT["v0_m_s"]
        for cut in CUTS:
            state = _integrate(step, cut, x, v)
            step, x, v = state["step"], state["x_m"], state["v_m_s"]
            points.append({**state, "checkpoint_sha256": _digest([attempt, state])})
        attempt["checkpoints"] = points
        return attempt
    if (
        not parent
        or parent["status"] != "interrupted"
        or parent["attempt_id"] != cmd.attempt_id
        or parent["input_sha256"] != cmd.input_sha256
    ):
        raise ValueError
    (point,) = [
        p
        for p in parent["checkpoints"]
        if p["step"] == cmd.step and p["checkpoint_sha256"] == cmd.checkpoint_sha256
    ]
    attempt["status"] = "completed"
    attempt["result"] = _integrate(
        cmd.step, int(INPUT["steps"]), point["x_m"], point["v_m_s"]
    )
    return attempt


def _verify(state: Data, step: int) -> None:
    # 固定零初速振子的 Verlet 离散解。核验任一步无需重走已经完成的时间步。
    omega = math.sqrt(INPUT["stiffness_n_m"] / INPUT["mass_kg"])
    half = omega * INPUT["dt_s"] / 2
    phase = 2 * step * math.asin(half)
    x = INPUT["x0_m"] * math.cos(phase)
    v = -INPUT["x0_m"] * omega * math.sqrt(1 - half**2) * math.sin(phase)
    if (
        state["step"] != step
        or not math.isclose(x, state["x_m"], abs_tol=1e-14, rel_tol=0)
        or not math.isclose(v, state["v_m_s"], abs_tol=1e-14, rel_tol=0)
    ):
        raise ValueError


def _read(db: sqlite3.Connection, project: str, key: str) -> Data:
    row = db.execute(
        "SELECT body, checksum, request, parent, step FROM attempts WHERE project=? AND id=?",
        (project, key),
    ).fetchone()
    if row is None:
        raise ValueError
    body, checksum, request, parent, step = row
    if not isinstance(body, bytes) or sha256(body).digest() != checksum:
        raise ValueError
    a: Data = json.loads(body)
    if (
        a["project_id"] != project
        or a["attempt_id"] != key
        or a["command"]["request_id"] != request
        or a["command"].get("attempt_id") != parent
        or a["command"].get("step") != step
        or a["adapter"] != ADAPTER
        or a["runtime_sha256"] != _runtime()
        or a["input_sha256"] != _digest(INPUT)
    ):
        raise ValueError
    if a["status"] == "interrupted":
        Begin.model_validate(a["command"])
        context = {k: v for k, v in a.items() if k != "checkpoints"}
        if len(a["checkpoints"]) != len(CUTS):
            raise ValueError
        for point, cut in zip(a["checkpoints"], CUTS, strict=True):
            state = {k: point[k] for k in ("step", "x_m", "v_m_s")}
            _verify(state, cut)
            if _digest(point) != _digest(
                {**state, "checkpoint_sha256": _digest([context, state])}
            ):
                raise ValueError
    elif a["status"] == "completed":
        Resume.model_validate(a["command"])
        _verify(a["result"], int(INPUT["steps"]))
    else:
        raise ValueError
    return a


def _chain(db: sqlite3.Connection, project: str, key: str) -> Data:
    parent = _read(db, project, key)
    if parent["status"] != "interrupted":
        raise ValueError
    children = []
    for child, step in db.execute(
        "SELECT id,step FROM attempts WHERE project=? AND parent=? ORDER BY rowid",
        (project, key),
    ):
        a = _read(db, project, child)
        cmd = Resume.model_validate(a["command"])
        if (
            cmd.attempt_id != key
            or step != cmd.step
            or cmd.input_sha256 != parent["input_sha256"]
            or not any(
                p["step"] == cmd.step
                and p["checkpoint_sha256"] == cmd.checkpoint_sha256
                for p in parent["checkpoints"]
            )
        ):
            raise ValueError
        children.append(a)
    return {"original": parent, "continuations": children}


def control(workspace: Path, project: str, cmd: History) -> Data:
    """一次确认只写入一份新尝试；同号重送读取原链，不覆盖原尝试。"""
    path = workspace.resolve() / "restart-drill.sqlite3"
    write = isinstance(cmd, Begin)
    result: Data = {
        "project_id": project,
        "adapter": ADAPTER,
        "input": INPUT,
        "items": [],
    }
    with ProjectStore(workspace)._open(expected_id=project, write=write):
        if not write and entry(path) is None:
            return result
        with transaction(path, mode="rwc" if write else "query") as db:
            if isinstance(cmd, Begin):
                db.execute("""CREATE TABLE IF NOT EXISTS attempts(
                   id TEXT PRIMARY KEY, project TEXT NOT NULL, request TEXT NOT NULL,
                   parent TEXT, step INTEGER, body BLOB NOT NULL, checksum BLOB NOT NULL,
                   UNIQUE(project, request), UNIQUE(project,parent,step))""")
                row = db.execute(
                    "SELECT id FROM attempts WHERE project=? AND request=?",
                    (project, cmd.request_id),
                ).fetchone()
                if row:
                    saved = _read(db, project, row[0])
                    if saved["command"] != cmd.model_dump():
                        raise ValueError
                    key = saved["command"].get("attempt_id", row[0])
                else:
                    parent = None
                    step = None
                    if isinstance(cmd, Resume):
                        chain = _chain(db, project, cmd.attempt_id)
                        parent = chain["original"]
                        if any(
                            a["command"]["step"] == cmd.step
                            for a in chain["continuations"]
                        ):
                            raise ValueError("此检查点已有续算尝试，请刷新。")
                        step = cmd.step
                    a = _attempt(project, cmd, parent)
                    raw = json.dumps(a, allow_nan=False).encode()
                    db.execute(
                        "INSERT INTO attempts VALUES(?,?,?,?,?,?,?)",
                        (
                            a["attempt_id"],
                            project,
                            cmd.request_id,
                            parent["attempt_id"] if parent else None,
                            step,
                            raw,
                            sha256(raw).digest(),
                        ),
                    )
                    key = parent["attempt_id"] if parent else a["attempt_id"]
                result["items"] = [_chain(db, project, key)]
            else:
                keys = db.execute(
                    "SELECT id FROM attempts WHERE project=? AND parent IS NULL ORDER BY rowid DESC LIMIT 20",
                    (project,),
                )
                result["items"] = [_chain(db, project, row[0]) for row in keys]
    return result
