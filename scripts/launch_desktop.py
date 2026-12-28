"""从源码启动独立窗口。用户选择的本机路径只在此进程解析。"""

import sys
from pathlib import Path

if __name__ == "__main__":
    # 只将当前仓的启动模块加入隔离解释器，不从用户工程加载脚本。
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from desktop_launch import main

    try:
        main()
    except (OSError, ValueError) as error:
        raise SystemExit(f"工作台未启动。{error}") from None
