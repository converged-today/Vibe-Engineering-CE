"""力学与接触作业的文件票据和原始输出核验。只读已归档文件。"""

import os
from collections.abc import Callable
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Protocol

from . import r05
from .archive_files import read
from .model_extraction import (
    ExtractionState,
    MeshExtractRequest,
    TicketChanged,
    record,
    retry,
)


class ArchiveTicket(ExtractionState, Protocol):
    job_id: str
    input_sha256: str
    outputs_sha256: dict[str, str]
    pid: int | None
    started_at: str | None
    run_id: str | None
    exit_code: int | None

    def identity(self) -> bytes: ...


def write(path: Path, data: bytes) -> None:
    with path.open("xb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def receipt(folder: Path) -> Path:
    return folder.with_name("request-" + folder.name[4:] + ".bin")


def verify_run(
    folder: Path, ticket: ArchiveTicket, outputs: dict[str, int], input_limit: int
) -> None:
    run = folder / "run"
    for path in (folder.parent, folder, run):
        r05.check_path(path, directory=True)
    if (
        folder.name != ticket.job_id
        or not ticket.run_id
        or not ticket.started_at
        or not ticket.pid
        or ticket.pid <= 0
        or ticket.exit_code != 0
        or read(run / "started.json", 4096) != ticket.identity()
        or sha256(read(run / "mod.inp", input_limit)).hexdigest() != ticket.input_sha256
        or ticket.outputs_sha256.keys() != outputs.keys()
    ):
        raise ValueError("归档运行身份、输入或输出清单不匹配。")
    for name, limit in outputs.items():
        if (
            sha256(read(run / name, limit * 1024**2)).hexdigest()
            != ticket.outputs_sha256[name]
        ):
            raise ValueError("原始输出摘要不一致。")


def extract_attempt(
    ticket: ArchiveTicket,
    *,
    parse: Callable[[], None],
    verify: Callable[[], None],
    clear: Callable[[], None],
    success: str,
    failure: str,
) -> None:
    """解析错误可重试，核验错误或原件变动不可重试。调用前已核对运行并固定清单。"""
    started = datetime.now(UTC).isoformat()
    ticket.status = "incomplete"
    ticket.can_reextract = False
    try:
        parse()
    except (OSError, ValueError, ArithmeticError, LookupError, RuntimeError, TypeError):
        ticket.message = failure
        ticket.can_reextract = True
    else:
        ticket.status = "completed"
        ticket.message = success
    try:
        verify()
    except (OSError, ValueError, ArithmeticError, LookupError):
        ticket.status = "incomplete"
        ticket.can_reextract = False
        ticket.message = "提取期间运行身份、冻结输入或原始产物发生变化。"
    if ticket.status != "completed":
        clear()
    record(ticket, started)


def retry_archive[T: ArchiveTicket, Source](
    request: MeshExtractRequest,
    *,
    folder: Path,
    load: Callable[[], tuple[T, bytes]],
    prepare: Callable[[T], Source],
    advance: Callable[[Path, bytes, T], bytes],
    extract: Callable[[T, Source], None],
    checked: Callable[[T], T],
) -> T:
    # 文件替换本身无法跨服务完成条件写入。先独占失败号，再按原始字节推进。
    # 中途退出时保留领取凭据，不能将其视为一次新的提取授权。
    def save(ticket: T, previous: bytes) -> bytes:
        if ticket.extraction_id == request.extraction_id:
            r05.check_path(folder.parent, directory=True)
            r05.check_path(folder, directory=True)
            try:
                write(
                    folder / (request.extraction_id + ".claim"),
                    sha256(previous).digest(),
                )
            except FileExistsError as exc:
                raise TicketChanged("本次提取已被领取。") from exc
        # 回执与票据分开存储，解析期间任一发生变化都须停止发布。
        _, current = load()
        if current != previous:
            raise TicketChanged("原回执或票据已变化。")
        return advance(folder, previous, ticket)

    def verify_claim(digest: bytes) -> None:
        try:
            if read(folder / (request.extraction_id + ".claim"), 32) != digest:
                raise ValueError
        except (OSError, ValueError) as exc:
            raise ValueError("原提取领取凭据不完整。") from exc

    return retry(
        request,
        root=folder.parent,
        verify_claim=verify_claim,
        load=load,
        prepare=prepare,
        save=save,
        extract=extract,
        checked=checked,
    )


def check_claim(folder: Path, ticket: ArchiveTicket) -> None:
    if (
        ticket.can_reextract
        and ticket.extraction_id
        and os.path.lexists(folder / (ticket.extraction_id + ".claim"))
    ):
        ticket.can_reextract = False
        ticket.message = "该失败号已领取，提取状态待核实。"
