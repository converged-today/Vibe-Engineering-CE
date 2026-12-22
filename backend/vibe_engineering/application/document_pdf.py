"""第 06 章。独立短进程处理本地 PDF，只收标准输入字节，不解析附件指令。"""

import json
import sys
from functools import lru_cache
from typing import Any

import pymupdf as pdf


def _pages(data: bytes) -> bytes:
    if not data.startswith(b"%PDF-"):
        raise ValueError("附件不是 PDF 文件。")
    with pdf.open(stream=data, filetype="pdf") as document:
        if document.needs_pass or document.is_repaired:
            raise ValueError("PDF 已加密或结构损坏，请提供完整原件。")
        if not 1 <= len(document) <= 200:
            raise ValueError("仅支持 1 至 200 页 PDF。")
        pages = []
        total = 0
        for number, page in enumerate(document, 1):
            text = page.get_text("text")
            total += len(text)
            if total > 500000:
                raise ValueError("PDF 正文超过 50 万字符。")
            pages.append({"page": number, "text": text})
        if not any(str(p["text"]).strip() for p in pages):
            raise ValueError("原件没有可提取的文字层，请人工核对扫描件。")
        return json.dumps(pages, ensure_ascii=False).encode()


def _report(title: str, body: str) -> bytes:
    font = pdf.Font("cjk")

    # 按内嵌字体的实际前进宽度断行，长摘要和连续中文都不能在右侧截断。
    @lru_cache(maxsize=4096)
    def width(char: str) -> float:
        if not font.has_glyph(ord(char)):
            raise ValueError("报告含字体无法显示的字符，请使用系统打印并核对原文。")
        return float(font.text_length(char, fontsize=1))

    lines: list[tuple[str, int]] = []
    for text, size in ((title, 16), (body, 10)):
        for paragraph in text.expandtabs(4).splitlines():
            start, used = 0, 0.0
            for i, char in enumerate(paragraph):
                advance = width(char) * size
                if used + advance > 507:
                    lines.append((paragraph[start:i], size))
                    start, used = i, 0.0
                used += advance
            lines.append((paragraph[start:], size))
    if len(lines) > 8000:
        raise ValueError("报告超过 200 页，请分段导出。")
    with pdf.open() as document:
        document.set_metadata({"title": title, "creator": "Vibe Engineering CE"})
        for offset in range(0, len(lines), 40):
            page = document.new_page(width=595, height=842)
            writer = pdf.TextWriter(page.rect)
            for index, (line, size) in enumerate(lines[offset : offset + 40]):
                if line:
                    writer.append((44, 58 + index * 18), line, font=font, fontsize=size)
            writer.append(
                (44, 810),
                f"Vibe Engineering CE    {page.number + 1} / {(len(lines) + 39) // 40}",
                font=font,
                fontsize=9,
            )
            writer.write_text(page)
        document.subset_fonts()
        return bytes(document.tobytes(garbage=4, deflate=True))


def main() -> None:
    pdf.TOOLS.mupdf_display_errors(False)
    pdf.TOOLS.mupdf_display_warnings(False)
    data = sys.stdin.buffer.read()
    try:
        if sys.argv[1] == "text":
            output = _pages(data)
        else:
            obj: dict[str, Any] = json.loads(data)
            output = _report(obj["title"], obj["body"])
    except (ValueError, RuntimeError) as exc:
        message = str(exc)
        if type(exc) is ValueError and message.startswith(
            ("PDF ", "附件", "原件", "报告")
        ):
            sys.stdout.buffer.write(message.encode())
        sys.exit(1)
    sys.stdout.buffer.write(output)


if __name__ == "__main__":
    main()
