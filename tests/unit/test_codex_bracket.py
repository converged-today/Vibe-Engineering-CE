"""AC-063–069. No real model call in automated tests."""

import json
import sys
from importlib import import_module
from pathlib import Path
from typing import Any

import pytest
from vibe_engineering.agent.host import Host

ROOT = Path(__file__).resolve().parents[2]


def test_network_is_limited_to_explicit_read_only_adapter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = Host(tmp_path / "agent", tmp_path / "work", {})
    manifest = json.loads((ROOT / "examples/agent/codex/manifest.json").read_bytes())
    ref = ("project", manifest["id"], "digest")
    with pytest.raises(ValueError, match="未配置"):
        host._probe(ref, manifest)
    called = []

    def probe(data: dict[str, Any]) -> dict[str, bool]:
        called.append(data)
        return {"logged_in": True}

    monkeypatch.setattr(host.runtime, "probe", probe)
    for changes in [
        {"network": False},
        {"version": "2.0.0"},
        {"permissions": ["read.selectedInputs", "write.ownOutput"]},
        {"kind": "mcp"},
        {"id": "another.cli"},
        {"entry": "run.py"},
    ]:
        with pytest.raises(ValueError):
            host._probe(ref, manifest | changes)
    assert host._probe(ref, manifest)["logged_in"] and called == [manifest]


def test_codex_dimensions_are_data_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    module = import_module("codex_bracket")
    valid = dict(
        zip(module.FIELDS, [200, 120, 10, 12, 18, 150, 8, 20, 50], strict=True)
    )
    valid.update(intent="bracket", note="测试")
    assert "四孔双筋支架" in module.render(valid)
    assert "尺寸冲突" in module.render(valid | {"spacing": 3})
    for change in ({"length": True}, {"width": float("inf")}, {"exec": "no"}):
        with pytest.raises(ValueError):
            module.render(valid | change)
    edit = dict.fromkeys(module.FIELDS, 0)
    edit.update(intent="edit_width", width=8, rib_width=10, note="")
    assert "双筋宽度 8 → 10" in module.render(edit)
    with pytest.raises(ValueError):
        module.render(edit | {"length": 20})


def test_cli_receives_only_confirmed_text(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    module = import_module("codex_bracket")

    def fake(args: list[Any], **options: Any) -> Any:
        assert options["input"] == (module.RULES + "解释位移").encode()
        assert args[args.index("--sandbox") + 1] == "read-only"
        assert "--ephemeral" in args and "--ignore-user-config" in args
        assert "shell_tool" in args and "multi_agent" in args
        out = args[args.index("--output-last-message") + 1]
        reply = dict.fromkeys(module.FIELDS, 0)
        reply.update(intent="advice", note="说明")
        out.write_bytes(json.dumps(reply).encode())
        return module.subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(module.subprocess, "run", fake)
    question = {"question": "解释位移", "context": {"evidence": "local"}}
    result = module.respond(
        {"schema": 1, "method": "ask", "payload": question},
        Path(sys.executable),
        tmp_path,
    )
    assert result == {"text": "Codex 建议 · 说明"}
