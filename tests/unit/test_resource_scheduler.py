"""第 05 章 AC-038。合成任务、内存事件和可控磁盘探测，无外部进程。"""

import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from threading import Event
from typing import Literal

import pytest
from vibe_engineering.solver.scheduler import (
    DispatchKey,
    LocalScheduler,
    Resources,
    SchedulerState,
)

A = Resources(cpu_threads=6, memory_mib=10240)
B = Resources(cpu_threads=4, memory_mib=6144)
C = Resources(cpu_threads=2, memory_mib=4096)


class Task:
    def __init__(self, root: Path, index: int):
        folder = root / f"job-{index:032x}"
        folder.mkdir()
        self.key: DispatchKey = (folder, f"ticket-{index:032x}", b"receipt")
        self.started = Event()
        self.finish = Event()
        self.dropped = Event()

    def run(self) -> None:
        self.started.set()
        self.finish.wait(6)

    def send(self, queue: LocalScheduler, resources: Resources) -> None:
        queue.submit(
            self.run, abandon=self.dropped.set, key=self.key, resources=resources
        )

    def move(
        self, queue: LocalScheduler, action: Literal["up", "top"]
    ) -> SchedulerState:
        return queue.prioritize(
            job_id=self.key[0].name, ticket_id=self.key[1], action=action
        )


@contextmanager
def tasks(queue: LocalScheduler, root: Path, count: int) -> Iterator[list[Task]]:
    items = [Task(root, i) for i in range(count)]
    try:
        yield items
    finally:
        queue.shutdown()
        for item in items:
            item.finish.set()
        queue.shutdown(wait=True)


def wait_for_running(queue: LocalScheduler, n: int) -> None:
    end = time.monotonic() + 3
    while queue.state().running != n:
        assert time.monotonic() < end
        time.sleep(0.005)


def test_budget_priority_backfill_pause_and_lower_limit(tmp_path: Path) -> None:
    queue = LocalScheduler(max_running=2)
    with tasks(queue, tmp_path, 4) as (a, b, c, d):
        a.send(queue, A)
        assert a.started.wait(3)
        queue.configure(paused=True)
        c.send(queue, C)
        d.send(queue, Resources(cpu_threads=9))
        b.send(queue, B)
        with pytest.raises(ValueError):
            queue.prioritize(job_id=b.key[0].name, ticket_id=c.key[1], action="top")
        with pytest.raises(ValueError):
            a.move(queue, "top")
        assert b.move(queue, "up").pending[1].ticket_id == b.key[1]
        paused = b.move(queue, "top")
        assert [p.ticket_id for p in paused.pending] == [b.key[1], c.key[1], d.key[1]]
        assert "暂停" in paused.pending[0].reason and not c.started.is_set()
        assert queue.withdraw(a.key) == "claimed"
        resumed = queue.configure(paused=False)
        assert "尚缺 2 个线程" in resumed.pending[0].reason
        assert not resumed.pending[1].reason
        assert "超过上限，至少需要 9 个线程" in resumed.pending[2].reason
        assert c.started.wait(3) and not b.started.is_set()
        snapshot = queue.state()
        assert (
            snapshot.running,
            snapshot.used_cpu_threads,
            snapshot.used_memory_mib,
        ) == (2, 8, 14336)
        reduced = queue.configure(max_running=1, cpu_threads=4, memory_mib=6144)
        assert reduced.running == 2 and reduced.used_cpu_threads == 8
        a.finish.set()
        wait_for_running(queue, 1)
        assert not b.started.is_set()
        c.finish.set()
        assert b.started.wait(3)
        assert queue.withdraw(d.key) == "withdrawn"
        assert queue.state().queued == 0 and not d.started.is_set()
        b.finish.set()
        wait_for_running(queue, 0)
        assert queue.state().used_memory_mib == queue.state().used_cpu_threads == 0


@pytest.mark.parametrize("withdraw", [True, False])
def test_only_actual_backfills_count_towards_reservation(
    tmp_path: Path, withdraw: bool
) -> None:
    queue = LocalScheduler(max_running=2)
    with tasks(queue, tmp_path, 5) as (a, b, c, d, e):
        a.send(queue, A)
        assert a.started.wait(3)
        b.send(queue, B)
        for _ in range(20):
            assert queue.state().pending[0].reason == "尚缺 2 个线程。"
        for item in (c, d):
            item.send(queue, C)
            assert item.started.wait(3)
            item.finish.set()
            wait_for_running(queue, 1)
        e.send(queue, C)
        assert "保留资源" in queue.state().pending[1].reason
        assert not e.started.is_set()
        if withdraw:
            assert queue.withdraw(b.key) == "withdrawn"
            assert e.started.wait(3) and not b.started.is_set()
        else:
            a.finish.set()
            assert b.started.wait(3) and e.started.wait(3)
            assert queue.state().used_cpu_threads == 6


def test_temp_disk_failure_rechecks_without_polling_or_leaking_paths(
    tmp_path: Path,
) -> None:
    temp = Path(tempfile.gettempdir())
    available: dict[Path, int] = {}
    failed = Event()

    def probe(path: Path) -> int:
        if path not in available:
            failed.set()
            raise OSError("private path: " + str(path))
        return available[path]

    queue = LocalScheduler(
        disk_free_mib=probe, reserve_disk_mib=20, disk_recheck_seconds=0.025
    )
    with tasks(queue, tmp_path, 2) as (a, b):
        available[a.key[0]] = 120
        a.send(queue, Resources(disk_mib=100, uses_temp=True))
        assert failed.wait(3)
        blocked = queue.state()
        assert "无法核实" in blocked.pending[0].reason
        assert (
            str(temp) not in blocked.model_dump_json()
            and str(tmp_path) not in blocked.model_dump_json()
        )
        available[temp] = 90
        assert "尚缺 30 MiB" in queue.state().pending[0].reason
        available[a.key[0]] = 105
        available[temp] = 500
        assert "尚缺 15 MiB" in queue.state().pending[0].reason
        assert not a.started.is_set()
        available[a.key[0]] = 120
        assert a.started.wait(3)
        a.finish.set()
        wait_for_running(queue, 0)
        available[b.key[0]] = 120
        available[temp] = 0
        b.send(queue, Resources(disk_mib=100))
        assert b.started.wait(3)


def test_disk_reservation_is_atomic_and_retry_stops_on_close(tmp_path: Path) -> None:
    free = 130
    queue = LocalScheduler(
        max_running=2,
        reserve_disk_mib=20,
        disk_free_mib=lambda path: free,
        disk_recheck_seconds=0.02,
    )
    with tasks(queue, tmp_path, 3) as (a, b, c):
        need = Resources(disk_mib=60)
        a.send(queue, need)
        b.send(queue, need)
        assert a.started.wait(3)
        assert "尚缺 10 MiB" in queue.state().pending[0].reason
        assert not b.started.is_set()
        a.finish.set()
        assert b.started.wait(3)
        c.send(queue, need)
        assert "尚缺 10 MiB" in queue.state().pending[0].reason
        queue.shutdown()
        free = 1000
        assert c.dropped.is_set() and not c.started.wait(0.08)


def test_invalid_budget_is_atomic_and_memory_shortage_is_visible(
    tmp_path: Path,
) -> None:
    queue = LocalScheduler(max_running=2, memory_mib=12288)
    with tasks(queue, tmp_path, 2) as (a, b):
        original = queue.state()
        for n in (0, -1, 1025, True):
            with pytest.raises(ValueError):
                queue.configure(paused=True, cpu_threads=n)
        with pytest.raises(ValueError):
            queue.configure(memory_mib=1048577)
        with pytest.raises(ValueError):
            queue.configure(reserve_disk_mib=-1)
        assert queue.state() == original
        a.send(queue, A)
        assert a.started.wait(3)
        b.send(queue, C)
        assert "尚缺 2048 MiB 内存" in queue.state().pending[0].reason
        queue.configure(memory_mib=16384)
        assert b.started.wait(3)


def test_read_never_dispatches_and_disk_block_does_not_starve_other_jobs(
    tmp_path: Path,
) -> None:
    probed = Event()
    free = 0

    def probe(path: Path) -> int:
        observed = free
        probed.set()
        return observed

    queue = LocalScheduler(disk_free_mib=probe, disk_recheck_seconds=30)
    with tasks(queue, tmp_path, 3) as (a, b, c):
        a.send(queue, Resources(disk_mib=10))
        assert probed.wait(3)
        free = 20
        for _ in range(5):
            assert queue.state().pending[0].reason == ""
        assert not a.started.is_set()
        free = 0
        b.send(queue, Resources(cpu_threads=100))
        c.send(queue, Resources())
        assert c.started.wait(3)
        assert not a.started.is_set() and not b.started.is_set()
        assert queue.state().pending[0].job_id == a.key[0].name
        queue.configure(paused=True)
        free = 20
        c.finish.set()
        wait_for_running(queue, 0)
        assert not a.started.is_set()
        queue.configure(paused=False)
        assert a.started.wait(3)


def test_invalid_identity_is_never_listed_and_anonymous_work_has_no_identifier(
    tmp_path: Path,
) -> None:
    queue = LocalScheduler(paused=True)
    with tasks(queue, tmp_path, 1) as (a,):
        for bad in ((tmp_path / "private", a.key[1], b""), (a.key[0], "private", b"")):
            with pytest.raises(ValueError):
                queue.submit(a.run, abandon=a.dropped.set, key=bad)
        queue.submit(a.run, abandon=a.dropped.set)
        assert queue.state().queued == 1 and not queue.state().pending
        queue.configure(paused=False)
        assert a.started.wait(3)


def test_desktop_services_share_limits_and_release_on_completion(
    tmp_path: Path,
) -> None:
    from vibe_engineering.solver.desktop_budget import DesktopBudget

    db = tmp_path / "调度 记录.sqlite3"
    first, second = [
        LocalScheduler(
            max_running=2, desktop=DesktopBudget(db), disk_recheck_seconds=0.05
        )
        for _ in range(2)
    ]
    a, b, c = [Task(tmp_path, n) for n in range(3)]
    try:
        a.send(first, A)
        assert a.started.wait(2)
        b.send(second, B)
        c.send(second, C)
        assert c.started.wait(2) and not b.started.is_set()
        c.finish.set()
        wait_for_running(second, 0)
        until = time.monotonic() + 3
        while "尚缺 2 个线程" not in second.state().pending[0].reason:
            assert time.monotonic() < until
            time.sleep(0.01)
        first.configure(max_running=1)
        second.configure(cpu_threads=12)
        assert not b.started.wait(0.12)
        a.finish.set()
        assert b.started.wait(2)
    finally:
        for t in a, b, c:
            t.finish.set()
        first.shutdown(wait=True)
        second.shutdown(wait=True)


def test_desktop_reservations_are_atomic_and_fail_closed(tmp_path: Path) -> None:
    from concurrent.futures import ThreadPoolExecutor

    from vibe_engineering.solver.desktop_budget import DesktopBudget

    db = tmp_path / "desktop.sqlite3"
    clients = [DesktopBudget(db) for _ in range(5)]
    scheduler = LocalScheduler()
    try:
        state = scheduler.state()

        def reserve(n: int) -> str:
            return clients[n].claim(str(n), C, state, 1000)

        with ThreadPoolExecutor(5) as pool:
            results = list(pool.map(reserve, range(5)))
        assert results.count("") == 1
        idx = results.index("")
        other = clients[(idx + 1) % 5]
        other.release(str(idx))
        assert "上限" in other.claim("new", C, state, 1000)
        clients[idx].release(str(idx))
        assert not other.claim("new", C, state, 1000)
        db.rename(tmp_path / "original")
        DesktopBudget(db)
        assert "无法核实" in reserve(0)
    finally:
        scheduler.shutdown()
