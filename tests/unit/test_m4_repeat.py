"""独立运行及振型场检查。"""

import importlib
import struct
import zlib
from base64 import b64encode
from pathlib import Path
from types import ModuleType

import pytest


@pytest.fixture
def cli(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    return importlib.import_module("m4_repeat")


def vtu(run: str) -> bytes:
    token = run.encode() + b"\0"
    block = zlib.compress(token)
    header = struct.pack("<4I", 1, 32768, len(token), len(block))
    return (
        b'<Array type="String" Name="run_id" NumberOfTuples="1" format="binary">\n'
        + b64encode(header)
        + b64encode(block)
        + b"\n</Array>"
    )


def test_only_bound_run_value_is_ignored(cli: ModuleType) -> None:
    a, b = vtu("R0001"), vtu("R0002")
    assert cli.vtu_body(a, "R0001") == cli.vtu_body(b, "R0002")
    assert cli.vtu_body(a + b"data", "R0001") != cli.vtu_body(b, "R0002")
    for invalid in (b"", a + b, b, a.replace(b"AQAA", b"QQAA")):
        with pytest.raises(ValueError, match="VTU"):
            cli.vtu_body(invalid, "R0001")


@pytest.mark.parametrize(
    "key", ["attempt", "run_id", "dat_sha256", "vtu_body_sha256", "frd_body_sha256"]
)
def test_same_run_or_changed_data_rejected(cli: ModuleType, key: str) -> None:
    hashes = dict.fromkeys(["dat_sha256", "vtu_body_sha256", "frd_body_sha256"], "abc")
    left = {"attempt": "a", "run_id": "R0001", "shared": hashes}
    right = {"attempt": "b", "run_id": "R0002", "shared": dict(hashes)}
    if key in hashes:
        right["shared"] = {**hashes, key: "changed"}
    else:
        right[key] = left[key]
    with pytest.raises(ValueError):
        cli.compare(left, right)


def test_public_four_repeat(cli: ModuleType) -> None:
    folder = (
        Path(__file__).resolve().parents[3]
        / "outputs/Vibe-Engineering-CE/Fixed-Conditions"
    )
    if not all(
        (folder / name / "validation.json").is_file()
        for name in ("candidate", "repeat")
    ):
        pytest.skip("本机未提供固定公开件两次运行")
    data = cli.compare(
        cli.inspect(folder / "candidate", 16), cli.inspect(folder / "repeat", 25)
    )
    assert [row["run_id"] for row in data["runs"]] == ["Rfukhnj88", "Rtqs14l5h"]
    assert data["same"]["frequencies_hz"] == [
        4574.842,
        5198.598,
        5470.868,
        5472.393,
        5950.745,
        9256.640,
    ]
