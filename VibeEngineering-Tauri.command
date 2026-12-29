#!/bin/zsh -f
# 第 02、05、09 章。Finder 快捷方式和此入口共用安装版的工作区与单实例窗口。
set -eu
cd -P -- "${0:A:h}"
export PATH="$PATH:$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$HOME/.cargo/bin"

if (( $# > 0 )) && [[ $# != 1 || $1 != --check ]]; then
    print -u2 '用法：./VibeEngineering-Tauri.command [--check]'
    exit 2
fi

name='Vibe Engineering CE.app'
bundle="$PWD/src-tauri/target/release/bundle/macos/$name"
shortcut="$PWD/Vibe Engineering Tauri.app"

is_tauri_workbench() {
    local contents="$1/Contents"
    [[ -x "$contents/MacOS/vibe-engineering-ce" &&
       -f "$contents/Resources/runtime/web/index.html" &&
       -x "$contents/Resources/runtime/python/bin/python3.12" &&
       -f "$contents/Resources/runtime/scripts/tauri_service.py" &&
       "$(/usr/libexec/PlistBuddy -c Print:CFBundleIdentifier "$contents/Info.plist" 2>/dev/null)" == org.vibeengineering.ce.desktop ]]
}

app=''
for candidate in "$HOME/Applications/$name" "/Applications/$name" "$bundle"; do
    if is_tauri_workbench "$candidate"; then
        app=$candidate
        break
    fi
done

if [[ -z $app ]]; then
    if [[ ${1:-} == --check ]] || [[ ! -f scripts/build_tauri.py ]] ||
       ! command -v uv >/dev/null || ! command -v cargo >/dev/null ||
       ! command -v npm >/dev/null; then
        print -u2 '未找到完整的 Tauri 工作台。请从 DMG 将应用拖到「应用程序」，或按 docs/development.md 准备桌面构建环境。'
        exit 1
    fi
    print '首次从源码构建 Mac 窗口，可能需要联网下载依赖…'
    if ! uv run --locked python -I -B scripts/build_tauri.py --app-only || ! is_tauri_workbench "$bundle"; then
        print -u2 '桌面构建未通过，请核对上方提示。原工作区保持不变。'
        exit 1
    fi
    app=$bundle
fi

if [[ ${1:-} == --check ]]; then
    print -r -- "$app"
    exit 0
fi

# 同级还有 Swift 兼容应用。只用核对过的路径启动，保留用户已有的同名文件。
if [[ ! -e $shortcut && ! -L $shortcut ]]; then
    /bin/ln -s "${app#"$PWD/"}" "$shortcut" || print -u2 '无法创建快捷方式，仍将尝试打开工作台。'
elif [[ ! $shortcut -ef $app ]]; then
    print -u2 '已有同名快捷方式或文件，已保留。本次直接打开 Tauri 工作台。'
fi
exec open "$app"
