"""第 05、09 章 AC-042。合成归档日志导出与分页共享脱敏规则。"""

from dataclasses import replace
from hashlib import sha256

import pytest
import test_job_logs as logs
from test_job_log_parser import _archive
from test_model_extraction import _files
from vibe_engineering.solver import job_log, job_log_export
from vibe_engineering.solver.job_log_export import export

case = logs.case
config = logs.config
lab = logs.lab


def test_export_contains_only_display_lines_across_pages() -> None:
    private = [
        "C:\\Users\\alice\\input.inp",
        "/tmp/alice",
        "relative/alice",
        "ccx -i alice",
        "command: run alice",
        "to\x00ken=alice",
        "授权密钥 alice",
        "a" * 4096 + "password=alice",
    ]
    raw = (
        "第一行\r\n".encode()
        + b"\r\n" * 48
        + "\r\n".join(private).encode()
        + b"\n\xff\n"
        + b"x" * 8193
        + b"\n"
        + b"y" * 4096
        + b"\nlast"
    )
    archive = _archive(raw)
    page = archive.page(1)
    expected = "".join(
        line.text + "\n"
        for n in range(1, page.pages + 1)
        for line in archive.page(n).lines
    )
    result = export(archive, archive.run_id, archive.digest)
    fields = result.model_dump(exclude={"text"})
    assert fields == page.model_dump(include=set(fields))
    assert result.text == expected
    assert result.total_lines == result.text.count("\n")
    assert "alice" not in result.model_dump_json()
    assert result.text.count("已隐藏") == len(private)
    assert "已省略" in result.text and "已截断" in result.text
    assert archive.raw == raw


def test_export_scans_once_without_building_pages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def forbidden(*_: object) -> None:
        raise AssertionError("导出不得逐页重复扫描整份归档")

    monkeypatch.setattr(job_log.Archive, "page", forbidden)
    archive = _archive(b"\n" * 100_000 + b"ok\n")
    result = export(archive, archive.run_id, archive.digest)
    assert result.total_lines == 100_001 and result.text.encode() == archive.raw


def test_expanding_redaction_rejects_overflow_instead_of_silent_truncation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(job_log_export, "_MAX_BYTES", 32)
    archive = _archive(b"token\n" * 3)
    with pytest.raises(ValueError):
        export(archive, archive.run_id, archive.digest)


def test_reject_mismatched_run_digest_or_archive_bytes() -> None:
    archive = _archive(b"ok\n")
    run, digest = archive.run_id, archive.digest
    other = "run-" + "c" * 32
    for source, expected_run, expected_digest in [
        (archive, other, digest),
        (archive, run, "1" * 64),
        (replace(archive, run_id=other), other, digest),
        (replace(archive, raw=b"changed"), run, digest),
    ]:
        with pytest.raises(ValueError):
            export(source, expected_run, expected_digest)
    archive.ticket.outputs_sha256["ccx.log"] = "1" * 64
    with pytest.raises(ValueError):
        export(archive, run, digest)


def test_four_queues_export_only_verified_archive(case: logs._Case) -> None:
    ticket = case.submit()
    folder = case.root / ticket.job_id
    detail = f"{case.url}/{ticket.job_id}"
    path = folder / "run/ccx.log"
    digest = sha256(path.read_bytes()).hexdigest()
    before = _files(folder)
    with case.client() as http:
        page = http.get(detail + "/log/pages/latest")
        http.headers["X-VE-Workspace"] = page.headers["X-VE-Workspace"]
        prefix = detail + "/log/export/"
        route = f"{prefix}{ticket.run_id}/{digest}"
        result = http.get(route)
        assert result.status_code == 200, result.text
        data = result.json()
        assert page.json()["pages"] == 1
        assert data["text"] == "".join(
            row["text"] + "\n" for row in page.json()["lines"]
        )
        assert all(v == page.json()[k] for k, v in data.items() if k != "text")
        assert http.get(prefix + "run-" + "0" * 32 + "/" + digest).status_code == 409
        assert http.get(f"{prefix}{ticket.run_id}/" + "0" * 64).status_code == 409
        assert http.get(prefix + "invalid/" + digest).status_code == 422
        assert http.get(f"{prefix}{ticket.run_id}/invalid").status_code == 422
        assert http.get(route + "?path=other").status_code == 422
        assert before == _files(folder)
        path.write_bytes(b"replaced")
        assert http.get(route).status_code == 409
    case.solve.assert_called_once()
