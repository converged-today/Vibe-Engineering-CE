#!/bin/zsh -f
# 首次使用由 Finder 在终端准备环境。以后可直接双击同级 .app。
set -eu
cd -P -- "${0:A:h}"
export PATH="$PATH:$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$HOME/.cargo/bin"
export VE_DESKTOP_LAUNCH=1

if [[ ! -f scripts/launch_desktop.py || ! -f uv.lock ]]; then
    print -u2 '未找到完整的 Vibe Engineering CE 源码。请完整解压，再从根目录启动。'
    exit 1
fi
if ! command -v uv >/dev/null; then
    print -u2 '未找到 uv。请先安装 uv（如 brew install uv），再双击本文件。'
    exit 1
fi
if ! /usr/bin/xcrun --find swiftc >/dev/null 2>&1; then
    print -u2 '未找到 Swift 编译器。请执行 xcode-select --install，完成后重新启动。'
    exit 1
fi
print '正在检查 Vibe Engineering CE 环境，首次启动可能需要下载依赖和编译窗口…'
if ! uv run --locked python -I -B scripts/launch_desktop.py "$@"; then
    print -u2 '启动未完成。请核对提示、网络与目录权限后重试。'
    exit 1
fi
