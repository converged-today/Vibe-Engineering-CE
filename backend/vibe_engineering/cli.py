"""将工程命令作为可复现的本地操作提供给脚本。"""

import argparse
import json
from pathlib import Path

from .tools.registry import COMMANDS, execute
from .workspace.store import FlowStore


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Vibe Engineering CE · 前端盖合成工作区"
    )
    parser.add_argument("--workspace", type=Path, default=Path("workspace"))
    parser.add_argument("command", choices=COMMANDS)
    parser.add_argument("params", nargs="?", default="{}", help="JSON 参数对象")
    args = parser.parse_args()
    try:
        params = json.loads(args.params)
    except json.JSONDecodeError:
        parser.error("参数必须是 JSON 对象。")
    if not isinstance(params, dict):
        parser.error("参数必须是 JSON 对象。")
    result = execute(FlowStore(args.workspace), args.command, params)
    print(result.model_dump_json(indent=2, exclude_none=False))
    if not result.ok:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
