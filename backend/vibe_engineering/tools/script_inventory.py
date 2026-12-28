"""本地脚本静态盘点。仅记录白名单操作，不导入脚本或执行命令。"""

import ast
import hashlib
import os
import re
from dataclasses import dataclass
from itertools import islice
from pathlib import Path

MAX_SCRIPT = 512 * 1024
MAX_FILES = 64
EXTENSIONS = {".py", ".mjs", ".js", ".ps1"}


@dataclass(frozen=True)
class Fact:
    tool: str
    kind: str
    key: str
    version: str
    status: str
    detail: str


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# 只记录白名单 API 对应的能力，避免保存项目源码、字符串、注释和凭据。
CALLS = {
    "openStep": "导入 STEP",
    "PartFromGeometryFile": "几何建模",
    "ModelFromInputFile": "导入 INP",
    "Job": "创建作业",
    "submit": "提交作业",
    "writeInput": "导出 INP",
    "openMdb": "重开 CAE",
    "saveAs": "另存工程",
    "openOdb": "读取 ODB",
    "setPrimaryVariable": "设置结果云图",
    "importShapes": "读取几何",
    "generate": "生成网格",
    "getNodes": "读取节点",
    "getElementQualities": "网格质量检查",
    "get_text": "提取正文",
    "read_nodal": "读取 DAT 节点结果",
    "isclose": "数值容差比较",
    "add_argument": "命令行参数",
    "run": "调用 run",
    "Popen": "创建子进程",
}
MODULES = {
    "abaqus": "Abaqus",
    "abaqusConstants": "Abaqus",
    "caeModules": "Abaqus",
    "odbAccess": "Abaqus",
    "gmsh": "Gmsh",
    "pymupdf": "PyMuPDF",
    "fitz": "PyMuPDF",
    "solidcraft": "SolidCraft",
}


def inspect_script(name: str, data: bytes) -> Fact:
    ext = Path(name).suffix.lower()
    if (
        ext not in EXTENSIONS
        or len(data) > MAX_SCRIPT
        or not 1 <= len(name) <= 128
        or not re.fullmatch(r"[\w.() -]+", name)
    ):
        raise ValueError(
            "仅支持名称简单的 Python、JS、MJS 或 PowerShell 脚本，单个不超过 512 KiB。"
        )
    version = digest(data)
    try:
        source = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return Fact(
            "脚本",
            "script",
            name,
            version,
            "warning",
            "编码不是 UTF-8，请转码后再检查。",
        )
    language = {
        ".py": "Python",
        ".js": "JavaScript",
        ".mjs": "JavaScript",
        ".ps1": "PowerShell",
    }[ext]
    stats = f"{language} · {len(source.splitlines())} 行"
    if ext != ".py":
        # 不对未解析的脚本宣称语法校验或可执行性。
        return Fact(
            language, "script", name, version, "indexed", stats + " · 仅跟踪版本"
        )
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError, OverflowError):
        return Fact(
            "Python",
            "script",
            name,
            version,
            "warning",
            stats + " · 无法按当前 Python 语法解析",
        )
    modules: set[str] = set()
    actions = set()
    deck_keywords = set()
    functions = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            modules.add((node.module or "").split(".")[0])
        elif isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef)):
            functions += 1
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            key = node.value.partition(",")[0].strip().upper()
            if key in {"*NODE", "*ELEMENT", "*STEP", "*CLOAD", "*BOUNDARY"}:
                deck_keywords.add(key)
        elif isinstance(node, ast.Call):
            func = node.func
            method = (
                func.attr
                if isinstance(func, ast.Attribute)
                else func.id
                if isinstance(func, ast.Name)
                else ""
            )
            if method in CALLS:
                actions.add(method)
    labels = sorted({MODULES[m] for m in modules if m in MODULES})
    capabilities = [v for k, v in CALLS.items() if k in actions]
    if {"*NODE", "*ELEMENT", "*STEP"} <= deck_keywords:
        capabilities.append("包含 INP 节点、单元与分析步定义")
        if {"*CLOAD", "*BOUNDARY"} <= deck_keywords:
            capabilities.append("集中载荷与边界条件")
    detail = f"{stats} · {functions} 个函数 · " + (
        "、".join(capabilities) or "未识别已知工程调用"
    )
    return Fact(
        " / ".join(labels) or "Python", "script", name, version, "indexed", detail
    )


def checked_directory(folder: Path) -> Path:
    if folder.is_symlink() or folder.is_junction():
        raise ValueError("脚本目录不能是链接或联接。")
    folder.mkdir(mode=0o700, exist_ok=True)
    return folder


def scan(
    folder: Path, known: dict[str, str] | None = None
) -> tuple[list[Fact], list[str]]:
    facts = []
    warnings = []
    with os.scandir(folder) as entries:
        files = list(
            islice(
                (
                    Path(e.path)
                    for e in entries
                    if Path(e.name).suffix.lower() in EXTENSIONS
                ),
                MAX_FILES + 1,
            )
        )
    if len(files) > MAX_FILES:
        return [], [f"脚本目录超过 {MAX_FILES} 个文件，本次未扫描。请分项目存放。"]
    for path in sorted(files):
        try:
            if (
                path.is_symlink()
                or path.is_junction()
                or not path.is_file()
                or path.stat().st_nlink != 1
                or path.stat().st_size > MAX_SCRIPT
            ):
                raise ValueError()
            with path.open("rb") as f:
                data = f.read(MAX_SCRIPT + 1)
            if not known or known.get(path.name) != digest(data):
                facts.append(inspect_script(path.name, data))
        except (OSError, ValueError):
            warnings.append("跳过一个链接、超限、名称不规范或不可读的文件。")
    return facts, warnings
