"""Generate a small static tension check in N, mm, MPa for Abaqus and CalculiX."""

from pathlib import Path


def coupon(abaqus: bool) -> str:
    # Nodes on each slice are ordered counterclockwise looking from +X.
    lines = ["*HEADING", "Axial coupon - 100 x 10 x 10 mm", "*NODE, NSET=ALLN"]
    for i in range(11):
        for j, (y, z) in enumerate([(0, 0), (10, 0), (10, 10), (0, 10)]):
            lines.append(f"{4 * i + j + 1}, {10 * i}, {y}, {z}")
    lines.append("*ELEMENT, TYPE=C3D8, ELSET=BAR")
    for i in range(10):
        lines.append(", ".join(map(str, [i + 1, *range(4 * i + 1, 4 * i + 9)])))
    lines += [
        "*MATERIAL, NAME=ELASTIC",
        "*ELASTIC",
        "200000., 0.3",
        "*SOLID SECTION, ELSET=BAR, MATERIAL=ELASTIC",
        ",",
        "*NSET, NSET=LEFT",
        "1,2,3,4",
        "*NSET, NSET=RIGHT",
        "41,42,43,44",
        "*BOUNDARY",
        "LEFT,1,1",
        # Suppress rigid motion in Y and Z while allowing Poisson contraction.
        "1,2,3",
        "2,3,3",
        "*STEP",
        "*STATIC",
        # Explicit limits avoid a solver-dependent minimum increment adjustment.
        "1., 1., 1.E-5, 1.",
        "*CLOAD",
        "RIGHT,1,250.",
        "*NODE PRINT, NSET=RIGHT",
        "U",
        "*NODE PRINT, NSET=LEFT, TOTALS=YES",
        "RF",
    ]
    if abaqus:
        lines += ["*OUTPUT, FIELD", "*NODE OUTPUT", "U, RF", "*ELEMENT OUTPUT", "S"]
    else:
        lines += ["*NODE FILE", "U, RF", "*EL FILE", "S"]
    return "\n".join([*lines, "*END STEP", ""])


if __name__ == "__main__":
    for name, abaqus in [("coupon.inp", True), ("coupon_ccx.inp", False)]:
        with Path(name).open("x", encoding="ascii", newline="\n") as stream:
            stream.write(coupon(abaqus))
