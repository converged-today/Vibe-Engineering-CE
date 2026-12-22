"""第 06 章 AC-061、062 受管原文、页码与纯文本报告。"""

from hashlib import sha256
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from vibe_engineering.api.app import create_app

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
