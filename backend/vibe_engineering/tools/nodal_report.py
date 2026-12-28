"""Read one unambiguous pair of printed nodal tables. Never infer a step or units."""

import math
import re
from dataclasses import dataclass
from pathlib import Path

Vector = tuple[float, float, float]
Table = dict[int, Vector]
ABAQUS = re.compile(
    r"THE FOLLOWING TABLE IS PRINTED FOR NODES BELONGING TO NODE SET (\w{1,80})\s+"
    r"NODE FOOT-\s+(?P<field>U|RF)1\s+(?P=field)2\s+(?P=field)3\s+NOTE\s*\n"
)
CCX = re.compile(
    r"(displacements \(vx,vy,vz\)|forces \(fx,fy,fz\)) for set (\w{1,80}) and time\s+([0-9.E+-]+)\s*\n"
)


@dataclass
class NodalReport:
    tool: str
    loaded: str
    displacement: Table
    support: str
    force: Table

    def summary(self) -> str:
        u = [max(abs(v[i]) for v in self.displacement.values()) for i in range(3)]
        rf = [math.fsum(v[i] for v in self.force.values()) for i in range(3)]
        return (
            f"{self.loaded} · {len(self.displacement)} 个节点 · 各轴位移绝对值峰值 "
            + ", ".join(f"{n:.8g}" for n in u)
            + f" · {self.support} · {len(self.force)} 个节点 · 节点力合计 "
            + ", ".join(f"{n:.8g}" for n in rf)
            + "。仅汇总指定打印集，单位同输入。"
        )


def _rows(text: str, start: int) -> Table:
    values = {}
    for row in text[start:].splitlines():
        if not row.strip():
            break
        fields = row.split()
        if len(fields) != 4 or not fields[0].isdigit():
            raise ValueError("节点行格式不受支持。")
        number = int(fields[0])
        x, y, z = map(float, fields[1:])
        if number in values or not all(map(math.isfinite, (x, y, z))):
            raise ValueError("节点结果重复或数值无效。")
        values[number] = (x, y, z)
    if not values:
        raise ValueError("缺少节点结果。")
    return values


def read_nodal(file: Path) -> NodalReport:
    if file.stat().st_size > 16 * 1024**2:
        raise ValueError("DAT 超过 16 MiB。")
    text = file.read_text(encoding="utf-8", errors="replace")
    abq = list(ABAQUS.finditer(text))
    ccx = list(CCX.finditer(text))
    if (
        len(abq) == 2
        and not ccx
        and {m[2] for m in abq} == {"U", "RF"}
        and "THE ANALYSIS HAS BEEN COMPLETED" in text
        and len(re.findall(r"INCREMENT\s+\d+\s+SUMMARY", text)) == 1
    ):
        by_field = {m[2]: m for m in abq}
        u, f = by_field["U"], by_field["RF"]
        tool, loaded, support = "Abaqus", u[1], f[1]
    elif (
        len(ccx) == 2 and not abq and ccx[0][3] == ccx[1][3] and ccx[0][1] != ccx[1][1]
    ):
        u, f = sorted(ccx, key=lambda m: m[1])
        tool, loaded, support = "CalculiX", u[2], f[2]
    else:
        raise ValueError("仅支持单增量、分别打印一组位移和一组力的 DAT。")
    return NodalReport(
        tool, loaded, _rows(text, u.end()), support, _rows(text, f.end())
    )
