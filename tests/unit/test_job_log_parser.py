"""AC-042。回退、失败和不可信文本均不改变求解票据。"""

from hashlib import sha256

import pytest
from vibe_engineering.solver import job_log, jobs


def _archive(raw: bytes, *, success: bool = False) -> job_log.Archive:
    digest = sha256(raw).hexdigest()
    run = "run-" + "b" * 32
    ticket = jobs.Ticket(
        job_id="job-" + "1" * 32,
        ticket_id="ticket-" + "a" * 32,
        request_id="test",
        previous_job_id=None,
        input_sha256="2" * 64,
        solver_sha256="3" * 64,
        status="completed" if success else "failed",
        run_id=run,
        pid=123,
        submitted_at="2026-12-18T12:00:00Z",
        started_at="2026-12-18T12:00:01Z",
        finished_at="2026-12-18T12:00:02Z",
        exit_code=0 if success else 17,
        outputs_sha256={"ccx.log": digest},
    )
    return job_log.Archive(ticket, run, digest, raw)


def test_cutback_before_success_is_not_a_failed_job() -> None:
    archive = _archive(
        b"step 1\n divergence; the increment size is decreased\n"
        b" *WARNING in solver: increment reattempted\n"
        b"convergence\nno error\nJob finished\n",
        success=True,
    )
    page = archive.page(None)
    assert archive.ticket.status == "completed"
    assert page.warning_count == 2 and page.error_count == 0
    assert not page.error_notices and page.unlisted_errors == 0
    assert not page.first_error and page.lines[-1].text == "Job finished"
    assert page.total_lines == 6 and page.pages == 1


def test_repeated_error_uses_original_byte_positions_and_keeps_other_errors() -> None:
    header = "合成求解日志\r\n".encode() + b"\r\n" * 48
    error = b"  *ERROR in solver: no convergence"
    archive = _archive(header + (error + b"\r\n") * 20 + b"FATAL: stopped")
    first, last = archive.page(1), archive.page(None)
    assert first.first_error == last.first_error and first.first_error
    assert first.first_error.count == 20 and first.error_count == last.error_count == 21
    assert first.first_error.page == 1 and first.first_error.line == 50
    assert first.first_error.offset == first.lines[-1].offset == len(header)
    assert last.lines[0].offset == len(header) + len(error) + 2
    assert last.lines[-1].text == "FATAL: stopped"
    assert first.error_notices == last.error_notices
    repeated, final = first.error_notices
    assert (repeated.line, repeated.last_line, repeated.count) == (50, 69, 20)
    assert repeated.last_offset == last.lines[-2].offset
    assert final.line == final.last_line == 70 and final.count == 1
    assert archive.ticket.status == "failed"


def test_redacted_errors_remain_distinct_and_reopening_does_not_add_counts() -> None:
    archive = _archive(b"*ERROR token=a\n*ERROR token=b\n*ERROR token=a\n")
    first, second = archive.page(1).error_notices
    assert first.text == second.text and "token" not in first.text
    assert first.count == 2 and second.count == 1 and first.last_line == 3
    assert archive.page(None).error_notices == [first, second]
    assert _archive(b"*ERROR token=a").page(1).error_notices[0].count == 1


def test_notice_limit_keeps_counting_existing_errors_and_preserves_all_rows() -> None:
    limit = job_log.NOTICE_LIMIT
    raw = b"".join(f"*ERROR {i}\n".encode() for i in range(limit + 2))
    page = _archive(raw + b"*ERROR 0\n*ERROR extra").page(1)
    assert len(page.error_notices) == limit and page.unlisted_errors == 3
    assert page.error_notices[0].count == 2
    assert page.error_notices[0].last_line == limit + 3
    assert page.error_count == page.total_lines == limit + 4
    assert page.lines[-1].text == "*ERROR extra"


@pytest.mark.parametrize(
    "private",
    [
        "C:\\Users\\alice\\secret.inp",
        "/Users/alice/input.inp",
        "https://example.org/alice",
        "Authorization: Bearer alice",
        "password=alice",
        "api_key=alice",
        "to\x00ken=alice",
        "TOKEN=" + "x" * 4096 + "alice",
    ],
)
def test_diagnostic_and_legacy_tail_hide_sensitive_lines(private: str) -> None:
    raw = f"*ERROR {private}\nwarning: unchanged".encode()
    archive = _archive(raw)
    page = archive.page(None)
    assert (
        "alice" not in page.model_dump_json() and "alice" not in archive.tail()["text"]
    )
    assert page.first_error and page.first_error.text == page.lines[0].text
    assert "已隐藏" in page.first_error.text
    assert page.lines[-1].text == "warning: unchanged"
    assert archive.raw == raw


def test_long_lines_and_invalid_utf8_do_not_move_following_offsets() -> None:
    row = b"info\x00\xff\r\n"
    raw = row + b"a" * 3000 + b"\n" + b"b" * 9000 + b"\n*error: end"
    page = _archive(raw).page(1)
    assert page.lines[0].text == "info\ufffd"
    assert page.lines[1].offset == len(row)
    assert "已截断" in page.lines[1].text and "已省略" in page.lines[2].text
    assert page.first_error and page.first_error.offset == raw.index(b"*error")


@pytest.mark.parametrize("count", [1, 49, 50, 51, 100, 101])
def test_page_boundaries_with_trailing_newline(count: int) -> None:
    archive = _archive(b"message\n" * count)
    last = archive.page(None)
    assert last.page == last.pages == (count + 49) // 50
    assert last.total_lines == last.lines[-1].line == count
    assert 1 <= len(last.lines) <= 50
    with pytest.raises(LookupError):
        archive.page(last.pages + 1)
