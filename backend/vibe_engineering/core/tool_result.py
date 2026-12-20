"""共享成功结果、写入差异与面向操作者的拒绝信息。"""

from typing import Literal

from pydantic import BaseModel

from vibe_engineering.flow.models import Project, Summary


class View(BaseModel):
    revision: int
    project: Project
    summary: Summary


class ToolError(BaseModel):
    code: str
    reason: str
    statement: Literal["未执行任何操作"] = "未执行任何操作"
    suggestion: str


class ToolResult(BaseModel):
    ok: bool
    data: View | None = None
    diff: dict[str, int] | None = None
    error: ToolError | None = None

    @classmethod
    def failure(cls, code: str, reason: str, suggestion: str) -> "ToolResult":
        return cls(
            ok=False, error=ToolError(code=code, reason=reason, suggestion=suggestion)
        )
