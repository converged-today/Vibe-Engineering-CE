"""核对指定端盖对比包。清单的文件名与请求参数都不能指定磁盘路径。"""

import stat
from decimal import Decimal, InvalidOperation
from hashlib import file_digest, sha256
from math import isclose
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, PositiveFloat, PositiveInt

from vibe_engineering.core.errors import Refused

REVISIONS = ("R04", "R05")
FILES = ("comparison.json", "R04.json", "R05.json")
type Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class _Record(BaseModel):
    # 只解析绑定所需字段，响应保留原始 JSON 字节。
    model_config = ConfigDict(strict=True, allow_inf_nan=False)


class _Binding(_Record):
    run_id: str = Field(pattern=r"\S")
    review_sha256: Digest


class _Manifest(_Record):
    sha256: dict[str, Digest]
    runs: dict[str, _Binding]


class _Summary(_Record):
    revision: str
    run_id: str
    design_mass_kg: PositiveFloat
    mesh_mass_kg: PositiveFloat
    nodes: PositiveInt
    elements: PositiveInt
    frequencies_hz: list[float] = Field(min_length=6, max_length=6)
    review_sha256: Digest | None = None
    source_sha256: dict[str, Digest] | None = None
    result_sha256: dict[str, Digest] | None = None
    job_id: str | None = None
    ticket_id: str | None = None
    dat_hz: list[str] | None = None


class _Comparison(_Record):
    r04: _Summary
    r05: _Summary
    pairs: list[object]


class _Mode(_Record):
    mode: int
    dat_hz: str
    field: str | None = None
    vectors: list[tuple[float, float, float]] | None = None


class _View(_Record):
    revision: str
    run: str
    hashes: dict[str, str]
    fields: list[_Mode] = Field(min_length=6, max_length=6)
    job: str | None = None
    ticket: str | None = None
    vtu_sha256: Digest | None = None
    mass: PositiveFloat | None = None
    mesh_mass_g: PositiveFloat | None = None
    points: list[tuple[int, float, float, float]] | None = None


def _check_view(raw: bytes, revision: str, run: _Binding, summary: _Summary) -> None:
    view = _View.model_validate_json(raw)
    if not (
        revision == summary.revision == view.revision
        and run.run_id == summary.run_id == view.run
        and run.review_sha256 == view.hashes.get("review.json")
        and summary.review_sha256 in (None, run.review_sha256)
        and summary.job_id in (None, view.job)
        and summary.ticket_id in (None, view.ticket)
    ):
        raise ValueError("运行或复核记录错配")
    if summary.source_sha256 is not None and view.hashes != (
        summary.source_sha256 | {"review.json": run.review_sha256}
    ):
        raise ValueError("输入文件归属不符")
    if summary.result_sha256 is not None:
        vtu = [v for k, v in summary.result_sha256.items() if k.endswith(".vtu")]
        if vtu != [view.vtu_sha256]:
            raise ValueError("场文件归属不符")
    if view.mass not in (None, summary.design_mass_kg) or (
        view.mesh_mass_g is not None
        and not isclose(view.mesh_mass_g, summary.mesh_mass_kg * 1000, rel_tol=1e-12)
    ):
        raise ValueError("设计或网格质量不符")
    if summary.dat_hz is not None and summary.dat_hz != [f.dat_hz for f in view.fields]:
        raise ValueError("原始频率表不符")
    for i, (mode, hz) in enumerate(
        zip(view.fields, summary.frequencies_hz, strict=True), 1
    ):
        if mode.mode != i or hz < 0 or Decimal(mode.dat_hz) != Decimal(str(hz)):
            raise ValueError("阶次或频率错配")
        if mode.field not in (None, f"MODE_{i}") or (
            view.points is not None
            and (not mode.vectors or len(mode.vectors) != len(view.points))
        ):
            raise ValueError("振型名称或节点覆盖不符")


def _file(root: Path, name: str) -> Path:
    path = root / name
    for entry in (root, path):
        info = entry.lstat()
        if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("不接受重解析点")
        if entry == root:
            if not stat.S_ISDIR(info.st_mode):
                raise ValueError("归档目录无效")
        elif not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("只接受独立的普通文件")
    return path


class ModalArchive:
    def __init__(self, root: Path) -> None:
        self.root = root.absolute()
        self._verified = False
        try:
            self._manifest = _file(self.root, "manifest.json").read_bytes()
        except (OSError, ValueError):
            # 配置失效时只拒绝查证入口，其他单机功能仍可用。
            self._manifest = b""

    def read(self, revision: str | None) -> bytes:
        if revision is not None and revision not in REVISIONS:
            raise Refused("MODAL_NOT_FOUND", "找不到指定修订。", "请选择 R04 或 R05。")
        try:
            return self._read(
                "comparison.json" if revision is None else revision + ".json"
            )
        except (OSError, ValueError, InvalidOperation) as exc:
            raise Refused(
                "EVIDENCE_CORRUPT",
                "模态对比包缺失、已变化或与指定运行不符。",
                "请核对原始对比包和两版运行记录。更换归档后需重启服务。",
            ) from exc

    def _read(self, selected: str) -> bytes:
        if _file(self.root, "manifest.json").read_bytes() != self._manifest:
            raise ValueError("启动后清单有变化")
        manifest = _Manifest.model_validate_json(self._manifest)
        if set(manifest.sha256) != set(FILES) or set(manifest.runs) != set(REVISIONS):
            raise ValueError("清单内容不完整")

        # 首次核对两个场的归属。之后仍逐文件计算摘要，不缓存或重复解析振型数组。
        initial = not self._verified
        data: dict[str, bytes] = {}
        for name in FILES:
            with _file(self.root, name).open("rb") as stream:
                if name == selected or initial:
                    data[name] = stream.read()
                    actual = sha256(data[name]).hexdigest()
                else:
                    actual = file_digest(stream, "sha256").hexdigest()
            if actual != manifest.sha256[name]:
                raise ValueError("归档摘要不符")
        if initial:
            report = _Comparison.model_validate_json(data["comparison.json"])
            _check_view(data["R04.json"], "R04", manifest.runs["R04"], report.r04)
            _check_view(data["R05.json"], "R05", manifest.runs["R05"], report.r05)
            self._verified = True
        return data[selected]
