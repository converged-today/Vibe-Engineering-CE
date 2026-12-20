"""两次独立改型的对照必须查证同一物理输入及所有位移，不能只看频率。"""

from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest


@pytest.fixture
def repeat(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    return import_module("m3_repeat")


def example() -> bytes:
    return (
        b"    1C\n    1Udemo\n    1UUSER\n"
        b"    1UDATE    19.december.2026   \n"
        b"    1UTIME    09:58:46   \n    1UPGM CalculiX\n"
        + b" -4  DISP    4  1\n -1    123   0.125\n"
        * 6
    )


def test_only_frd_clock_is_ignored(repeat: ModuleType) -> None:
    first = example()
    second = first.replace(b"09:58:46", b"10:12:08").replace(b"19.", b"20.")
    digest, clock = repeat.frd_body(first)
    digest2, clock2 = repeat.frd_body(second)
    assert digest == digest2
    assert clock == ["19.december.2026", "09:58:46"]
    assert clock2 == ["20.december.2026", "10:12:08"]
    for old, new in [(b"123", b"124"), (b"0.125", b"0.126"), (b"demo", b"demo2")]:
        assert digest != repeat.frd_body(first.replace(old, new, 1))[0]
    assert digest != repeat.frd_body(first + b"    1UTIME 10:00:00\n")[0]


@pytest.mark.parametrize(
    "bad",
    [
        b"    1C\n",
        example().replace(b"1UTIME", b"1UOTHER"),
        example().replace(b"1UDATE", b"1UTIME"),
        example().replace(b"09:58:46", b"09:58:46 xxx"),
        example().replace(b"DISP", b"OTHER", 1),
    ],
)
def test_bad_frd_header_or_mode(repeat: ModuleType, bad: bytes) -> None:
    with pytest.raises(ValueError, match="FRD"):
        repeat.frd_body(bad)


def report(key: str) -> dict[str, Any]:
    return {
        "attempt": "job-" + key,
        "state_sha256": "state-" + key,
        "release_id": "release-" + key,
        "r04": {"run_id": "Rbase"},
        "r05": {
            "run_id": "R" + key,
            "review_sha256": "review-" + key,
            "frd_sha256": "frd-" + key,
            "native_sha256": "native",
            "step_sha256": "step",
            "mesh_sha256": "mesh",
            "dat_sha256": "dat",
            "design_mass_kg": 0.18,
            "mesh_mass_kg": 0.181,
            "volume_mm3": 67000,
            "nodes": 100,
            "elements": 60,
            "frequencies_hz": [1, 2, 3, 4, 5, 6],
        },
        "frd_clock": key,
        "physical_sha256": "physical",
        "frd_body_sha256": "field",
    }


@pytest.mark.parametrize(
    "key",
    [
        "attempt",
        "release_id",
        "run_id",
        "r04",
        "nodes",
        "mesh_sha256",
        "frd_body_sha256",
        "physical_sha256",
        "dat_sha256",
        "frequencies_hz",
    ],
)
def test_stale_or_different_run_is_rejected(repeat: ModuleType, key: str) -> None:
    a, b = report("A"), report("B")
    assert repeat.compare(a, b)["same"]["nodes"] == 100
    if key in ("attempt", "release_id"):
        b[key] = a[key]
    elif key == "run_id":
        b["r05"][key] = a["r05"][key]
    elif key in b:
        b[key] = "changed"
    else:
        b["r05"][key] = "changed"
    with pytest.raises(ValueError):
        repeat.compare(a, b)


def test_misbound_run_stops_before_result_read(
    repeat: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(repeat, "raw", lambda _: b"{}")
    monkeypatch.setattr(repeat, "state_for", lambda *_: {"result": {"run_id": "RA"}})
    monkeypatch.setattr(repeat, "accept", lambda *_: pytest.fail("不应读取错误的运行"))
    with pytest.raises(ValueError, match="运行号"):
        repeat.inspect(tmp_path, "RB")
