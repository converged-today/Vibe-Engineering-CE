"""作业提交与调度控制的请求边界。命令均只接受短 JSON，控制操作还须核对工作区。"""

import json

from fastapi import HTTPException, Request


async def read_job_body(request: Request) -> bytes:
    if (
        request.headers.get("content-type", "").partition(";")[0].strip().lower()
        != "application/json"
    ):
        raise HTTPException(422, "请以 JSON 提交作业请求。")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > 4096:
            raise HTTPException(413, "作业请求过大。")
        data.extend(chunk)
    return bytes(data)


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


async def workspace_command(request: Request) -> dict[str, object]:
    # 值由 app 的同源中间件核验。禁止重复标识，避免不同层读到不同的工作区。
    workspace = request.headers.getlist("x-ve-workspace")
    if len(workspace) != 1 or not workspace[0].strip():
        raise HTTPException(422, "请携带当前工作区标识。")
    if request.query_params:
        raise HTTPException(422, "作业控制命令不接受查询参数。")
    raw = await read_job_body(request)
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
        if isinstance(data, dict):
            return data
    except (ValueError, RecursionError):
        pass
    raise HTTPException(422, "请提交字段不重复的 JSON 对象。")
