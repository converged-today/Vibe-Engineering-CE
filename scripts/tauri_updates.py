"""第 09 章 AC-073、074。将已签名的 Tauri 2 更新附件汇总为静态 latest.json。"""

import argparse
import base64
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote, urlsplit

# https://v2.tauri.app/plugin/updater/#static-json-file
SUFFIXES = {"darwin": (".app.tar.gz",), "windows": ("-setup.exe", ".msi")}
SEMVER = re.compile(
    r"v?(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}"
    r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
)


def signature(artifact: Path, version: str) -> str:
    """仅检查 CLI 导出的封装，签名真实性由安装端使用发布公钥核验。"""
    path = artifact.with_name(artifact.name + ".sig")
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= 8192:
        raise ValueError(f"缺少或无法读取 {path.name}。")
    try:
        text = path.read_text("ascii").strip()
        fields = base64.b64decode(text, validate=True).decode("utf-8").splitlines()
        if (
            len(fields) != 4
            or not fields[0].startswith("untrusted comment: ")
            or not fields[2].startswith("trusted comment: ")
            or not base64.b64decode(fields[1], validate=True)
            or not base64.b64decode(fields[3], validate=True)
        ):
            raise ValueError
    except ValueError:
        raise ValueError(f"{path.name} 格式错误，请使用 Tauri 生成的 .sig。") from None
    versions = [tag[8:] for tag in fields[2].split("\t") if tag.startswith("version:")]
    if versions != [version]:
        raise ValueError(f"{path.name} 缺少唯一签名版本或与清单版本不符。")
    return text


def manifest(
    version: str, base_url: str, assets: list[tuple[str, Path]]
) -> dict[str, object]:
    match = SEMVER.fullmatch(version)
    if not match or any(
        part.isdigit() and part.startswith("0") and len(part) > 1
        for part in (match[1] or "").split(".")
    ):
        raise ValueError("请输入有效的 SemVer 版本号。")
    version = version.removeprefix("v")
    url = urlsplit(base_url)
    if (
        url.scheme != "https"
        or not url.hostname
        or url.port == 0
        or url.username is not None
        or re.search(r"[\\?#\s\x00-\x1f\x7f]", base_url)
    ):
        raise ValueError("下载根目录须为 HTTPS 地址，不能含凭据、查询参数或片段。")
    platforms: dict[str, dict[str, str]] = {}
    names: set[str] = set()
    for target, artifact in assets:
        os_name, _, arch = target.partition("-")
        if os_name not in SUFFIXES or arch not in {"x86_64", "aarch64"}:
            raise ValueError(f"不支持的桌面平台 {target}。")
        name = artifact.name
        if target in platforms or name.casefold() in names:
            raise ValueError("平台或发布附件名称重复，请逐项核对。")
        if (
            not name.lower().endswith(SUFFIXES[os_name])
            or artifact.is_symlink()
            or not artifact.is_file()
            or artifact.stat().st_size == 0
        ):
            raise ValueError(f"{target} 需要非空的 {SUFFIXES[os_name]} 更新附件。")
        names.add(name.casefold())
        platforms[target] = {
            "url": base_url.rstrip("/") + "/" + quote(name),
            "signature": signature(artifact, version),
        }
    if not platforms:
        raise ValueError("请提供至少一个平台的更新附件。")
    return {"version": version, "platforms": platforms}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--version", required=True)
    parser.add_argument(
        "--base-url", required=True, help="已上传或计划上传附件的 HTTPS 目录"
    )
    parser.add_argument(
        "--asset", nargs=2, action="append", required=True, metavar=("OS-ARCH", "FILE")
    )
    parser.add_argument("--output", type=Path, default=Path("latest.json"))
    args = parser.parse_args()
    output = args.output
    try:
        release = manifest(
            args.version, args.base_url, [(k, Path(v)) for k, v in args.asset]
        )
        if output.suffix != ".json" or output.is_symlink():
            raise ValueError("请指定独立的 .json 输出文件。")
        output.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=output.parent) as tmp:
            fresh = Path(tmp) / "latest.json"
            fresh.write_text(
                json.dumps(release, indent=2, sort_keys=True) + "\n", "utf-8"
            )
            fresh.replace(output)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(output)


if __name__ == "__main__":
    main()
