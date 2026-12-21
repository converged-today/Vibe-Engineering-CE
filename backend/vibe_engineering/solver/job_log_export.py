"""AC-042。只导出本次已核验归档的显示文本，不附加原始文件或运行参数。"""

from hashlib import sha256
from io import BytesIO
from typing import Literal

from pydantic import BaseModel

from . import job_log

# 原件上限 8 MiB。无效字节转成 UTF-8 替换字符后最多三倍大小。
# 大量短行被替换成长遮蔽提示时，拒绝超限导出，不能静默裁掉后面的页。
_MAX_BYTES = 24 * 1024**2


class Export(BaseModel):
    job_id: str
    ticket_id: str
    request_id: str
    run_id: str
    input_sha256: str
    log_sha256: str
    source: Literal["ccx.log"] = "ccx.log"
    parser_version: Literal[1] = 1
    text: str
    total_lines: int


def export(archive: job_log.Archive, run_id: str, log_sha256: str) -> Export:
    ticket = archive.ticket
    if (
        not run_id
        or run_id != archive.run_id
        or run_id != ticket.run_id
        or log_sha256 != archive.digest
        or (
            ticket.outputs_sha256 and ticket.outputs_sha256.get("ccx.log") != log_sha256
        )
        or not archive.raw
        or sha256(archive.raw).hexdigest() != log_sha256
    ):
        raise ValueError("导出请求与归档日志不匹配。")

    # 只扫描一次原件，不逐页重建索引，也不创建整份行对象列表。
    content = bytearray()
    total = 0
    for row in BytesIO(archive.raw):
        raw = row.rstrip(b"\r\n")
        if raw:
            content.extend(job_log._display(raw).encode("utf-8"))
        content.append(10)
        total += 1
        if len(content) > _MAX_BYTES:
            raise ValueError("脱敏日志超过导出上限，请分页查看。")
    return Export(
        job_id=ticket.job_id,
        ticket_id=ticket.ticket_id,
        request_id=ticket.request_id,
        run_id=run_id,
        input_sha256=ticket.input_sha256,
        log_sha256=log_sha256,
        text=content.decode("utf-8"),
        total_lines=total,
    )
