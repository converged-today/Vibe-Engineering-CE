"""以运行号定位不可覆盖的合成证据。查证不改变工程及其判定。"""

import sqlite3
import stat
from contextlib import closing
from decimal import Decimal
from hashlib import file_digest, sha256
from os import stat_result
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Self

from pydantic import ConfigDict, Field, ValidationError, model_validator

from vibe_engineering.core.errors import Refused
from vibe_engineering.flow.models import Hz, Record, Run
from vibe_engineering.workspace.legacy_flow import imported, readonly
from vibe_engineering.workspace.store import FlowStore

# 阶次在浏览器的 JSON 数字中也必须能精确表示。
MAX_MODE = 2**53 - 1
type Mode = Annotated[int, Field(gt=0, le=MAX_MODE)]
type FieldBytes = Annotated[bytes, Field(min_length=1)]
type Text = Annotated[str, Field(pattern=r"\S")]


class InputSnapshot(Record):
    """随本次运行归档的合成输入说明。依赖项仅作文本展示。"""

    model_config = ConfigDict(str_strip_whitespace=False, revalidate_instances="always")

    geometry: Text
    materials: Text
    mesh: Text
    solver: Text
    output_requests: Text
    dependencies: list[Text]
    input_digest: str = Field(pattern=r"^[0-9a-f]{64}$")


class _FieldRef(Record):
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    size_bytes: int = Field(gt=0)


class _Archive[T](Record):
    # 原样保留日志中的缩进、换行。旧清单不含快照和日志。
    model_config = ConfigDict(str_strip_whitespace=False)

    run: Run
    modes: dict[Mode, Hz]
    fields: dict[Mode, T]
    input_snapshot: InputSnapshot | None = None
    log: Text | None = None

    @model_validator(mode="after")
    def check_evidence(self) -> Self:
        if (
            self.input_snapshot is not None
            and self.input_snapshot.input_digest != self.run.source.input_digest
        ):
            raise ValueError("快照摘要必须与本次运行登记的输入摘要一致")
        if self.run.status == "failed":
            if self.modes or self.fields:
                raise ValueError("失败运行不能附带频率表或场")
        elif self.modes.get(1) != self.run.value:
            raise ValueError("一阶频率必须与登记值相同")
        if not self.fields.keys() <= self.modes.keys():
            raise ValueError("场必须对应已记录的阶次")
        return self


def _registered(root: Path, run_id: str) -> Run:
    # 直接复用工程的回读校验。查证和归档都不能初始化示例数据或重建丢失的库。
    path = root / "flow.sqlite3"
    missing = Refused(
        "INVALID_PROJECT", "工作区缺少工程记录。", "请检查工作区或恢复备份。"
    )
    if _entry(path) is None:
        raise missing
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        if db.execute("PRAGMA schema_version").fetchone()[0] == 0:
            raise missing
        project = FlowStore._read(db)
    for run in project.runs:
        if run.run_id == run_id:
            return run
    raise Refused("RUN_NOT_FOUND", "工程中未登记该运行。", "请核对工作区与运行号。")


def _entry(path: Path, *, directory: bool = False) -> stat_result | None:
    """逐级检查固定路径，不跟随链接、Windows 联接或其他重解析点。"""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if (
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        or (directory and not stat.S_ISDIR(info.st_mode))
        or (not directory and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1))
    ):
        raise Refused(
            "INVALID_EVIDENCE_PATH",
            "证据路径或文件类型异常。",
            "请检查工作区中的文件和链接。",
        )
    return info


def _location(root: Path, run: Run) -> Path:
    parent = root / "evidence"
    _entry(parent, directory=True)
    # Windows 长路径下缩短目录键。回读仍逐项核对完整 Run，键冲突也不会串读。
    return parent / sha256(run.run_id.encode("utf-8")).hexdigest()[:32]


def _corrupt() -> Refused:
    return Refused(
        "EVIDENCE_CORRUPT",
        "归档清单不完整、已损坏或与登记运行不符。",
        "请从该运行的备份恢复证据。",
    )


def _read_manifest(folder: Path, run: Run) -> _Archive[_FieldRef]:
    manifest = folder / "manifest.json"
    checksum = folder / "manifest.sha256"
    try:
        if _entry(manifest) is None or _entry(checksum) is None:
            raise _corrupt()
        payload = manifest.read_bytes()
        if sha256(payload).hexdigest().encode("ascii") != checksum.read_bytes():
            raise _corrupt()
        archive = _Archive[_FieldRef].model_validate_json(payload, strict=True)
        if archive.run != run:
            raise _corrupt()
        return archive
    except (FileNotFoundError, ValidationError) as exc:
        raise _corrupt() from exc


def _field_available(folder: Path, mode: int, expected: _FieldRef) -> bool:
    return _available(folder / f"mode-{mode}.bin", mode, expected)


def _available(path: Path, mode: int, expected: _FieldRef) -> bool:
    info = _entry(path)
    if info is None:
        return False
    if info.st_size == expected.size_bytes:
        try:
            with path.open("rb") as stream:
                if file_digest(stream, "sha256").hexdigest() == expected.sha256:
                    return True
        except FileNotFoundError:
            return False
    raise Refused(
        "FIELD_CORRUPT",
        f"第 {mode} 阶场文件大小或摘要与归档不符。",
        "请恢复该运行对应阶次的原文件。",
    )


def archive_run(
    root: Path,
    run: Run,
    modes: dict[int, Decimal],
    fields: dict[int, bytes],
    *,
    input_snapshot: InputSnapshot | dict[str, object] | None = None,
    log: str | None = None,
) -> None:
    """将合成输入、日志及结果按运行一次归档，完整回读后再发布。"""
    if not isinstance(run, Run):
        raise Refused("INVALID_ARGUMENT", "运行记录无效。", "请提供已登记的运行。")
    root = root.resolve()
    if imported(root):
        raise readonly()
    registered = _registered(root, run.run_id)
    if registered != run:
        raise Refused(
            "RUN_MISMATCH",
            "运行与工程登记记录不符。",
            "请核对原始输入、结果发布版和一阶频率。",
        )
    try:
        sample = _Archive[FieldBytes].model_validate(
            {
                "run": registered,
                "modes": modes,
                "fields": fields,
                "input_snapshot": input_snapshot,
                "log": log,
            },
            strict=True,
        )
    except ValidationError as exc:
        raise Refused(
            "INVALID_ARGUMENT",
            "运行证据无效。",
            "请核对输入摘要、日志、频率和场文件。失败运行不得包含结果。",
        ) from exc

    target = _location(root, registered)
    duplicate = Refused(
        "ALREADY_ARCHIVED", "该运行已归档。", "请用独立运行号登记新的结果。"
    )
    if _entry(target, directory=True) is not None:
        raise duplicate
    target.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as temporary:
        folder = Path(temporary) / "run"
        folder.mkdir()
        refs = {}
        for mode, content in sample.fields.items():
            (folder / f"mode-{mode}.bin").write_bytes(content)
            refs[mode] = _FieldRef(
                sha256=sha256(content).hexdigest(), size_bytes=len(content)
            )
        manifest = _Archive[_FieldRef](
            run=registered,
            modes=sample.modes,
            fields=refs,
            input_snapshot=sample.input_snapshot,
            log=sample.log,
        )
        payload = manifest.model_dump_json().encode("utf-8")
        (folder / "manifest.json").write_bytes(payload)
        (folder / "manifest.sha256").write_bytes(
            sha256(payload).hexdigest().encode("ascii")
        )
        if _read_manifest(folder, registered) != manifest:
            raise _corrupt()
        for mode, ref in refs.items():
            if not _field_available(folder, mode, ref):
                raise _corrupt()
        try:
            folder.rename(target)
        except OSError as exc:
            # 另一写入者可能在回读期间先发布了同一运行。
            if _entry(target, directory=True) is not None:
                raise duplicate from exc
            raise


def read_run_evidence(
    store: FlowStore | Path, run_id: str, mode: int = 1
) -> dict[str, object]:
    """只校验指定运行的指定阶次，其他阶次仅展示清单中的频率。"""
    if (
        not isinstance(run_id, str)
        or not run_id
        or len(run_id) > 128
        or run_id.strip() != run_id
        or type(mode) is not int
        or not 1 <= mode <= MAX_MODE
    ):
        raise Refused(
            "INVALID_ARGUMENT", "查询参数无效。", "请核对运行号和正整数阶次。"
        )
    root = store.root if isinstance(store, FlowStore) else store.resolve()
    history = imported(root)
    archive = None
    if history:
        selected = next((r for r in history.project.runs if r.run_id == run_id), None)
        if not selected:
            raise Refused(
                "RUN_NOT_FOUND", "工程中未登记该运行。", "请核对工作区与运行号。"
            )
        run = selected
        content = history.manifest(run_id)
        if content is not None:
            try:
                archive = _Archive[_FieldRef].model_validate_json(content, strict=True)
            except ValidationError as exc:
                raise _corrupt() from exc
            if archive.run != run:
                raise _corrupt()
    else:
        run = _registered(root, run_id)
        folder = _location(root, run)
        if _entry(folder, directory=True):
            archive = _read_manifest(folder, run)
    archived = archive is not None
    if not archive:
        archive = _Archive[_FieldRef](
            run=run, modes={1: run.value} if run.value is not None else {}, fields={}
        )
    if run.status == "completed" and mode not in archive.modes:
        raise Refused(
            "MODE_NOT_FOUND", "该运行未记录指定阶次。", "请选择频率表中已有的阶次。"
        )
    ref = archive.fields.get(mode)
    status = "unattached"
    if ref is not None:
        available = (
            _available(history.asset(ref.sha256), mode, ref)
            if history
            else _field_available(folder, mode, ref)
        )
        status = "available" if available else "missing"
    return {
        "run": run.model_dump(mode="json"),
        "input_snapshot": (
            archive.input_snapshot.model_dump(mode="json")
            if archive.input_snapshot is not None
            else None
        ),
        "log": archive.log,
        "frequencies": [
            {"mode": number, "hz": format(hz, "f") if hz else "0"}
            for number, hz in sorted(archive.modes.items())
        ],
        "selected_mode": mode if run.status == "completed" else None,
        "field": {
            "status": status,
            "sha256": ref.sha256 if ref else None,
            "size_bytes": ref.size_bytes if ref else None,
        },
        "archived": archived,
    }
