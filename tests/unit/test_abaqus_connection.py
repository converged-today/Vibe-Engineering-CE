"""第 04、07 章。合成启动器，验证隔离、回执、换版和拒绝路径，不派发作业。"""

import json
from pathlib import Path

import pytest
from test_agent_api import Workbench, _project
from vibe_engineering.agent import abaqus
from vibe_engineering.tools import engineering


def test_local_odb(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    bench = Workbench(tmp_path)
    assert not bench.post("abaqus-list")["ready"]
    project = _project()
    for row in project["systems"]:
        row.extend([0, "user"])
    bench.save(project, 1)
    monkeypatch.setattr(abaqus, "WINDOWS", True)
    exe = tmp_path.resolve() / "SMALauncherLE.exe"
    exe.write_bytes(b"synthetic launcher")
    config = bench.home / "abaqus.json"
    config.write_text(json.dumps({"launcher": str(exe), "sha256": abaqus.sha(exe)}))
    checks: list[Path] = []
    monkeypatch.setattr(abaqus, "probe", checks.append)
    assert bench.post("abaqus-check")["ready"]
    assert checks == [exe]
    assert bench.client.get("/api/personal/capabilities").json()["features"][
        "abaqus-odb"
    ]["available"]
    first = Path(bench.post("abaqus-list")["folder"])
    file = first / "case.odb"
    file.write_bytes(b"synthetic odb")
    assert bench.post("abaqus-list")["files"] == ["case.odb"]
    assert not bench.post("abaqus-list", second=True)["files"]
    bench.post("abaqus-read", {"name": "case.odb"}, second=True, error=409)
    bench.post("abaqus-read", {"name": "../case.odb"}, error=409)
    bench.post("abaqus-read", {"name": "case.odb", "path": "user.exe"}, error=409)
    target = {"name": "case.odb", "confirmed": True, "digest": abaqus.sha(file)}
    bench.post("abaqus-open", target, error=409)
    monkeypatch.setattr(engineering, "_odb", lambda file, exe: ("completed", "末帧 U"))
    read = bench.post("abaqus-read", {"name": "case.odb"})
    assert read["digest"] == abaqus.sha(file) and read["detail"] == "末帧 U"
    assert bench.post("rsi")["pending"] == 1
    bench.post("abaqus-open", dict(target, confirmed=False), error=409)
    opened = []
    monkeypatch.setattr(abaqus, "open_copy", lambda *args: opened.append(args))
    assert bench.post("abaqus-open", target)["launched"]
    assert len(opened) == 1 and opened[0][:2] == (exe, file)
    file.write_bytes(b"changed")
    bench.post("abaqus-open", target, error=409)
    exe.write_bytes(b"changed")
    assert not bench.post("abaqus-check")["ready"]
    assert checks == [tmp_path.resolve() / "SMALauncherLE.exe"]
    assert len(opened) == 1
