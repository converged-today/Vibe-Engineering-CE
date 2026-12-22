"""AC-042。核对本次运行的 ccx.log，按原文件行号和字节偏移提供只读诊断。"""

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
    r"|\\|(?:^|[^\w.])/(?!\s)|\.\.?/"
    r"|(?:command|cmd|命令)\s*[:=]|\bccx(?:\.exe)?\s+-|(?<=\w)/[^\s\d]",
    re.IGNORECASE,
)
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")


class Identity(Protocol):
    job_id: str
    ticket_id: str
    request_id: str
    input_sha256: str


class Ticket(Identity, Protocol):
    run_id: str | None
    pid: int | None
    started_at: str | None
    finished_at: str | None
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


class Segment(BaseModel):
    number: int
    first_line: int
    last_line: int
    offset: int
    end_offset: int
    sha256: str
    previous_sha256: str | None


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
    segment_info: Segment | None = None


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
        index = Index()
        index.append(self.raw)
        return index.page(self.ticket, self.run_id, self.digest, self.raw, number)


PAGES_PER_SEGMENT = 10


class Index:
    """按完整行追加统计，每个片段只记录页首偏移。原文保留在求解输出中。"""

    def __init__(self) -> None:
        self.offset = self.total = self.errors = self.warnings = self.unlisted = 0
        self.segments: list[list[int]] = []
        self.notices: dict[bytes, ErrorNotice] = {}

    def error(self, signature: bytes, raw: bytes) -> None:
        self.errors += 1
        notice = self.notices.get(signature)
        if notice is not None:
            notice.count += 1
            notice.last_line = self.total
            notice.last_offset = self.offset
        elif len(self.notices) < NOTICE_LIMIT:
            self.notices[signature] = ErrorNotice(
                line=self.total,
                offset=self.offset,
                text=_display(raw),
                page=(self.total - 1) // PAGE_SIZE + 1,
                count=1,
                last_line=self.total,
                last_offset=self.offset,
            )
        else:
            self.unlisted += 1

    def append(self, data: bytes) -> None:
        stream = BytesIO(data)
        stream.seek(self.offset)
        for row in stream:
            if self.total % PAGE_SIZE == 0:
                if not self.segments or len(self.segments[-1]) == PAGES_PER_SEGMENT:
                    self.segments.append([])
                self.segments[-1].append(self.offset)
            self.total += 1
            raw = row.rstrip(b"\r\n")
            level = _level(raw) if raw else "info"
            if level == "error":
                self.error(sha256(raw.strip()).digest(), raw)
            elif level == "warning":
                self.warnings += 1
            self.offset += len(row)

    def segment(self, data: bytes, number: int) -> Segment:
        # 半开字节区间覆盖完整行（含 CR/LF）。封段后前缀由 LiveLog 或归档摘要保证。
        start = self.segments[number][0]
        end = (
            self.segments[number + 1][0]
            if number + 1 < len(self.segments)
            else self.offset
        )
        length = PAGE_SIZE * PAGES_PER_SEGMENT
        raw = memoryview(data)
        return Segment(
            number=number + 1,
            first_line=number * length + 1,
            last_line=min((number + 1) * length, self.total),
            offset=start,
            end_offset=end,
            sha256=sha256(raw[start:end]).hexdigest(),
            previous_sha256=sha256(
                raw[self.segments[number - 1][0] : start]
            ).hexdigest()
            if number
            else None,
        )

    def page(
        self,
        ticket: Identity,
        run_id: str,
        digest: str,
        data: bytes,
        number: int | None,
    ) -> Page:
        pages = (self.total + PAGE_SIZE - 1) // PAGE_SIZE
        index = pages if number is None else number
        if number is not None and not 1 <= number <= pages:
            raise LookupError
        lines = []
        if index:
            segment, local = divmod(index - 1, PAGES_PER_SEGMENT)
            offset = self.segments[segment][local]
            stream = BytesIO(data)
            stream.seek(offset)
            start = (index - 1) * PAGE_SIZE
            for n in range(start + 1, min(start + PAGE_SIZE, self.total) + 1):
                row = stream.readline()
                raw = row.rstrip(b"\r\n")
                lines.append(
                    Line(line=n, offset=offset, level=_level(raw), text=_display(raw))
                )
                offset += len(row)
        first = next(iter(self.notices.values()), None)
        return Page(
            job_id=ticket.job_id,
            ticket_id=ticket.ticket_id,
            request_id=ticket.request_id,
            run_id=run_id,
            input_sha256=ticket.input_sha256,
            log_sha256=digest,
            page=index,
            pages=pages,
            total_lines=self.total,
            lines=lines,
            error_count=self.errors,
            warning_count=self.warnings,
            segment_info=self.segment(data, (index - 1) // PAGES_PER_SEGMENT)
            if index
            else None,
            first_error=first,
            error_notices=[item.model_copy() for item in self.notices.values()],
            unlisted_errors=self.unlisted,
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
