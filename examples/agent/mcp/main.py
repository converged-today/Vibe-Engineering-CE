"""离线 MCP stdio 样例。只读内置的合成说明，不访问本机资料。"""

import json
import sys
from typing import Any

TOOL = {
    "name": "lookup",
    "annotations": {"readOnlyHint": True},
    "inputSchema": {
        "type": "object",
        "required": ["query"],
        "properties": {"query": {"type": "string", "minLength": 1, "maxLength": 1024}},
        "additionalProperties": False,
    },
}


def respond(method: str, params: dict[str, Any]) -> dict[str, Any]:
    if method == "initialize":
        return {
            "protocolVersion": "2025-06-18",
            "serverInfo": {"name": "example.mcp", "version": "1.0.0"},
            "capabilities": {"tools": {}},
        }
    if method == "tools/list":
        return {"tools": [TOOL]}
    if method != "tools/call" or params["name"] != "lookup":
        raise ValueError
    query = params["arguments"]["query"]
    text = (
        "示例资料提醒，固定支承需核对面和自由度。"
        if "支承" in query
        else "示例资料仅收录支承复核说明。"
    )
    value = {"value": text, "unit": "1"}
    return {
        "content": [{"type": "text", "text": json.dumps(value)}],
        "structuredContent": value,
    }


if __name__ == "__main__":
    for line in sys.stdin.buffer:
        message = json.loads(line)
        if message["method"] == "notifications/initialized":
            continue
        result = respond(message["method"], message["params"])
        print(
            json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result}),
            flush=True,
        )
