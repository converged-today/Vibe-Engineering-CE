"""第 10、12 章的解析算例。无项目写入、求解或采信权限。"""

import json
from hashlib import sha256
from types import ModuleType
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from vibe_engineering.solver import structural_bench, thermal_bench
from vibe_engineering.workspace.project_state import decode

router = APIRouter(prefix="/api/personal/analysis-bench")
type Record = dict[str, Any]


def _module(request: Request, kind: str) -> ModuleType:
    if not request.headers.get("x-ve-workspace"):
        raise HTTPException(409, "请先核对本机工作区。")
    if kind in ("harmonic", "transient", "plastic", "buckling"):
        return structural_bench
    if kind in ("fatigue", "steady_heat", "transient_heat", "thermal_stress"):
        return thermal_bench
    raise HTTPException(404, "未知算例。")


def _normalize(value: Any) -> Any:
    # 浏览器往返后，整数值可能由 1.0 变为 1。保留数组顺序与小数精度。
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, list):
        return [_normalize(x) for x in value]
    if isinstance(value, dict):
        return {k: _normalize(v) for k, v in value.items()}
    return value


def _canonical(data: Record) -> bytes:
    return json.dumps(
        data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


async def _read(request: Request, fields: set[str], limit: int) -> Record:
    data = bytearray()
    async for block in request.stream():
        if len(data) + len(block) > limit:
            raise HTTPException(413, "算例文件过大。")
        data.extend(block)
    try:
        obj = decode(data)
        if (
            not isinstance(obj, dict)
            or obj.keys() != fields
            or not isinstance(obj["params"], dict)
        ):
            raise ValueError
        _canonical(obj)
        return obj
    except (ValueError, RecursionError) as error:
        raise HTTPException(422, "请检查 JSON 字段、重复键和数值范围。") from error


def _run(module: ModuleType, kind: str, obj: Record, verify: bool) -> Record:
    params = obj["params"]
    frozen = {"schema": 1, "kind": kind, "params": params}
    try:
        digest = sha256(_canonical(_normalize(frozen))).hexdigest()
        if verify:
            if (
                type(obj["schema"]) is not int
                or obj["schema"] != 1
                or obj["kind"] != kind
                or obj["input_sha256"] != digest
            ):
                raise HTTPException(409, "回读的算例、版本或输入摘要不符。")
            if not isinstance(obj["observed"], dict):
                raise ValueError("缺少回读数据。")
            result = {
                "kind": kind,
                "input_sha256": digest,
                **module.verify(kind, params, obj["observed"]),
            }
        else:
            result = {
                **frozen,
                "input_sha256": digest,
                "reference": module.calculate(kind, params),
            }
        _canonical(result)
        return result
    except (ValueError, ArithmeticError, TypeError, RecursionError) as error:
        detail = str(error) if type(error) is ValueError else "输入超出算例有效范围。"
        raise HTTPException(422, detail) from error


@router.get("/{kind}")
def presets(request: Request, kind: str) -> Record:
    module = _module(request, kind)
    return {
        "kind": kind,
        "params": module.example(kind),
        "chapter12": module.example_ch12(kind),
        "labels": module.LABELS,
    }


@router.post("/{kind}/freeze")
async def freeze(request: Request, kind: str) -> Record:
    module = _module(request, kind)
    obj = await _read(request, {"params"}, 512 * 1024)
    return await run_in_threadpool(_run, module, kind, obj, False)


@router.post("/{kind}/verify")
async def verify(request: Request, kind: str) -> Record:
    module = _module(request, kind)
    obj = await _read(
        request,
        {"schema", "kind", "params", "input_sha256", "observed"},
        2 * 1024 * 1024,
    )
    if request.headers.get("x-ve-input") != obj["input_sha256"]:
        raise HTTPException(409, "回读文件与当前冻结输入不符。")
    return await run_in_threadpool(_run, module, kind, obj, True)
