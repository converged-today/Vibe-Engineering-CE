"""AC-002/026 · 只读复核参数修订、原始文件和导出的 STEP。"""

import math
import re
from typing import Any
from zipfile import ZipFile

from vibe_engineering.solver.step_source import MAX_STEP, InvalidStep, inspect_source
from vibe_engineering.workspace.portable import Invalid, checked_digest
from vibe_engineering.workspace.project_state import decode

type Row = dict[str, Any]
_SCALAR = re.compile(
    r"([+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?)\s*([A-Za-z]*)"
)
_UNITS = {"", "mm", "cm", "m", "in", "ft", "deg", "rad"}
_META = {
    "kind",
    "name",
    "rev",
    "units",
    "source_sha256",
    "native_sha256",
    "step_sha256",
    "solids",
    "volume_mm3",
    "size_mm",
    "params",
    "edits",
}


def _check(ok: object) -> None:
    if not ok:
        raise Invalid("原生参数源件、驱动修订、回读摘要或 STEP 索引不一致。")


def _number(n: Any) -> bool:
    return type(n) in (int, float) and math.isfinite(n)


def _fields(p: Row) -> None:
    _check(
        isinstance(p["name"], str)
        and p["name"]
        and isinstance(p["unit"], str)
        and isinstance(p["expression"], str)
    )


def _check_edit(edit: Row) -> None:
    _check(edit.keys() == {"name", "unit", "expression"} and edit["unit"] in _UNITS)
    _fields(edit)


def _parameters(meta: Row, declared: dict[str, tuple[str, str]]) -> None:
    params = meta["params"]
    _check(isinstance(params, list) and params)
    saved: dict[str, Row] = {}
    for p in params:
        _check(
            p.keys() == {"name", "unit", "expression", "value"} and _number(p["value"])
        )
        _fields(p)
        _check(p["name"] not in saved)
        saved[p["name"]] = p
    for name, (expression, unit) in declared.items():
        _check(
            name in saved
            and saved[name]["unit"] == unit
            and saved[name]["expression"] == expression
        )
    _check(isinstance(meta["edits"], list))
    last = {}
    for edit in meta["edits"]:
        _check_edit(edit)
        match = _SCALAR.fullmatch(edit["expression"])
        if not match or not math.isfinite(float(match[1])) or match[2] != edit["unit"]:
            raise Invalid("已登记的驱动值或单位无效。")
        name = edit["name"]
        _check(name in saved and saved[name]["unit"] == edit["unit"])
        last[name] = edit["expression"], float(match[1])
    for name, (expr, value) in last.items():
        _check(
            saved[name]["expression"] == expr
            and abs(saved[name]["value"] - value) <= 1e-5
        )


class Parametric:
    """按文件内容去重。各快照独立解析设计索引，未保存的草稿不当作设计。"""

    def __init__(self, archive: ZipFile, roles: dict[int, str]) -> None:
        self._zip = archive
        self._roles = roles
        self._docs: dict[str, tuple[int, dict[str, tuple[str, str]]]] = {}
        self._steps: set[str] = set()

    def _file(self, ref: Row, role: str) -> str:
        _check(ref.keys() == {"blob_sha256"})
        self._roles[id(ref)] = role
        key = checked_digest(ref["blob_sha256"])
        if role == "step" and key not in self._steps:
            info = self._zip.getinfo("blobs/" + key)
            _check(
                0 < info.file_size <= MAX_STEP
                and inspect_source(self._zip.read(info)) == "mm"
            )
            self._steps.add(key)
        elif role == "document" and key not in self._docs:
            raw = self._zip.read("blobs/" + key)
            doc = decode(raw.removeprefix(b"\xef\xbb\xbf"))
            if not isinstance(doc, dict):
                raise Invalid("原生参数文档格式无效。")
            _check(
                doc.get("units") == "mm"
                and isinstance(doc.get("name"), str)
                and isinstance(doc.get("features"), list)
                and doc["features"]
            )
            params = doc.get("params", [])
            _check(isinstance(params, list))
            declared = {}
            for param in params:
                name = param["name"]
                _check(
                    isinstance(name, str)
                    and name
                    and name not in declared
                    and isinstance(param["expr"], str)
                    and isinstance(param["unit"], str)
                )
                declared[name] = (param["expr"], param["unit"])
            self._docs[key] = len(doc["features"]), declared
        return key

    def _model(self, model: Row, records: dict[tuple[str, str], Row]) -> str:
        _check(
            model.keys() == {"name", "source", "records", "draft"}
            and isinstance(model["name"], str)
            and model["name"].strip()
            and isinstance(model["records"], list)
        )
        source = self._file(model["source"], "document")
        draft = model["draft"]
        _check(
            draft.keys() == {"edits", "redo"}
            and isinstance(draft["edits"], list)
            and isinstance(draft["redo"], list)
        )
        for edit in draft["edits"] + draft["redo"]:
            # 重建失败的编辑仍可在草稿中撤销，不求值，不作为生效参数。
            _check_edit(edit)
        for i, row in enumerate(model["records"], 1):
            _check(
                row.keys() == {"native", "step", "metadata", "time"}
                and isinstance(row["time"], str)
                and 0 < len(row["time"]) <= 80
            )
            native = self._file(row["native"], "document")
            step = self._file(row["step"], "step")
            m = row["metadata"]
            rev = f"R{i:02}"
            _check(
                m.keys() == _META
                and m["kind"] == "solidcraft-parametric-v1"
                and m["rev"] == rev
                and m["name"] == model["name"]
                and m["units"] == "mm"
                and m["source_sha256"] == source
                and m["native_sha256"] == native
                and m["step_sha256"] == step
                and type(m["solids"]) is int
                and m["solids"] > 0
                and _number(m["volume_mm3"])
                and m["volume_mm3"] > 0
                and isinstance(m["size_mm"], list)
                and len(m["size_mm"]) == 3
                and all(_number(d) and d > 0 for d in m["size_mm"])
            )
            n, params = self._docs[native]
            _check(n == self._docs[source][0])
            _parameters(m, params)
            records[source, rev] = m
        return source

    def inspect(self, state: Row) -> None:
        records: dict[tuple[str, str], Row] = {}
        try:
            if "parametric" in state:
                index = state["parametric"]
                _check(
                    index.keys() == {"active", "models"}
                    and isinstance(index["models"], list)
                )
                sources = set()
                for model in index["models"]:
                    source = self._model(model, records)
                    _check(source not in sources)
                    sources.add(source)
                _check(
                    index["active"] in sources or not sources and not index["active"]
                )
            for node in state["nodes"]:
                if "parametricRevision" not in node:
                    continue
                m = node["parametricRevision"]
                _check(
                    node["type"] == "part"
                    and records.get((m["source_sha256"], m["rev"])) == m
                    and node["stepMesh"]["source"] == {"blob_sha256": m["step_sha256"]}
                )
                for version in node["stepMesh"]["versions"]:
                    _check(
                        version["source_unit"] == "mm"
                        and version["solids"] == m["solids"]
                        and abs(version["volume_mm3"] / m["volume_mm3"] - 1) < 1e-5
                    )
        except (
            InvalidStep,
            KeyError,
            TypeError,
            ValueError,
            AttributeError,
            ArithmeticError,
        ) as exc:
            raise Invalid("原生参数草稿、设计记录或几何来源无效。") from exc
