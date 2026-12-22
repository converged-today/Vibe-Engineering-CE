"""AC-063/064。两个窗口共享宿主，慢探测不能跨停用或卸载恢复就绪状态。"""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

import pytest
from test_agent_api import Data, Workbench
from vibe_engineering.agent.host import Host, Plugin


@pytest.mark.parametrize("operation", ["disable", "reinstall", "reprobe"])
def test_late_probe_cannot_reauthorize(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    bench = Workbench(tmp_path)
    ref = bench.connect("skill")
    entered = Event()
    finish = Event()
    probe = Host._probe

    def delayed(host: Host, plugin: Plugin, manifest: Data) -> Data:
        if not entered.is_set():
            entered.set()
            assert finish.wait(5)
        elif operation == "reprobe":
            raise ValueError("合成的新探测失败")
        return probe(host, plugin, manifest)

    monkeypatch.setattr(Host, "_probe", delayed)
    with ThreadPoolExecutor(1) as workers:
        late = workers.submit(
            bench.post, "probe", ref, second=operation == "reinstall", error=409
        )
        try:
            assert entered.wait(5)
            bench.post("disable", ref)
            if operation == "reinstall":
                bench.post("uninstall", ref)
                bench.post(
                    "install",
                    {
                        "source": {"kind": "directory", "path": "skill"},
                        "digest": ref["digest"],
                    },
                )
            if operation == "reprobe":
                bench.post("probe", ref, error=409)
        finally:
            finish.set()
        assert "失效" in late.result(timeout=5)["detail"]
    second = operation == "reinstall"
    plugin = bench.post("list", second=second)["plugins"][0]
    assert not plugin["tested"] and not plugin["enabled"]
    bench.post("enable", ref, second=second, error=409)
    monkeypatch.setattr(Host, "_probe", probe)
    bench.post("probe", ref, second=second)
    assert bench.post("enable", ref, second=second)["enabled"] is True
