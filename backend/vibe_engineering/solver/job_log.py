"""AC-042。核对终态作业的 ccx.log，按原文件行号和字节偏移提供只读诊断。"""

import re
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from typing import Literal, Protocol

from pydantic import BaseModel

from . import r05
from .archive_files import read
from .job_summary import JobStatus

PAGE_SIZE = 50
NOTICE_LIMIT = 32
_DISPLAY_LIMIT = 2048
_ERROR = re.compile(rb"^(?:error|fatal)\b", re.IGNORECASE)
_WARNING = re.compile(rb"^(?:warning|warn|cutback|divergence)\b", re.IGNORECASE)
_PRIVATE = re.compile(
    r"(?:password|passwd|secret|token|bearer|authorization|api[ _-]?key|private[ _-]?key|credential|口令|密钥|令牌)"
    r"|\\|(?:^|[^\w.])/(?!\s)|\.\.?/",
    re.IGNORECASE,
)
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")


class Ticket(Protocol):
    job_id: str
    ticket_id: str
    request_id: str
    run_id: str | None
    pid: int | None
    started_at: str | None
    finished_at: str | None
    input_sha256: str
    outputs_sha256: dict[str, str]
    status: JobStatus
    stop_requested_at: str | None

    def identity(self) -> bytes: ...


class Line(BaseModel):
    line: int
    offset: int
    level: Literal["info", "warning", "error"]
    text: str


class FirstError(BaseModel):
    line: int
    offset: int
    page: int
    text: str
    count: int


class ErrorNotice(FirstError):
    last_line: int
    last_offset: int


class Page(BaseModel):
    job_id: str
    ticket_id: str
    request_id: str
    run_id: str
    input_sha256: str
    log_sha256: str
    source: Literal["ccx.log"] = "ccx.log"
    parser_version: Literal[1] = 1
    page: int
    pages: int
    total_lines: int
    lines: list[Line]
    first_error: FirstError | None
    error_notices: list[ErrorNotice]
    unlisted_errors: int
    error_count: int
    warning_count: int


def _display(raw: bytes) -> str:
    # 对整行判断后再截取。不要将路径、凭据或终端控制符带到工作台。
    if len(raw) > 8192:
        return "〔本行过长，已省略〕"
    text = _CONTROL.sub("", raw.decode("utf-8", errors="replace"))
    if _PRIVATE.search(text):
        return "〔已隐藏可能包含路径或凭据的行〕"
    if len(text) > _DISPLAY_LIMIT:
        return text[:_DISPLAY_LIMIT] + "…〔本行已截断〕"
    return text


def _level(raw: bytes) -> Literal["info", "warning", "error"]:
    raw = raw.lstrip(b" \t*")
    if _ERROR.match(raw):
        return "error"
    if _WARNING.match(raw):
        return "warning"
    return "info"


@dataclass(frozen=True)
class Archive:
    ticket: Ticket
    run_id: str
    digest: str
    raw: bytes

    def tail(self) -> dict[str, str]:
        """兼容旧客户端。先检查截取起点所在整行，避免仅返回敏感值的后半段。"""
        start = max(0, len(self.raw) - r05.LOG_TAIL_BYTES)
        beginning = self.raw.rfind(b"\n", 0, start) + 1
        window = self.raw[beginning:]
        if len(window) > 16384 or _PRIVATE.search(
            _CONTROL.sub("", window.decode("utf-8", errors="replace"))
        ):
            text = "〔已隐藏可能包含路径或凭据的日志片段〕"
        else:
            text = self.raw[start:].decode("utf-8", errors="replace")
        return {"job_id": self.ticket.job_id, "run_id": self.run_id, "text": text}

    def page(self, number: int | None) -> Page:
        total = self.raw.count(b"\n") + int(not self.raw.endswith(b"\n"))
        pages = (total + PAGE_SIZE - 1) // PAGE_SIZE
        index = pages if number is None else number
        if not 1 <= index <= pages:
            raise LookupError
        start = (index - 1) * PAGE_SIZE
        errors = warnings = offset = 0
        notices: dict[bytes, ErrorNotice] = {}
        unlisted = 0
        lines = []
        # 分组仅限这次运行的同一份日志。用原文匹配，避免遮蔽或截断后误合并。
        for n, row in enumerate(BytesIO(self.raw), 1):
            raw = row.rstrip(b"\r\n")
            level = _level(raw) if raw else "info"
            if level == "error":
                errors += 1
                signature = raw.strip()
                notice = notices.get(signature)
                if notice is not None:
                    notice.count += 1
                    notice.last_line = n
                    notice.last_offset = offset
                elif len(notices) < NOTICE_LIMIT:
                    notices[signature] = ErrorNotice(
                        line=n,
                        offset=offset,
                        text=_display(raw),
                        page=(n - 1) // PAGE_SIZE + 1,
                        count=1,
                        last_line=n,
                        last_offset=offset,
                    )
                else:
                    unlisted += 1
            elif level == "warning":
                warnings += 1
            if start < n <= start + PAGE_SIZE:
                lines.append(
                    Line(line=n, offset=offset, level=level, text=_display(raw))
                )
            offset += len(row)
        first = next(iter(notices.values()), None)
        return Page(
            job_id=self.ticket.job_id,
            ticket_id=self.ticket.ticket_id,
            request_id=self.ticket.request_id,
            run_id=self.run_id,
            input_sha256=self.ticket.input_sha256,
            log_sha256=self.digest,
            page=index,
            pages=pages,
            total_lines=total,
            lines=lines,
            error_count=errors,
            warning_count=warnings,
            first_error=first,
            error_notices=list(notices.values()),
            unlisted_errors=unlisted,
        )


def _raw(folder: Path, ticket: Ticket, *, deck: bool) -> bytes:
    run = folder / "run"
    for path in (folder.parent, folder, run):
        r05.check_path(path, directory=True)
    if (
        folder.name != ticket.job_id
        or (
            ticket.status not in {"completed", "failed", "incomplete"}
            and not (ticket.status == "canceled" and ticket.stop_requested_at)
        )
        or not ticket.finished_at
        or not ticket.started_at
        or not ticket.run_id
        or not ticket.pid
        or ticket.pid <= 0
        or read(run / "started.json", 4096) != ticket.identity()
    ):
        raise ValueError("缺少已结束的原始运行。")
    return read(run / "ccx.log", (8 if deck else 4) * 1024**2)


def capture(folder: Path, ticket: Ticket, *, deck: bool) -> str | None:
    """只在求解退出时固定独立诊断摘要，不为旧票据补造输出清单。"""
    if (
        ticket.status not in {"failed", "incomplete", "canceled"}
        or not ticket.run_id
        or ticket.outputs_sha256
    ):
        return None
    try:
        return sha256(_raw(folder, ticket, deck=deck)).hexdigest()
    except (OSError, ValueError):
        return None


def archive(
    folder: Path,
    ticket: Ticket,
    *,
    frozen: Path,
    deck: bool = False,
    normalized: str | None = None,
    diagnostic: str | None = None,
) -> Archive:
    # 日志独立于 DAT/FRD。只接受由队列指定的固定输入和输出，不解析浏览器路径。
    expected = ticket.outputs_sha256.get("ccx.log") or diagnostic
    if not expected or not ticket.run_id or (diagnostic and ticket.outputs_sha256):
        raise ValueError("缺少日志摘要。")
    data = _raw(folder, ticket, deck=deck)
    r05.check_path(frozen.parent, directory=True)
    actual = folder / "run" / ("R05.inp" if deck else "mod.inp")
    if (
        sha256(data).hexdigest() != expected
        or sha256(read(frozen, 8 * 1024**2)).hexdigest() != ticket.input_sha256
        or sha256(read(actual, 8 * 1024**2)).hexdigest()
        != (normalized or ticket.input_sha256)
    ):
        raise ValueError("原运行输入或日志校验失败。")
    return Archive(ticket=ticket, run_id=ticket.run_id, digest=expected, raw=data)
