"""本机服务运行期间的调度设置。配置和排序共享版本，旧窗口不能恢复派发或重复上移。"""

from threading import Lock
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from vibe_engineering.api.job_request import workspace_command
from vibe_engineering.solver.job_catalog import StartupHold
from vibe_engineering.solver.scheduler import (
    MAX_CPU_THREADS,
    MAX_MEMORY_MIB,
    MAX_RESERVE_DISK_MIB,
    MAX_RUNNING,
    LocalScheduler,
    SchedulerState,
)


class Command(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    token: str = Field(pattern=r"^[a-f0-9]{32}$")


class Settings(Command):
    max_running: int = Field(ge=1, le=MAX_RUNNING)
    paused: bool


class BudgetSettings(Settings):
    cpu_threads: int = Field(ge=1, le=MAX_CPU_THREADS)
    memory_mib: int = Field(ge=1, le=MAX_MEMORY_MIB)
    reserve_disk_mib: int = Field(ge=0, le=MAX_RESERVE_DISK_MIB)


class Priority(Command):
    action: Literal["top", "up"]
    job_id: str = Field(pattern=r"^job-[a-f0-9]{32}$")
    ticket_id: str = Field(pattern=r"^ticket-[a-f0-9]{32}$")


class Status(SchedulerState):
    token: str
    startup_hold: StartupHold | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


# 旧版调用只改变并发和暂停，不应把新版资源设置恢复成默认值。
_settings = TypeAdapter(BudgetSettings | Settings)
_payload = Annotated[dict[str, object], Depends(workspace_command)]


def scheduler_router(
    scheduler: LocalScheduler, hold: StartupHold | None = None
) -> APIRouter:
    if hold:
        scheduler.configure(paused=True)
    router = APIRouter(prefix="/api/personal/scheduler")
    lock = Lock()
    token = uuid4().hex

    def check(command: Command) -> None:
        if command.token != token:
            raise HTTPException(409, "调度设置或队列顺序已变化，请重新核对。")

    def status(state: SchedulerState) -> Status:
        return Status(**state.model_dump(), token=token, startup_hold=hold)

    @router.get("")
    def read() -> Status:
        with lock:
            return status(scheduler.state())

    @router.patch("")
    def update(payload: _payload) -> Status:
        nonlocal token, hold
        try:
            settings = _settings.validate_python(payload)
        except ValidationError as exc:
            raise HTTPException(
                422, "请核对并发上限、暂停状态和完整的资源预算。"
            ) from exc
        with lock:
            check(settings)
            state = scheduler.state()
            values = settings.model_dump(exclude={"token"})
            if any(getattr(state, key) != value for key, value in values.items()):
                state = scheduler.configure(**values)
                if not state.paused:
                    hold = None
                token = uuid4().hex
            return status(state)

    @router.post("/priority")
    def prioritize(payload: _payload) -> Status:
        nonlocal token
        try:
            item = Priority.model_validate(payload)
        except ValidationError as exc:
            raise HTTPException(
                422, "请核对调度版本、作业号、票据号和排序操作。"
            ) from exc
        with lock:
            check(item)
            try:
                state = scheduler.prioritize(
                    job_id=item.job_id, ticket_id=item.ticket_id, action=item.action
                )
            except ValueError as exc:
                raise HTTPException(
                    409, "该票据已不在等待队列，请刷新后核对。"
                ) from exc
            token = uuid4().hex
            return status(state)

    return router
