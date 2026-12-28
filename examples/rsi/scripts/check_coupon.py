"""Check only the two files produced by build_coupon.py and the documented solvers."""

import math
from pathlib import Path

from vibe_engineering.tools.nodal_report import read_nodal


def verify(path: Path, tool: str) -> None:
    r = read_nodal(path)
    if (
        (r.tool, r.loaded, r.support) != (tool, "RIGHT", "LEFT")
        or set(r.displacement) != {41, 42, 43, 44}
        or set(r.force) != {1, 2, 3, 4}
    ):
        raise ValueError(f"{path.name} does not match the example")
    # Delta = F L / (E A). The transverse Poisson displacement is excluded.
    expected = 1000 * 100 / (200000 * 100)
    for node, u in r.displacement.items():
        if not math.isclose(u[0], expected, rel_tol=1e-5):
            raise ValueError(f"{path.name} node {node} U1 = {u[0]} mm")
    rx = math.fsum(v[0] for v in r.force.values())
    if not math.isclose(rx, -1000, rel_tol=1e-5):
        raise ValueError(f"{path.name} sum RF1 = {rx} N")
    print(f"{tool} PASS: U1 = {r.displacement[41][0]:g} mm, sum RF1 = {rx:g} N")


if __name__ == "__main__":
    verify(Path("coupon.dat"), "Abaqus")
    verify(Path("coupon_ccx.dat"), "CalculiX")
