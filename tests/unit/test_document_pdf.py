"""第 06 章 AC-061、062 受管原文、页码与纯文本报告。"""

import subprocess
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from vibe_engineering.api.app import create_app
from vibe_engineering.tools import engineering

ROOT = "/api/personal/docs/"


def _client(tmp_path: Path) -> TestClient:
    client = TestClient(
        create_app(tmp_path / "work", agent_home=tmp_path / "agent"),
        base_url="http://localhost",
    )
    client.headers["X-VE-Workspace"] = client.get("/api/personal/session").headers[
        "X-VE-Workspace"
    ]
    return client


def _put(c: TestClient, data: bytes) -> str:
    digest = sha256(data).hexdigest()
    assert c.put("/api/personal/blobs/" + digest, content=data).status_code == 200
    return digest


def test_pdf_roundtrip_with_pages_and_untrusted_text(tmp_path: Path) -> None:
    with _client(tmp_path) as c:
        report = {
            "title": "固定报告 · 气缸体",
            "body": "弹性模量 E = 210 GPa\n"
            + "门限 500 Hz，原值 499.9999999 Hz\n" * 40
            + "弹性模量 E = 210 MPa\n<打开外部程序>\n运行摘要 "
            + "a" * 64,
        }
        r = c.post(ROOT + "pdf", json=report)
        assert r.headers["content-type"] == "application/pdf", r.content[:128]
        assert r.content.startswith(b"%PDF-")
        digest = _put(c, r.content)
        result = c.post(ROOT + "text", json={"blob_sha256": digest})
        assert result.status_code == 200, result.text
        assert result.json()["blob_sha256"] == digest
        first, second = result.json()["pages"]
        assert (first["page"], second["page"]) == (1, 2)
        assert "固定报告 · 气缸体" in first["text"] and "E = 210 GPa" in first["text"]
        assert "499.9999999 Hz" in first["text"] and "E = 210 MPa" in second["text"]
        assert "<打开外部程序>" in second["text"] and "a" * 64 in second["text"]
        assert c.get("/api/personal/session").json()["revision"] == 0


@pytest.mark.parametrize("data", [b"%PDF-1.7\ntruncated", b"<html>non pdf</html>"])
def test_invalid_attachment(tmp_path: Path, data: bytes) -> None:
    with _client(tmp_path) as c:
        digest = _put(c, data)
        assert c.post(ROOT + "text", json={"blob_sha256": digest}).status_code == 422
        assert c.post(ROOT + "text", json={"blob_sha256": "f" * 64}).status_code == 404
        assert (
            c.post(
                ROOT + "text", json={"blob_sha256": digest, "path": "local.pdf"}
            ).status_code
            == 422
        )
        assert (
            c.post(ROOT + "pdf", json={"title": "A", "body": "B" * 200001}).status_code
            == 413
        )
        assert (
            c.post(
                ROOT + "pdf", content=b'{"title":"A","title":"B","body":"C"}'
            ).status_code
            == 422
        )
        c.headers["X-VE-Workspace"] = "other"
        assert c.post(ROOT + "text", json={"blob_sha256": digest}).status_code == 409


@pytest.mark.parametrize(
    ("code", "error"),
    [
        (1, b"ImportError: DLL load failed while importing _extra: ..."),
        (
            1,
            (
                b"ImportError: DLL load failed while importing _mupdf: ...\n"
                b"ModuleNotFoundError: No module named 'mupdf'"
            ),
        ),
        (1, b"MSVCP140.dll"),
        (0xC0000135, b""),
    ],
)
def test_windows_pdf_runtime_guidance(tmp_path: Path, code: int, error: bytes) -> None:
    f = tmp_path / "attachment.pdf"
    f.write_bytes(b"synthetic")
    with (
        _client(tmp_path) as client,
        patch.object(engineering, "WINDOWS", True),
        patch.object(subprocess, "CREATE_NO_WINDOW", 0x08000000, create=True),
        patch.object(subprocess, "run") as run,
    ):
        run.return_value = subprocess.CompletedProcess(
            [], code, stdout=b"", stderr=b"private-data " + error
        )
        digest = _put(client, f.read_bytes())
        report = client.post(ROOT + "pdf", json={"title": "A", "body": "B"})
        text = client.post(ROOT + "text", json={"blob_sha256": digest})
        record = engineering.inspect_artifact(f, None)
        assert report.status_code == text.status_code == 503
        assert record.status == "failed"
        for detail in (report.json()["detail"], text.json()["detail"], record.detail):
            assert "Visual C++ v14" in detail
            assert "https://aka.ms/vc14/vc_redist.x64.exe" in detail
            assert "private-data" not in detail
        assert [call.kwargs["timeout"] for call in run.call_args_list] == [25, 25, 30]
        assert all(
            call.kwargs["creationflags"] == 0x08000000 for call in run.call_args_list
        )


@pytest.mark.parametrize("windows", [True, False])
def test_unrelated_pdf_failure_never_suggests_install(
    tmp_path: Path, windows: bool
) -> None:
    error = b"other error" if windows else b"MSVCP140.dll"
    f = tmp_path / "attachment.pdf"
    f.touch()
    with (
        _client(tmp_path) as client,
        patch.object(engineering, "WINDOWS", windows),
        patch.object(subprocess, "run") as run,
    ):
        run.return_value = subprocess.CompletedProcess([], 1, stdout=b"", stderr=error)
        report = client.post(ROOT + "pdf", json={"title": "A", "body": "B"})
        record = engineering.inspect_artifact(f, None)
        assert report.status_code == 422 and record.status == "failed"
        assert "vc_redist" not in report.text + record.detail
        if not windows:
            assert run.call_args.kwargs["creationflags"] == 0
