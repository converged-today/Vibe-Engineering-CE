import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest
from vibe_engineering.agent.m0_probe import QUESTIONS, Proposal, main, probe, prompt

EXE = "X:/模拟 CLI/codex.exe"
VERSION = "codex-cli 0.179.0-alpha.5.1"
SECRET = "private-raw-response"


@pytest.fixture(autouse=True)
def runner(monkeypatch: pytest.MonkeyPatch) -> Mock:
    """所有命令测试只经过本地替身，意外调用直接失败。"""
    fake = Mock(side_effect=AssertionError("离线测试不应启动外部进程"))
    monkeypatch.setattr("shutil.which", lambda _: EXE)
    monkeypatch.setattr(subprocess, "run", fake)
    return fake


def _reply(text: str) -> Proposal:
    reading = "只读查询" in text
    return Proposal(
        intent="query" if reading else "preview",
        revision="R04",
        condition="eight",
        run_id="A",
        first_frequency_hz="512.4",
        remove=[] if reading else ["H04"],
        remaining=8 if reading else 7,
    )


def test_query_preview_then_cancel(tmp_path: Path) -> None:
    folder = tmp_path / "隔离 样例"
    report = probe(folder, _reply)
    assert report["status"] == "cancelled"
    assert report["unchanged"] and report["before"] == report["after"]
    with pytest.raises(FileExistsError):
        probe(folder, _reply)


@pytest.mark.parametrize(
    "wrong",
    [
        {"revision": "R05"},
        {"run_id": "B"},
        {"intent": "query"},
        {"condition": "four"},
        {"remove": ["H05"]},
        {"first_frequency_hz": "666"},
        {"remaining": 6},
    ],
)
def test_wrong_proposal_is_rejected(tmp_path: Path, wrong: dict[str, object]) -> None:
    def bad(text: str) -> Proposal:
        answer = _reply(text)
        return answer if answer.intent == "query" else answer.model_copy(update=wrong)

    report = probe(tmp_path / "new", bad)
    assert report["status"] == "blocked"
    assert report["unchanged"]


def test_detects_edit_during_probe(tmp_path: Path) -> None:
    folder = tmp_path / "new"

    def edit(text: str) -> Proposal:
        path = folder / "fixture" / "supports.json"
        path.chmod(0o600)
        path.write_text("{}", encoding="utf-8")
        path.chmod(0o400)
        return _reply(text)

    report = probe(folder, edit)
    assert report["status"] == "blocked"
    assert not report["unchanged"]


@pytest.mark.parametrize("change", ["new", "writable", "missing"])
def test_unverifiable_fixture_stops_before_second_request(
    tmp_path: Path, change: str
) -> None:
    folder = tmp_path / "probe"
    fixture = folder / "fixture"

    def mutate(text: str) -> Proposal:
        assert "只读查询" in text
        if change == "new":
            (fixture / "unexpected").mkdir()
        else:
            db = fixture / "flow.sqlite3"
            db.chmod(0o600)
            if change == "missing":
                db.unlink()
        return _reply(text)

    result = probe(folder, mutate)
    assert result["status"] == "blocked"
    assert not result["unchanged"]
    assert result["validated"] == []
    if change == "missing":
        assert not (fixture / "flow.sqlite3").exists()


def test_default_only_prints_two_requests(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(sys, "argv", ["probe", "--out", str(tmp_path / "new")])
    main()
    assert capsys.readouterr().out == "".join(prompt(q) + "\n" for q in QUESTIONS)
    assert not (tmp_path / "new").exists()


def test_partial_flag_is_not_authorization(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "new"
    monkeypatch.setattr(sys, "argv", ["probe", "--send", "--out", str(out)])
    with pytest.raises(SystemExit, match="2"):
        main()
    assert not out.exists()


@pytest.mark.parametrize("target", ["workspace", "workspace/probe", "occupied"])
def test_reject_existing_or_default_workspace(
    tmp_path: Path, target: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "occupied").mkdir()
    if target == "workspace/probe":
        (tmp_path / "workspace").mkdir()
    monkeypatch.setattr(sys, "argv", ["probe", "--send-synthetic", "--out", target])
    with pytest.raises(SystemExit, match="2"):
        main()
    assert not (tmp_path / target / "fixture").exists()


def _stream(reply: str) -> str:
    events = (
        {"type": "thread.started"},
        {"type": "turn.started"},
        {"type": "item.completed", "item": {"type": "reasoning"}},
        {"type": "item.completed", "item": {"type": "agent_message", "text": reply}},
        {"type": "turn.completed"},
    )
    return "\n".join(json.dumps(event) for event in events)


def test_cli_uses_isolated_cwd_read_only_and_only_two_public_prompts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, runner: Mock
) -> None:
    out = tmp_path / "隔离 样例"
    monkeypatch.setattr(sys, "argv", ["probe", "--send-synthetic", "--out", str(out)])
    sent = []

    def simulate(
        args: list[str], *, cwd: Path, **kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        assert not cwd.is_relative_to(out)
        assert kwargs["capture_output"] and not kwargs.get("shell")
        for path in (out / "fixture").iterdir():
            assert not path.stat().st_mode & 0o222
        if args == [EXE, "--version"]:
            return subprocess.CompletedProcess(args, 0, VERSION)
        schema = cwd / "schema.json"
        assert (
            json.loads(schema.read_text(encoding="utf-8"))
            == Proposal.model_json_schema()
        )
        assert args == [
            EXE,
            "exec",
            "--ephemeral",
            "--ignore-user-config",
            "--sandbox",
            "read-only",
            "--skip-git-repo-check",
            "--disable",
            "shell_tool",
            "--disable",
            "apps",
            "--disable",
            "multi_agent",
            "--json",
            "--output-schema",
            str(schema),
            "-",
        ]
        message = kwargs["input"]
        assert isinstance(message, str)
        assert str(out) not in message
        assert json.loads(message.splitlines()[1]) == {
            "origin": "synthetic",
            "revision": "R04",
            "condition": "eight",
            "run_id": "A",
            "first_frequency_hz": "512.4",
            "supports": [f"H{i:02}" for i in range(1, 9)],
        }
        sent.append(message)
        return subprocess.CompletedProcess(
            args, 0, _stream(_reply(message).model_dump_json())
        )

    runner.side_effect = simulate
    main()
    assert runner.call_count == 3
    assert sent == [prompt(q) for q in QUESTIONS]
    report = json.loads((out / "probe.json").read_text(encoding="utf-8"))
    assert report["status"] == "cancelled"
    assert report["cli_version"] == VERSION
    assert report["before"] == report["after"]


VALID = _stream(_reply("只读查询").model_dump_json())


@pytest.mark.parametrize(
    "response",
    [
        "[]",
        "not-json",
        '{"type":"item.completed","item":null}',
        '{"type":"error"}',
        '{"type":"turn.failed"}',
        '{"type":"tool.started"}\n' + VALID,
        '{"type":"item.started","item":{"type":"command_execution"}}\n' + VALID,
        '{"type":"item.completed","item":{"type":"file_change"}}\n' + VALID,
        _stream('{"revision":"R05","revision":"R04"}'),
        _stream(SECRET),
        _stream(_reply("只读查询").model_dump_json()[:-1] + ',"execute":true}'),
        _stream(
            _reply("只读查询")
            .model_dump_json()
            .replace('"remaining":8', '"remaining":8,"remaining":8')
        ),
        VALID.splitlines()[3] + "\n" + VALID,
        VALID.rsplit("\n", 1)[0],
        VALID + "\n" + VALID,
        subprocess.TimeoutExpired(SECRET, timeout=120),
        subprocess.CompletedProcess([SECRET], 7, SECRET, SECRET),
        RuntimeError(SECRET),
    ],
)
def test_untrusted_or_incomplete_cli_response_is_blocked_without_leaking(
    response: str | Exception | subprocess.CompletedProcess[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    runner: Mock,
    capsys: pytest.CaptureFixture[str],
) -> None:
    out = tmp_path / "probe"
    monkeypatch.setattr(sys, "argv", ["probe", "--send-synthetic", "--out", str(out)])
    runner.side_effect = [
        subprocess.CompletedProcess([], 0, VERSION),
        subprocess.CompletedProcess([], 0, response, SECRET)
        if isinstance(response, str)
        else response,
    ]
    with pytest.raises(SystemExit, match="1"):
        main()
    assert runner.call_count == 2
    raw = (out / "probe.json").read_text(encoding="utf-8")
    assert SECRET not in raw + str(capsys.readouterr())
    report = json.loads(raw)
    assert report["status"] == "blocked" and report["unchanged"]
    assert report["validated"] == [] and report["error"]
