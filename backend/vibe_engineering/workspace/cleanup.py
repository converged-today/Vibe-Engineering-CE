"""AC-072。只回收中断发布后未登记的会话对象，绝不遍历 CAD、作业或用户资料目录。"""

import os
import re
from dataclasses import dataclass
from threading import Lock
from time import monotonic
from typing import Any
from uuid import uuid4

from .project import Checkpoint, ProjectStore, ResyncRequired, _Project
from .project_files import MAX_CHECKPOINT_BYTES, ProjectFiles, entry, sync_directory
from .project_state import decode, encode_state

type Data = dict[str, Any]
_TTL = 600
_MAX_PREVIEWS = 32
_MAX_ITEMS = 256


@dataclass(frozen=True)
class _Candidate:
    digest: str
    size: int
    device: int
    inode: int
    mtime: int
    ctime: int

    @classmethod
    def stat(cls, digest: str, info: os.stat_result) -> "_Candidate":
        return cls(
            digest,
            info.st_size,
            info.st_dev,
            info.st_ino,
            info.st_mtime_ns,
            info.st_ctime_ns,
        )


@dataclass
class _Preview:
    project_id: str
    revision: int
    expires: float
    candidates: list[_Candidate]
    receipt: Data | None = None


def _scan(files: ProjectFiles) -> set[str]:
    found = set()
    if entry(files.objects, directory=True):
        for bucket in files.objects.iterdir():
            if re.fullmatch("[0-9a-f]{2}", bucket.name) and entry(
                bucket, directory=True
            ):
                for path in bucket.iterdir():
                    if re.fullmatch("[0-9a-f]{62}", path.name):
                        found.add(bucket.name + path.name)
    return found


def _protected(project: _Project, candidates: set[str]) -> set[str]:
    # 每次都核验所有登记，包括已被后续版本替换的保存点。旧库首条修订若不为 1，
    # 无法排除更早登记缺失，保留全部对象，等待用户核对备份。
    pending: dict[str, int | None] = {}
    last = 0
    for row in project.db.execute(project._select + " ORDER BY revision"):
        point = Checkpoint.verified(row, project.project_id, project.db)
        if point.revision != last + 1:
            raise OSError("工程历史不连续，无法安全回收。")
        last = point.revision
        pending[point.sha256] = point.size
    if not last or last != project.revision:
        raise OSError("缺少当前工程保存点。")
    protected = set(pending)
    possible = candidates - protected
    while pending:
        digest, size = pending.popitem()
        if size is None:
            info = entry(project.files.location(digest))
            if not info:
                raise OSError("被引用的工程对象缺失。")
            size = info.st_size
        body = project.files.read(digest, size)
        if possible:
            # 所有历史保存点中的报告、快照、附件和嵌套引用都参与保护。兼容旧版
            # JSON 转义，按摘要比对，不把任何工作台字段当作路径。
            contents = encode_state(decode(body)).lower()
            linked = set()
            for match in re.finditer(rb"[0-9a-f]{64,}", contents):
                text = match[0].decode("ascii")
                if len(text) == 64:
                    if text in possible:
                        linked.add(text)
                else:
                    linked.update(key for key in possible if key in text)
            # 保留可达对象的全部下游引用，包括在预览之后新建的中间对象。
            protected.update(linked)
            possible.difference_update(linked)
            pending.update(dict.fromkeys(linked))
    return protected


def _candidate(files: ProjectFiles, digest: str) -> _Candidate | None:
    try:
        path = files.location(digest)
        info = entry(path)
        if not info or not 0 < info.st_size <= MAX_CHECKPOINT_BYTES:
            return None
        identity = _Candidate.stat(digest, info)
        body = files.read(digest, identity.size)
        # 同名损坏内容与非工作台格式均留在原处，不按文件名猜测。
        if encode_state(decode(body)) != body:
            return None
        after = entry(path)
        if after and _Candidate.stat(digest, after) == identity:
            return identity
    except (OSError, ValueError, TypeError, RecursionError):
        pass
    return None


def _release(files: ProjectFiles, candidate: _Candidate) -> bool:
    digest = candidate.digest
    if _candidate(files, digest) != candidate:
        return False
    try:
        path = files.location(digest)
        current = entry(path)
        if not current or _Candidate.stat(digest, current) != candidate:
            return False
        path.unlink()
    except OSError:
        return False
    sync_directory(path.parent)
    return True


class Cleanup:
    """预览仅保留在当前服务，确认由服务器持有的名单决定，重送返回原回执。"""

    def __init__(self, project: ProjectStore):
        self.project = project
        self._plans: dict[str, _Preview] = {}
        self._lock = Lock()

    def preview(self, project_id: str, revision: int) -> Data:
        with self._lock, self.project._open(expected_id=project_id) as p:
            if revision != p.revision:
                raise ResyncRequired
            objects = _scan(p.files)
            protected = _protected(p, objects)
            staged = p.files.pending(objects)["staged"]
            items: list[_Candidate] = []
            for digest in sorted(objects - protected):
                if len(items) >= _MAX_ITEMS:
                    break
                item = _candidate(p.files, digest)
                if item is not None:
                    items.append(item)
            key = "cleanup-" + uuid4().hex
            if len(self._plans) >= _MAX_PREVIEWS:
                del self._plans[next(iter(self._plans))]
            self._plans[key] = _Preview(project_id, revision, monotonic() + _TTL, items)
            return {
                "project_id": project_id,
                "revision": revision,
                "preview_id": key,
                "candidates": [
                    {"sha256": item.digest, "bytes": item.size} for item in items
                ],
                "bytes": sum(item.size for item in items),
                "staged": staged,
                "protected": len(objects & protected),
                "skipped": len(objects - protected) - len(items),
            }

    def confirm(self, project_id: str, preview_id: str) -> Data:
        # 与 ProjectFiles.publish 共用 SQLite 写锁，从复查到删除期间不允许新登记。
        with self._lock:
            plan = self._plans.get(preview_id)
            if not plan or plan.project_id != project_id or monotonic() >= plan.expires:
                raise ResyncRequired
            with self.project._open(write=True, expected_id=project_id) as p:
                if plan.receipt is not None:
                    return plan.receipt.copy()
                if p.revision < plan.revision:
                    raise ResyncRequired
                protected = _protected(p, _scan(p.files))
                released = [
                    item.size
                    for item in plan.candidates
                    if item.digest not in protected and _release(p.files, item)
                ]
                plan.receipt = {
                    "project_id": project_id,
                    "revision": p.revision,
                    "preview_id": preview_id,
                    "removed": len(released),
                    "bytes": sum(released),
                    "skipped": len(plan.candidates) - len(released),
                }
                return plan.receipt.copy()
