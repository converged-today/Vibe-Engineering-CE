"""第 07 章。仅在首次登记前核对项目启用状态。已登记的重送仍可只读查票。"""

import sqlite3
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import HTTPException, Request

from vibe_engineering.workspace.project import ProjectStore, ResyncRequired
from vibe_engineering.workspace.project_state import decode


@contextmanager
def solver_access(workspace: Path, request: Request) -> Iterator[None]:
    with saved_system(workspace, request):
        yield


@contextmanager
def saved_system(
    workspace: Path, request: Request
) -> Iterator[tuple[str, str, dict[str, Any]] | None]:
    projects = request.headers.getlist("x-ve-project-id")
    systems = request.headers.getlist("x-ve-system-id")
    if (projects and (len(projects) != 1 or not projects[0])) or (
        systems and (not projects or len(systems) != 1 or not systems[0])
    ):
        raise HTTPException(422, "请携带唯一的工程和系统标识。")
    store = ProjectStore(workspace)
    saved = None
    with ExitStack() as guard:
        try:
            # 保持工程修订不变，直至新票据登记完成。独立命令行服务可以没有工作台会话。
            if store._exists():
                current = guard.enter_context(
                    store._open(
                        write=True, expected_id=projects[0] if projects else None
                    )
                )
                body = current.read(current.revision) if current.revision else None
                project = current.project_id
            elif projects:
                raise ResyncRequired
            else:
                _, body = store.read()
                project = ""
            if body is not None:
                state = decode(body)
                if not isinstance(state, dict):
                    raise ResyncRequired
                index = state["index"]
                if systems and quote(index, safe="~()*!.'-_") != systems[0]:
                    raise ResyncRequired
                system = state["states"][index]
                saved = project, index, system
                enabled = system.get("enabled", {})
                if (
                    not isinstance(enabled, dict)
                    or enabled.get("CalculiX", True) is not True
                ):
                    raise HTTPException(409, "当前工程已停用 CalculiX，未创建新作业。")
                if system.get("recoveredFrom") or any(
                    row[0] == index and len(row) > 6 and row[6] == "restored"
                    for row in state["systems"]
                ):
                    raise HTTPException(409, "恢复副本不可直接派发作业。")
            elif projects:
                raise ResyncRequired
        except (
            ResyncRequired,
            ValueError,
            KeyError,
            AttributeError,
            TypeError,
            IndexError,
            OSError,
            sqlite3.Error,
        ) as exc:
            raise HTTPException(
                409, "无法核对原工程、系统或求解器状态，请重新打开。"
            ) from exc
        yield saved
