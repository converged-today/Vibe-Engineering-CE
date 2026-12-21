"""Read-only V1 check for external-bar.inp and a completed model-jobs/job-*.

This fixture is the 100 mm variant of the S01 bar, not the 1 m reference.
Read the frozen job only after the server has closed. No input is submitted.
"""

import argparse
import json
import math
import sqlite3
from collections import defaultdict
from contextlib import closing
from hashlib import sha256
from itertools import combinations
from pathlib import Path
from typing import Any

BAR = Path(__file__).resolve().parents[2] / "examples/personal-v1/external-bar.inp"
E, LENGTH, AREA = 200000.0, 100.0, 100.0  # MPa, mm, mm²
type Rows = list[list[str]]
type Vec = tuple[float, float, float]
type Points = dict[int, Vec]
type Cells = dict[int, tuple[int, ...]]


def sub(b: Vec, a: Vec) -> Vec:
    return (b[0] - a[0], b[1] - a[1], b[2] - a[2])


def det(a: Vec, b: Vec, c: Vec) -> float:
    return (
        a[0] * (b[1] * c[2] - b[2] * c[1])
        - a[1] * (b[0] * c[2] - b[2] * c[0])
        + a[2] * (b[0] * c[1] - b[1] * c[0])
    )


def cards(text: str) -> dict[str, Rows]:
    """Only read this fixture and the known exporter format. Never follow INP references."""
    result: dict[str, Rows] = {}
    for row in text.splitlines():
        if not row or row.startswith("**"):
            continue
        if row.startswith("*"):
            key = row.upper()
            assert key not in result, key
            result[key] = []
        else:
            result[key].append(row.split(","))
    return result


def geometry(data: dict[str, Rows], normalized: bool = False) -> tuple[Points, Cells]:
    nodes = data["*NODE,NSET=ALL" if normalized else "*NODE"]
    elements = data["*ELEMENT,TYPE=C3D4,ELSET=" + ("EM1" if normalized else "BODY")]
    points = {int(i): (float(x), float(y), float(z)) for i, x, y, z in nodes}
    cells = {int(i): tuple(map(int, ids)) for i, *ids in elements}
    assert len(set(points.values())) == len(points) == len(nodes) == 88
    assert (
        len({frozenset(v) for v in cells.values()})
        == len(cells)
        == len(elements)
        == 300
    )
    assert all(len(set(ids)) == len(ids) == 4 for ids in cells.values())
    assert {i for ids in cells.values() for i in ids} == set(points)
    return points, cells


def fixture(data: dict[str, Rows]) -> dict[str, Any]:
    assert set(data) == {
        "*NODE",
        "*ELEMENT,TYPE=C3D4,ELSET=BODY",
        "*NSET,NSET=FIXED",
        "*NSET,NSET=END",
        "*SURFACE,TYPE=ELEMENT,NAME=TIP",
    }
    points, cells = geometry(data)
    assert sorted(cells) == list(range(1, 301))
    assert max(points) - min(points) > len(points)
    bounds = [(min(col), max(col)) for col in zip(*points.values(), strict=True)]
    assert bounds == [(0, 100), (-5, 5), (-5, 5)]
    faces: dict[tuple[int, ...], list[int]] = defaultdict(list)
    determinants, ratios = [], []
    for ids in cells.values():
        a, b, c, d = (points[i] for i in ids)
        determinants.append(det(sub(b, a), sub(c, a), sub(d, a)))
        edges = [math.dist(points[i], points[j]) for i, j in combinations(ids, 2)]
        ratios.append(max(edges) / min(edges))
        for i in ids:
            faces[tuple(sorted(set(ids) - {i}))].append(i)
    volume = math.fsum(determinants) / 6
    assert min(determinants) > 0 and math.isclose(volume, LENGTH * AREA, rel_tol=1e-12)
    tips = []
    weight: dict[int, float] = defaultdict(float)
    for tri, opposite in faces.items():
        a, b, c = (points[i] for i in tri)
        if len(opposite) == 2:
            sides = [det(sub(b, a), sub(c, a), sub(points[i], a)) for i in opposite]
            assert sides[0] * sides[1] < 0, tri
            continue
        assert len(opposite) == 1
        assert any(a[k] == b[k] == c[k] and a[k] in bounds[k] for k in range(3)), tri
        if a[0] == b[0] == c[0] == LENGTH:
            tips.append(tri)
            area = abs(det((1, 0, 0), sub(b, a), sub(c, a))) / 2
            for i in tri:
                weight[i] += area / 3
    fixed, end = (
        sorted(map(int, data["*NSET,NSET=" + name][0])) for name in ("FIXED", "END")
    )
    for x, members in [(0, fixed), (LENGTH, end)]:
        assert len(members) == 8 and members == sorted(
            i for i, p in points.items() if p[0] == x
        )
    assert len(data["*NSET,NSET=FIXED"]) == len(data["*NSET,NSET=END"]) == 1
    surface = data["*SURFACE,TYPE=ELEMENT,NAME=TIP"]
    assert all(side == "S1" for _, side in surface)
    assert sorted(tuple(sorted(cells[int(i)][:3])) for i, _ in surface) == sorted(tips)
    assert len(tips) == 10 and sorted(weight) == end
    assert all(math.isclose(v, AREA / len(end), rel_tol=1e-12) for v in weight.values())
    return {
        "nodes": len(points),
        "elements": len(cells),
        "fixed": fixed,
        "end": end,
        "tip_sides": len(tips),
        "volume_mm3": volume,
        "min_det_mm3": min(determinants),
        "max_edge_ratio": max(ratios),
        "node_area_mm2": dict(sorted(weight.items())),
    }


def reference(force: float) -> dict[str, float]:
    stress = force / AREA
    strain = stress / E
    u = strain * LENGTH
    return {
        "force_n": force,
        "load_per_node_n": force / 8,
        "stress_mpa": stress,
        "strain": strain,
        "tip_mm": u,
        "reaction_n": -force,
        "energy_j": force * u / 2000,
    }


def evidence(folder: Path) -> tuple[dict[str, Any], str, str, str, str]:
    """Read a closed evidence directory without opening a writer or a solver."""
    run = folder / "run"
    path = folder.parent / "models.sqlite3"
    assert path.is_file() and not any(
        Path(str(path) + suffix).exists() for suffix in ["-wal", "-journal"]
    )
    uri = path.as_uri() + "?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        ticket = db.execute(
            "SELECT record,checksum,request_id,model_id FROM tickets WHERE job_id=?",
            (folder.name,),
        ).fetchone()
        assert ticket and sha256(ticket[0]).digest() == ticket[1]
        job: dict[str, Any] = json.loads(ticket[0])
        row = db.execute(
            "SELECT record,checksum,source,normalized FROM models WHERE model_id=?",
            (ticket[3],),
        ).fetchone()
        assert row and sha256(row[0]).digest() == row[1]
    assert (folder.name, ticket[2], ticket[3]) == (
        job["job_id"],
        job["request_id"],
        job["model_id"],
    )
    assert all(job[k] == v for k, v in json.loads(row[0]).items())
    assert (
        job["status"] == "completed"
        and job["analysis"] == "static"
        and job["exit_code"] == 0
    )
    assert (job["nodes"], job["elements"], job["constrained_dofs"]) == (88, 300, 24)
    assert job["element_types"] == ["C3D4"] and job["pid"] > 0
    started = json.loads((run / "started.json").read_bytes())
    for key in (
        "job_id",
        "model_id",
        "request_id",
        "ticket_id",
        "run_id",
        "pid",
        "started_at",
        "solver_sha256",
        "input_sha256",
        "normalized_sha256",
    ):
        assert job[key] and started[key] == job[key], key
    source = (folder / "source.inp").read_bytes()
    normalized = (run / "mod.inp").read_bytes()
    assert (source, normalized) == (row[2], row[3])
    assert sha256(source).hexdigest() == job["input_sha256"]
    assert sha256(normalized).hexdigest() == job["normalized_sha256"]
    files = {
        name: (run / name).read_bytes() for name in ("ccx.log", "mod.dat", "mod.frd")
    }
    assert job["outputs_sha256"] == {k: sha256(v).hexdigest() for k, v in files.items()}
    log = files["ccx.log"]
    assert (
        b"CalculiX Version 2.24," in log
        and log.count(b"Static analysis was selected") == 1
    )
    assert (
        log.count(b"Job finished") == 1
        and b"*ERROR" not in log.upper()
        and b"*WARNING" not in log.upper()
    )
    return (
        job,
        source.decode(),
        normalized.decode(),
        files["mod.dat"].decode(),
        files["mod.frd"].decode(),
    )


def table(block: str) -> Points:
    rows = block.strip().splitlines()
    assert float(rows[0]) == 1
    points = {}
    for row in rows[1:]:
        if row.strip():
            i, x, y, z = row.split()
            assert int(i) not in points
            points[int(i)] = (float(x), float(y), float(z))
    return points


def check_run(
    folder: Path, original: dict[str, Rows], digest: str, expected: dict[str, float]
) -> dict[str, Any]:
    job, source, normalized, dat, frd = evidence(folder.resolve(strict=True))
    force = expected["force_n"]
    header = source.splitlines()[:4]
    assert header[:3] == [
        "** VE EXTERNAL 1 " + digest + " mm",
        "** ELSET BODY",
        "** FIXED NSET:FIXED",
    ]
    tag = header[3].split()[2]
    assert (
        tag in {"NSET:END", "SURFACE:TIP"}
        and header[3] == f"** LOAD {tag} N {int(force)},0,0"
    )
    orig, conn = geometry(original)
    assert geometry(cards(source)) == (orig, conn)
    model = cards(normalized)
    points, cells = geometry(model, True)
    ids = {i: n for i, n in enumerate(orig, 1)}
    for i, n in ids.items():
        assert math.dist(points[i], orig[n]) < 1e-10
    assert {i: tuple(ids[n] for n in cell) for i, cell in cells.items()} == conn
    assert list(map(float, model["*ELASTIC"][0])) == [E, 0]
    assert "*STATIC" in model and "*SOLID SECTION,ELSET=EM1,MATERIAL=M1" in model
    fixed = [i for i, p in points.items() if p[0] == 0]
    end = [i for i, p in points.items() if p[0] == LENGTH]
    bc = sorted(tuple(map(int, row)) for row in model["*BOUNDARY"])
    assert bc == [(n, d, d) for n in fixed for d in (1, 2, 3)]
    loads = [(int(n), int(d), float(f)) for n, d, f in model["*CLOAD"]]
    assert sorted(n for n, d, f in loads) == end
    assert all(
        d == 1 and math.isclose(f, expected["load_per_node_n"], rel_tol=1e-12)
        for n, d, f in loads
    )
    start = "displacements (vx,vy,vz) for set ALL and time"
    split = "forces (fx,fy,fz) for set ALL and time"
    assert dat.count(start) == dat.count(split) == frd.count(" -4  DISP") == 1
    part1, part2 = dat.split(start)[1].split(split)
    u, rf = table(part1), table(part2)
    assert u.keys() == rf.keys() == points.keys()
    block = frd.split(" -4  DISP")[1].split(" -3\n")[0]
    lines = [line for line in block.splitlines() if line.startswith(" -1")]
    assert len(lines) == len(points)
    for i, line in enumerate(lines, 1):
        assert int(line[3:13]) == i
        for j, offset in enumerate((13, 25, 37)):
            assert math.isclose(
                float(line[offset : offset + 12]), u[i][j], rel_tol=6e-6
            )
    assert all(u[i] == (0, 0, 0) for i in fixed)
    tip = math.fsum(u[i][0] for i in end) / len(end)
    peak = max(math.hypot(*v) for v in u.values())
    assert math.isclose(peak, job["max_displacement"], rel_tol=1e-9)
    reaction = [math.fsum(rf[i][k] for i in fixed) for k in range(3)]
    assert math.dist(reaction, job["reaction_force"]) < 1e-7
    balance = math.dist(reaction, [-force, 0, 0]) / force
    energy = math.fsum(u[n][0] * f for n, _, f in loads) / 2000
    # Model jobs export U only. Recover constant C3D4 du_x/dx via Cramer's rule.
    # With nu=0, sigma_xx = E * du_x/dx. Report the volume-weighted midsection.
    stresses = []
    for a, b, c, d in cells.values():
        if 40 <= sum(points[i][0] for i in (a, b, c, d)) / 4 <= 60:
            edges = [sub(points[i], points[a]) for i in (b, c, d)]
            delta = [
                (u[i][0] - u[a][0], e[1], e[2])
                for i, e in zip((b, c, d), edges, strict=True)
            ]
            jac = det(*edges)
            stresses.append((jac, E * det(*delta) / jac))
    stress = math.fsum(v * s for v, s in stresses) / math.fsum(v for v, _ in stresses)
    assert len(stresses) == 60 and all(
        math.isclose(s, expected["stress_mpa"], rel_tol=0.005) for _, s in stresses
    )
    assert math.isclose(tip, expected["tip_mm"], rel_tol=0.005) and balance < 0.001
    assert math.isclose(energy, expected["energy_j"], rel_tol=0.01)
    return {
        "job_id": job["job_id"],
        "model_id": job["model_id"],
        "ticket_id": job["ticket_id"],
        "run_id": job["run_id"],
        "request_id": job["request_id"],
        "load": tag,
        "input_sha256": job["input_sha256"],
        "normalized_sha256": job["normalized_sha256"],
        "outputs_sha256": job["outputs_sha256"],
        "tip_mm": tip,
        "peak_mm": peak,
        "reaction_n": reaction,
        "balance_error": balance,
        "energy_j": energy,
        "mid_cells": len(stresses),
        "reconstructed_stress_mpa": stress,
    }


def main() -> None:
    if not __debug__:
        raise SystemExit("This verifier requires Python assertions.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job", type=Path, nargs="?")
    parser.add_argument("--force-n", type=float, default=10000, choices=(5000, 10000))
    args = parser.parse_args()
    raw = BAR.read_bytes()
    data = cards(raw.decode("utf-8"))
    expected = reference(args.force_n)
    report: dict[str, Any] = {
        "source_sha256": sha256(raw).hexdigest(),
        "mesh": fixture(data),
        "reference": expected,
    }
    if args.job:
        report["measured"] = check_run(
            args.job, data, report["source_sha256"], expected
        )
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
