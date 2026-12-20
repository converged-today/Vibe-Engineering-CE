"""仅测 M3 入口和来源防护。实机改参、重开与回读另见 tests/live/m3_native.py。"""

import json
import shutil
import subprocess
import sys
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
type Record = dict[str, Any]


@pytest.mark.parametrize(
    ("params", "target", "reason"),
    [
        (["5"], "new", "固定公开 R04"),
        (["6"], "new", "4 → 5 mm"),
        (["4", "--rib-mm", "5"], "new", "各指定一次"),
        (["5"], "old", "已存在"),
        (["5"], "M0-20261219-Rexample", "历史包"),
    ],
)
def test_reject_before_launch(
    tmp_path: Path, params: list[str], target: str, reason: str
) -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("缺少本机 Node")
    source = tmp_path / "R04.native.json"
    source.write_bytes(b'{"name":"R04"}')
    old = tmp_path / "old"
    old.mkdir()
    out = tmp_path / target
    result = subprocess.run(
        [
            node,
            SCRIPTS / "m3_solidcraft.mjs",
            "--editor",
            tmp_path,
            "--source",
            source,
            "--out",
            out,
            "--rib-mm",
            *params,
        ],
        check=False,
        capture_output=True,
        encoding="utf-8",
        timeout=15,
    )
    assert result.returncode and reason in result.stderr
    assert source.read_bytes() == b'{"name":"R04"}'
    assert not list(old.iterdir()) and set(tmp_path.iterdir()) == {source, old}


@pytest.fixture
def checker(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(SCRIPTS))
    return import_module("m3_native_check")


def test_only_the_two_local_generators_are_allowed(
    tmp_path: Path, checker: ModuleType
) -> None:
    with pytest.raises(ValueError, match="不支持的生成程序"):
        checker.verify_pair(tmp_path, generator_name="../m3_solidcraft.mjs")


@pytest.mark.parametrize(
    ("generator", "claimed"),
    [
        ("m0_solidcraft.mjs", "m3_solidcraft.mjs"),
        ("m3_solidcraft.mjs", "m0_solidcraft.mjs"),
        ("m3_solidcraft.mjs", "legacy"),
    ],
)
def test_generators_cannot_substitute_for_each_other(
    tmp_path: Path, checker: ModuleType, generator: str, claimed: str
) -> None:
    digest = (
        "6ef794c37c95173a2341b2778e816ce4a6a777cbb99cc038b60b9391512579a7"
        if claimed == "legacy"
        else sha256((SCRIPTS / claimed).read_bytes()).hexdigest()
    )
    (tmp_path / "native.json").write_bytes(
        json.dumps({"generator_sha256": digest}).encode()
    )
    with pytest.raises(ValueError, match="生成程序已变化"):
        checker.verify_pair(tmp_path, generator_name=generator)


@pytest.fixture
def report(
    tmp_path: Path, checker: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> Record:
    # 仅在单测中为记录一致性检查绑定两组短字节，未模拟几何回读。
    rows: Record = {}
    for name, width in (("R04", 4), ("R05", 5)):
        row: Record = {
            "reopened": {"faces": 52, "parameter": {"expression": f"{width} mm"}}
        }
        for ext, key, pins in (
            ("native.json", "native_sha256", checker.NATIVE),
            ("step", "step_sha256", checker.STEP),
        ):
            data = (name + ext).encode()
            (tmp_path / f"{name}.{ext}").write_bytes(data)
            row[key] = sha256(data).hexdigest()
            monkeypatch.setitem(pins, name, row[key])
        png = b"\x89PNG\r\n\x1a\n" + name.encode()
        (tmp_path / f"{name}.png").write_bytes(png)
        row["png_sha256"] = sha256(png).hexdigest()
        rows[name] = row
    return {
        "embed_sha256": checker.EMBED,
        "data_sha256": checker.DATA,
        "edit": {
            "source_native_sha256": checker.NATIVE["R04"],
            "command": "parameters.change",
            "params": {"name": "ribThickness", "expression": "5 mm", "unit": "mm"},
        },
        "revisions": rows,
    }


@pytest.mark.parametrize("name", ["R04", "R05"])
@pytest.mark.parametrize("suffix", ["native.json", "step"])
def test_rehashing_a_replacement_is_rejected(
    tmp_path: Path, checker: ModuleType, report: Record, name: str, suffix: str
) -> None:
    (tmp_path / f"{name}.{suffix}").write_bytes(b"changed")
    key = suffix.split(".")[0] + "_sha256"
    report["revisions"][name][key] = sha256(b"changed").hexdigest()
    (tmp_path / "native.json").write_bytes(json.dumps(report).encode())
    with pytest.raises(ValueError, match=name + " 原生件或 STEP"):
        checker.verify(tmp_path)


@pytest.mark.parametrize(
    ("field", "reason"),
    [
        ("edit", "公开 R04"),
        ("command", "公开 R04"),
        ("source_native_sha256", "公开 R04"),
        ("embed_sha256", "离线编辑器"),
        ("data_sha256", "离线编辑器"),
        ("png", "截图"),
        ("expression", "驱动表达式"),
    ],
)
def test_wrong_provenance_or_reopen_is_rejected(
    tmp_path: Path, checker: ModuleType, report: Record, field: str, reason: str
) -> None:
    if field == "png":
        (tmp_path / "R05.png").write_bytes((tmp_path / "R04.png").read_bytes())
    elif field == "expression":
        report["revisions"]["R05"]["reopened"]["parameter"][field] = "4 mm"
    elif field in report:
        report[field] = None
    else:
        report["edit"][field] = "other"
    (tmp_path / "native.json").write_bytes(json.dumps(report).encode())
    with pytest.raises(ValueError, match=reason):
        checker.verify(tmp_path)


def test_report_cannot_change_during_readback(
    tmp_path: Path, checker: ModuleType, report: Record, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "native.json"
    path.write_bytes(json.dumps(report).encode())

    def replace(folder: Path, *, generator_name: str) -> Record:
        assert generator_name == "m3_solidcraft.mjs"
        digest = checker.check_public(folder)
        path.write_bytes(path.read_bytes() + b"\n")
        return {"native_report_sha256": digest}

    monkeypatch.setattr(checker, "verify_pair", replace)
    with pytest.raises(ValueError, match="回读期间"):
        checker.verify(tmp_path)


def test_check_does_not_overwrite_an_existing_file(tmp_path: Path) -> None:
    out = tmp_path / "geometry.json"
    out.write_bytes(b"old")
    result = subprocess.run(
        [
            sys.executable,
            "-B",
            "-X",
            "utf8",
            SCRIPTS / "m3_native_check.py",
            "--native",
            tmp_path,
            "--out",
            out,
        ],
        check=False,
        capture_output=True,
        encoding="utf-8",
        timeout=15,
    )
    assert result.returncode and "拒绝覆盖" in result.stderr
    assert out.read_bytes() == b"old"
