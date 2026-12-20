"""受支持的单文件 Part 21 子集。仅作输入边界检查，实体解析由 OCC 完成。"""

import math
import re

MAX_STEP = 8 * 1024 * 1024
MAX_RECORDS = 180_000
_LENGTHS = {b"$": "m", b".CENTI.": "cm", b".MILLI.": "mm", b".MICRO.": "um"}
_MM_PER_UNIT = {
    "m": 1000.0,
    "cm": 10.0,
    "mm": 1.0,
    "um": 0.001,
    "in": 25.4,
    "ft": 304.8,
}
# 字符串中的分号、转义单引号和注释不参与语句识别。拒绝未结束的标记。
_LITERAL = re.compile(rb"'(?:[^']++|'')*+'|/\*.*?\*/|'|/\*", re.DOTALL)
_EXTERNAL = re.compile(
    rb"EXTERNAL|DOCUMENT|REFERENCE\(|FILE_|INCLUDE|ANCHOR|(?:^|_)URI\("
)
_BAD_PATH = re.compile(
    rb"(?i)(?:[a-z]:[\\/]|\\\\|(?:^|')/|\.\.[\\/]|(?:file|https?|ftp):)"
)


class InvalidStep(ValueError):
    """可向工作台显示的输入错误。"""


def _mask(match: re.Match[bytes]) -> bytes:
    value = match[0]
    if value in (b"'", b"/*"):
        raise InvalidStep("STEP 字符串或注释不完整。")
    if value.startswith(b"/*"):
        return b""
    if _BAD_PATH.search(value):
        raise InvalidStep("STEP 含外部路径或链接，请使用自包含的实体文件。")
    if value.upper() in (b"'INCH'", b"'FOOT'"):
        return value.upper()
    return b"''"


def _si_unit(value: bytes) -> str:
    si = re.search(rb"SI_UNIT\(([^,]+),\.METRE\.\)", value)
    if not si or si[1] not in _LENGTHS or b"LENGTH_UNIT()" not in value:
        raise InvalidStep("请导出带明确长度单位的 STEP，推荐毫米。")
    return _LENGTHS[si[1]]


def _length_unit(value: bytes, entities: dict[bytes, bytes]) -> str:
    conversion = re.search(rb"CONVERSION_BASED_UNIT\('(INCH|FOOT)',(#[0-9]+)\)", value)
    if not conversion:
        return _si_unit(value)
    # 不依赖名称猜测英制长度。要求明确的换算因子、SI 基准和声明相符。
    measure = re.fullmatch(
        rb"LENGTH_MEASURE_WITH_UNIT\(LENGTH_MEASURE\(([0-9.E+\-]{1,32})\),(#[0-9]+)\)",
        entities[conversion[2]],
    )
    if measure:
        base = _si_unit(entities[measure[2]])
        name = "in" if conversion[1] == b"INCH" else "ft"
        try:
            factor = float(measure[1]) * _MM_PER_UNIT[base]
        except ValueError as exc:
            raise InvalidStep("STEP 长度换算因子无效。") from exc
        if math.isclose(factor, _MM_PER_UNIT[name], rel_tol=1e-10):
            return name
    raise InvalidStep("STEP 英制长度单位与换算因子不一致。")


def inspect_source(source: bytes) -> str:
    if (
        not 0 < len(source) <= MAX_STEP
        or b"ISO-10303-21;" not in source[:4096].upper()
        or re.search(rb"[\x00-\x08\x0b\x0e-\x1f\x7f]", source)
    ):
        raise InvalidStep("请上传 8 MiB 以内的 STEP 原始文本。")
    data = _LITERAL.sub(_mask, source.removeprefix(b"\xef\xbb\xbf")).upper()
    data = data.translate(None, b" \t\r\n\f")
    if data.count(b";") > MAX_RECORDS:
        raise InvalidStep("STEP 记录过多，请简化几何。")
    statements = data.rstrip(b";").split(b";")
    if (
        not data.endswith(b"END-ISO-10303-21;")
        or statements[:2] != [b"ISO-10303-21", b"HEADER"]
        or statements[-2:] != [b"ENDSEC", b"END-ISO-10303-21"]
        or statements[5:7] != [b"ENDSEC", b"DATA"]
        or {s.partition(b"(")[0] for s in statements[2:5]}
        != {b"FILE_NAME", b"FILE_DESCRIPTION", b"FILE_SCHEMA"}
    ):
        raise InvalidStep("需要完整的单文件 STEP，禁止外部引用、锚点和附加数据段。")

    entities: dict[bytes, bytes] = {}
    for statement in statements[7:-2]:
        tag, _, value = statement.partition(b"=")
        if (
            not re.fullmatch(rb"#[0-9]{1,9}", tag)
            or tag in entities
            or not value.endswith(b")")
            or re.search(rb"[^A-Z0-9_#'(),.$*+\-]", value)
            or _EXTERNAL.search(value)
        ):
            raise InvalidStep("STEP 实体记录无效或含外部引用。")
        entities[tag] = value
    if any(m[0] not in entities for m in re.finditer(rb"#[0-9]+", data)):
        raise InvalidStep("STEP 缺少内部引用的实体，请重新导出完整文件。")
    if b"OPEN_SHELL(" in data:
        raise InvalidStep("STEP 含开放曲面，请导出闭合实体。")

    # 只读实际几何上下文引用的长度单位，不把角度、精度或产品名称当成单位。
    units: set[str] = set()
    for group in re.findall(rb"GLOBAL_UNIT_ASSIGNED_CONTEXT\(\(([^()]*)\)\)", data):
        lengths = [
            entities[tag]
            for tag in group.split(b",")
            if b"LENGTH_UNIT()" in entities.get(tag, b"")
        ]
        if len(lengths) != 1:
            raise InvalidStep("STEP 几何上下文缺少唯一长度单位。")
        units.add(_length_unit(lengths[0], entities))
    if len(units) != 1:
        raise InvalidStep("STEP 的长度单位缺失或不一致。")
    return units.pop()
