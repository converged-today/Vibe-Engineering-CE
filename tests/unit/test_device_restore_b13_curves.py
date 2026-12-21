"""AC-025/071 · 曲面支承只持久化当前面号与命名选集，复核随对话失效。"""

import json
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

import pytest
from test_device_restore import (
    ARCHIVE,
    DEST,
    PACK,
    RESTORE,
    VERIFY,
    Row,
    _archive,
    _run,
    _session,
)
from test_device_restore_b11 import _reject
from test_device_restore_b12 import _assembly


def _curved() -> tuple[Row, dict[str, bytes]]:
    # 合成状态契约测试。仅改拓扑类型供恢复器复核，未对样本执行曲面识别。
    state, files = _assembly(2)
    version = state["nodes"][1]["stepMesh"]["versions"][0]
    key = version["topology"]["blob_sha256"]
    mapping = json.loads(files.pop(key))
    mapping["faces"][0]["kind"] = "BSpline surface"
    mapping["faces"][4]["kind"] = "Bezier surface"
    raw = json.dumps(mapping).encode("ascii")
    digest = sha256(raw).hexdigest()
    files[digest] = raw
    version["topology"] = {"blob_sha256": digest}
    version["support"]["sets"] = [{"name": "曲面", "ids": [10, 50]}]
    state["snaps"][0]["data"]["nodes"][1]["stepMesh"] = deepcopy(
        state["nodes"][1]["stepMesh"]
    )
    return state, files


def test_curves_restore_only_applied_ids(tmp_path: Path) -> None:
    state, files = _curved()
    _archive(tmp_path / ARCHIVE, state, files=files)
    _run(tmp_path, *PACK)
    _run(tmp_path, *RESTORE)
    _run(tmp_path, *VERIFY)
    recovered = _session(tmp_path / DEST, tmp_path / ARCHIVE)
    assert recovered["nodes"][1]["stepMesh"] == state["nodes"][1]["stepMesh"]
    assert (
        recovered["snaps"][0]["data"]["nodes"][1]["stepMesh"]
        == state["nodes"][1]["stepMesh"]
    )
    assert not recovered["jobs"] and recovered["paused"]


@pytest.mark.parametrize(
    "key",
    [
        "positions",
        "review",
        "confirmed",
        "review_sha256",
        "instances",
        "pairs",
        "transform_sha256",
        "candidates",
    ],
)
def test_curves_reject_stale_confirmation_in_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    state, files = _curved()
    selection = state["snaps"][0]["data"]["nodes"][1]["stepMesh"]["versions"][0][
        "support"
    ]
    selection[key] = True
    _reject(tmp_path, monkeypatch, state, files)
