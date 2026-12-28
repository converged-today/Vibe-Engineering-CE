"""兼容已配置 scripts/codex_bracket.py 绝对路径的服务。"""

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from vibe_engineering.agent.codex_bracket import (
    FIELDS,
    RULES,
    SCHEMA,
    main,
    render,
    respond,
)

__all__ = ["FIELDS", "RULES", "SCHEMA", "render", "respond", "subprocess"]

if __name__ == "__main__":
    main()
