"""离线协议样例。只生成合成文字和建议，不访问工程或执行命令。"""

import json
import re
import sys
from typing import Any


def answer(request: dict[str, Any]) -> dict[str, Any]:
    if request["method"] == "probe":
        return {"version": "1.0.0", "logged_in": True, "capabilities": ["ask"]}
    if request["method"] != "ask":
        raise ValueError
    data = request["payload"]
    context = data["context"]
    if context.get("mapping"):
        return {
            "text": "映射有歧义。请在原工况比对网格、面、节点与自由度，重新选区后再预检。旧确认不可沿用。"
        }
    frequency = re.fullmatch(
        r"\s*(?:请)?(?:将)?(?:单频)?激励频率改为\s*([0-9]{1,15}(?:\.[0-9]{1,12})?)\s*Hz[。.]?\s*",
        data["question"],
    )
    if frequency and context.get("kind") == "谐响应分析" and "frequency_hz" in context:
        hz = float(frequency[1])
        if hz > 0:
            return {
                "text": "仅建议修改谐响应单频激励。请复核频率相关载荷和边界条件，尚未修改或求解。",
                "proposal": {
                    "tool": "setup.apply",
                    "node_id": data["node_id"],
                    "case_id": data["case_id"],
                    "frequency_hz": hz,
                },
            }
    match = re.search(r"改为\s*(\d{1,2})\s*阶", data["question"])
    if match and context.get("kind") == "模态分析" and 1 <= int(match[1]) <= 24:
        return {
            "text": "离线示例仅建议调整模态提取阶数。请先核对工况和原设置，尚未修改或求解。",
            "proposal": {
                "tool": "setup.apply",
                "node_id": data["node_id"],
                "case_id": data["case_id"],
                "modes": int(match[1]),
            },
        }
    return {"text": "离线示例仅接收选中对象的摘要。请核对版本与边界条件，未修改工程。"}


if __name__ == "__main__":
    request = json.loads(sys.stdin.buffer.readline())
    if request["schema"] != 1:
        raise ValueError
    print(
        json.dumps(
            {
                "schema": 1,
                "request_id": request["request_id"],
                "result": answer(request),
            }
        )
    )
