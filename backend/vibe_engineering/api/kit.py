"""兼容本地 V1 资料和仅附使用说明的公开编辑器包。"""

from pathlib import Path

MANUAL = "02-开发文档.html"
PUBLIC_HELP = "offline-help.html"


def kit_help(folder: Path) -> Path:
    public = folder / PUBLIC_HELP
    return public if public.is_file() else folder / MANUAL


def kit_complete(folder: Path) -> bool:
    return (folder / "SolidCraft/embed.js").is_file() and kit_help(folder).is_file()
