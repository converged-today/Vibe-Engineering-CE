"""Independent V1 check of the supplied two-material bars. Never dispatch a job.

Run without arguments for mesh and analytical references. Pass one or more
completed model-jobs/job-* directories, or a closed test workspace, to check
the model DB, frozen inputs, CalculiX output and each bar independently.
"""

import argparse
import itertools
import json
import math
import sqlite3
from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any

from v1_external_bar import Points, det, sub, table

SAMPLES = Path(__file__).resolve().parents[2] / "examples/personal-v1"
T4, HEX, T10 = "C3D4", "C3D8", "C3D10"
FILES = {
    "external-dual.inp": (HEX,),
    "external-dual-c3d10.inp": (T10,),
    "external-dual-mixed.inp": (T4, HEX, T10),
}
E = {"LEFT": 200000, "RIGHT": 100000}
RHO = {"LEFT": 8000, "RIGHT": 2700}
type Elements = dict[int, tuple[str, str, tuple[int, ...]]]
type Sections = list[tuple[str, list[str]]]


def parse(text: str) -> Sections:
    out: Sections = []
    for line in text.splitlines():
        if not line or line.startswith("**"):
            continue
        if line.startswith("*"):
            out.append((line, []))
        else:
            out[-1][1].append(line)
    return out


def rows(data: Sections, header: str) -> list[str]:
    [values] = [values for key, values in data if key == header]
    return values


def mesh(data: Sections) -> tuple[Points, Elements]:
    points: Points = {}
    cells: Elements = {}
    for key, values in data:
        if key in ("*NODE", "*NODE,NSET=ALL"):
            for row in values:
                i, x, y, z = row.split(",")
                assert int(i) not in points
                points[int(i)] = (float(x), float(y), float(z))
        if key.startswith("*ELEMENT,"):
            _, family, name = key.split(",")
            for row in values:
                label, *refs = map(int, row.split(","))
                assert label not in cells
                cells[label] = (
                    family.removeprefix("TYPE="),
                    name.removeprefix("ELSET="),
                    tuple(refs),
                )
    return points, cells


@dataclass
class Bar:
    name: str
    digest: str
    points: Points
    cells: Elements
    bodies: dict[str, set[int]]
    fixed: list[int]
    areas: dict[int, float]


def sample(name: str) -> Bar:
    raw = (SAMPLES / name).read_bytes()
    data = parse(raw.decode("utf8"))
    p, cells = mesh(data)
    assert list(p) == list(range(1, len(p) + 1)) and len(set(p.values())) == len(p)
    assert list(cells) == list(range(1, len(cells) + 1))
    assert len({frozenset(conn) for _, _, conn in cells.values()}) == len(cells)
    volumes: dict[tuple[str, str], float] = defaultdict(float)
    nodes: dict[tuple[str, str], set[int]] = defaultdict(set)
    tips = []
    areas: dict[int, float] = defaultdict(float)
    for i, (kind, zone, conn) in cells.items():
        assert kind in FILES[name] and zone in E
        assert len(set(conn)) == len(conn) == int(kind[3:])
        xyz = [p[n] for n in conn]
        xs = {x for x, y, z in xyz}
        assert max(xs) - min(xs) == 10 and (
            max(xs) <= 50 if zone == "LEFT" else min(xs) >= 50
        )
        nodes[kind, zone].update(conn)
        a, b, c, d = xyz[:4]
        if kind == HEX:
            assert det(sub(b, a), sub(d, a), sub(xyz[4], a)) == 1000
            assert xyz == [
                (a[0] + dx, a[1] + dy, a[2] + dz)
                for dx in (0, 10)
                for dy, dz in ((0, 0), (10, 0), (10, 10), (0, 10))
            ]
            volume = 1000.0
            boundary, face, side = conn[4:], conn[4:], "S2"
        else:
            assert det(sub(b, a), sub(c, a), sub(d, a)) == 1000
            volume = 1000 / 6
            if kind == T10:
                for node, (j, k) in zip(
                    xyz[4:],
                    [(0, 1), (1, 2), (2, 0), (0, 3), (1, 3), (2, 3)],
                    strict=True,
                ):
                    assert node == tuple(
                        (u + v) / 2 for u, v in zip(xyz[j], xyz[k], strict=True)
                    )
            boundary, face, side = conn[:3], conn[:3] if kind == T4 else conn[4:7], "S1"
        volumes[kind, zone] += volume
        if all(p[n][0] == 100 for n in boundary):
            tips.append(f"{i},{side}")
            # Signed shoelace sum on X=100. Linear triangles and squares use
            # corners. A quadratic triangle contributes only at mid-edge nodes.
            yz = [p[n][1:] for n in boundary]
            area = (
                abs(
                    sum(
                        y * v - z * u
                        for (y, z), (u, v) in itertools.pairwise([*yz, yz[0]])
                    )
                )
                / 2
            )
            assert area == (100 if kind == HEX else 50)
            for n in face:
                areas[n] += area / len(face)
    assert rows(data, "*SURFACE,TYPE=ELEMENT,NAME=TIP") == tips
    bodies = {}
    for kind in FILES[name]:
        left, right = nodes[kind, "LEFT"], nodes[kind, "RIGHT"]
        all_ids = left | right
        step = 5 if kind == T10 else 10
        center = {T4: 0, HEX: 20, T10: -20}[kind] if len(FILES[name]) > 1 else 0
        expected = set(
            itertools.product(
                range(0, 101, step),
                range(center - 5, center + 6, step),
                range(-5, 6, step),
            )
        )
        assert {p[n] for n in all_ids} == expected
        assert left & right == {n for n in all_ids if p[n][0] == 50}
        assert len(left & right) == (9 if kind == T10 else 4)
        assert all(math.isclose(volumes[kind, k], 5000) for k in E)
        assert math.isclose(math.fsum(areas.get(n, 0) for n in all_ids), 100)
        assert all(areas.get(n, 0) == 0 or p[n][0] == 100 for n in all_ids)
        bodies[kind] = all_ids
    assert sum(map(len, bodies.values())) == len(p)
    assert set.union(*bodies.values()) == set(p)
    for key, x in [("FIXED", 0), ("END", 100)]:
        ids = [
            int(n) for row in rows(data, "*NSET,NSET=" + key) for n in row.split(",")
        ]
        assert ids == [i for i, xyz0 in p.items() if xyz0[0] == x]
    fixed = [i for i, pos in p.items() if pos[0] == 0]
    return Bar(name, sha256(raw).hexdigest(), p, cells, bodies, fixed, dict(areas))


def reference(force: float) -> dict[str, float]:
    stress = force / 100
    interface = 50 * stress / E["LEFT"]
    tip = interface + 50 * stress / E["RIGHT"]
    return {
        "load_n": force,
        "interface_mm": interface,
        "tip_mm": tip,
        "stress_mpa": stress,
        "reaction_n": -force,
        "energy_j": force * tip / 2000,
    }


def deck(bar: Bar, text: str, modal: bool, normalized: bool) -> dict[int, float]:
    data = parse(text)
    p, cells = mesh(data)
    assert p == bar.points
    prefix, material = ("EM", "M") if normalized else ("BODY", "MAT")
    tags = {zone: prefix + str(i) for i, zone in enumerate(E, 1)}
    assert cells == {
        i: (k, tags[zone], conn) for i, (k, zone, conn) in bar.cells.items()
    }
    for i, zone in enumerate(E, 1):
        index = next(
            j
            for j, (card, _) in enumerate(data)
            if card == f"*MATERIAL,NAME={material}{i}"
        )
        key, values = data[index + 1]
        assert key == "*ELASTIC" and len(values) == 1
        assert list(map(float, values[0].split(","))) == [E[zone], 0]
        if modal:
            key, values = data[index + 2]
            assert key == "*DENSITY" and len(values) == 1
            assert math.isclose(float(values[0]), RHO[zone] * 1e-12, rel_tol=1e-12)
        assert data[index + 2 + int(modal)] == (
            f"*SOLID SECTION,ELSET={tags[zone]},MATERIAL={material}{i}",
            [],
        )
    boundaries = [list(map(int, s.split(","))) for s in rows(data, "*BOUNDARY")]
    dofs = sorted(
        (n, axis) for n, start, end in boundaries for axis in range(start, end + 1)
    )
    assert dofs == [(n, k) for n in bar.fixed for k in (1, 2, 3)]
    assert sum(key == "*DENSITY" for key, _ in data) == 2 * modal
    if modal:
        assert rows(data, "*FREQUENCY") == ["3"] and "*CLOAD" not in text
        return {}
    assert rows(data, "*STATIC") == []
    loads = {}
    for row in rows(data, "*CLOAD"):
        node, axis, value = row.split(",")
        assert axis == "1" and int(node) not in loads
        loads[int(node)] = float(value)
    assert loads.keys() == bar.areas.keys()
    for n, area in bar.areas.items():
        assert math.isclose(loads[n], 100 * area, rel_tol=1e-12), (n, area, loads[n])
    return loads


def output(folder: Path) -> tuple[dict[str, Any], str, str, str, str]:
    """Match the on-disk frozen model, ticket, process identity and raw outputs."""
    path = folder.parent / "models.sqlite3"
    assert path.is_file() and not any(
        Path(str(path) + x).exists() for x in ("-wal", "-journal")
    )
    with closing(
        sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)
    ) as db:
        query = """SELECT t.record,t.checksum,t.request_id,m.model_id,m.record,m.checksum,m.source,m.normalized
                 FROM tickets t JOIN models m ON m.model_id=t.model_id WHERE t.job_id=?"""
        [(ticket, cs, request, model, record, checksum, source, normalized)] = (
            db.execute(query, (folder.name,))
        )
    assert sha256(record).digest() == checksum and sha256(ticket).digest() == cs
    job: dict[str, Any] = json.loads(ticket)
    assert (folder.name, request, model) == (
        job["job_id"],
        job["request_id"],
        job["model_id"],
    )
    assert all(job[k] == v for k, v in json.loads(record).items())
    assert job["status"] == "completed" and job["exit_code"] == 0 and job["pid"] > 0
    run = folder / "run"
    started = json.loads((run / "started.json").read_bytes())
    for k in (
        "model_id",
        "input_sha256",
        "normalized_sha256",
        "solver_sha256",
        "job_id",
        "ticket_id",
        "request_id",
        "run_id",
        "pid",
        "started_at",
    ):
        assert job[k] and job[k] == started[k], k
    assert (
        source == (folder / "source.inp").read_bytes()
        and sha256(source).hexdigest() == job["input_sha256"]
    )
    assert (
        normalized == (run / "mod.inp").read_bytes()
        and sha256(normalized).hexdigest() == job["normalized_sha256"]
    )
    files = {k: (run / k).read_bytes() for k in ("mod.dat", "mod.frd", "ccx.log")}
    assert job["outputs_sha256"] == {k: sha256(v).hexdigest() for k, v in files.items()}
    log = files["ccx.log"]
    assert b"CalculiX Version 2.24," in log and log.count(b"Job finished") == 1
    assert b"*ERROR" not in log.upper() and b"*WARNING" not in log.upper()
    return (
        job,
        source.decode(),
        normalized.decode(),
        files["mod.dat"].decode(),
        files["mod.frd"].decode(),
    )


def vectors(block: str) -> Points:
    result = {}
    for line in block.splitlines():
        if not line.startswith(" -1"):
            continue
        n = int(line[3:13])
        assert n not in result
        result[n] = (float(line[13:25]), float(line[25:37]), float(line[37:49]))
    return result


def fields(bar: Bar, frd: str, freq: list[float]) -> list[Points]:
    assert frd.rstrip().endswith("9999")
    header, *frames = frd.split("    1PSTEP")
    assert len(frames) == len(freq)
    points, connectivity = header.split("    2C")[1].split("    3C")
    assert vectors(points) == bar.points
    lines = connectivity.splitlines()[1:-1]
    assert len(lines) == 2 * len(bar.cells)
    for i, (kind, _, conn) in bar.cells.items():
        assert list(map(int, lines[2 * i - 2].split()))[:3] == [
            -1,
            i,
            {T4: 3, HEX: 1, T10: 6}[kind],
        ]
        assert list(map(int, lines[2 * i - 1].split())) == [-2, *conn]
    fields_u = []
    for j, (frame, hz) in enumerate(zip(frames, freq, strict=True), 1):
        [meta] = [
            line for line in frame.splitlines() if line.lstrip().startswith("100CL")
        ]
        assert math.isclose(float(meta[12:24]), hz, rel_tol=6e-6)
        if len(freq) > 1:
            assert int(frame.split("1PMODE")[1].split()[0]) == j
        u = vectors(frame.split(" -4  DISP")[1])
        assert u.keys() == bar.points.keys() and all(
            u[n] == (0, 0, 0) for n in bar.fixed
        )
        assert all(math.isfinite(math.hypot(*v)) for v in u.values())
        assert any(any(v) for v in u.values())
        fields_u.append(u)
    return fields_u


def modal_check(bar: Bar, job: dict[str, Any], dat: str, frd: str) -> dict[str, Any]:
    eigen = dat.split("(CYCLES/TIME")[1].split("P A R T I C I P A T I O N")[0]
    frequencies: list[float] = []
    for row in eigen.splitlines()[1:]:
        if not row.strip():
            continue
        mode, value, omega, hz, imag = map(float, row.split())
        assert mode == len(frequencies) + 1 and hz > 0 and imag == 0
        assert math.isclose(omega**2, value, rel_tol=2e-6)
        assert math.isclose(omega, 2 * math.pi * hz, rel_tol=2e-6)
        frequencies.append(hz)
    assert (
        frequencies == job["frequencies_hz"] == sorted(frequencies)
        and len(frequencies) == 3
    )
    modes = fields(bar, frd, frequencies)
    maxima = [
        {kind: max(math.hypot(*u[n]) for n in ids) for kind, ids in bar.bodies.items()}
        for u in modes
    ]
    return {
        "frequencies_hz": frequencies,
        "density_kg_m3": RHO,
        "peak_shape_norm_by_body": maxima,
    }


def static_check(
    bar: Bar, job: dict[str, Any], dat: str, frd: str, loads: dict[int, float]
) -> dict[str, Any]:
    [raw] = fields(bar, frd, [1.0])
    displacements, reactions = dat.split(
        "displacements (vx,vy,vz) for set ALL and time"
    )[1].split("forces (fx,fy,fz) for set ALL and time")
    u, rf = table(displacements), table(reactions)
    assert u.keys() == rf.keys() == raw.keys()
    assert all(
        math.isclose(x, y, rel_tol=6e-6)
        for i in u
        for x, y in zip(u[i], raw[i], strict=True)
    )
    assert math.isclose(
        job["max_displacement"], max(math.hypot(*v) for v in u.values()), rel_tol=1e-9
    )
    total = [math.fsum(rf[i][k] for i in bar.fixed) for k in range(3)]
    assert math.dist(total, job["reaction_force"]) < 1e-7
    ref = reference(10000)
    parts = {}
    for kind, nodes in bar.bodies.items():
        support = nodes.intersection(bar.fixed)
        reaction = [math.fsum(rf[n][k] for n in support) for k in range(3)]
        force = math.fsum(loads.get(n, 0) for n in nodes)
        assert math.isclose(force, ref["load_n"], rel_tol=1e-12)
        balance = math.dist(reaction, [-force, 0, 0]) / force
        assert balance < 0.001
        energy = math.fsum(loads.get(n, 0) * u[n][0] for n in nodes) / 2000
        assert math.isclose(energy, ref["energy_j"], rel_tol=0.01)
        profiles = defaultdict(list)
        worst = 0.0
        for i in nodes:
            x = bar.points[i][0]
            profiles[x].append(u[i][0])
            expected = ref["stress_mpa"] * (
                min(50, x) / E["LEFT"] + max(0, x - 50) / E["RIGHT"]
            )
            worst = max(worst, math.dist(u[i], (expected, 0, 0)))
        assert worst <= 0.005 * ref["tip_mm"]
        mean = {x: math.fsum(v) / len(v) for x, v in profiles.items()}
        assert math.isclose(mean[50], ref["interface_mm"], rel_tol=0.005)
        assert math.isclose(mean[100], ref["tip_mm"], rel_tol=0.005)
        # FRD carries displacements only. Check each axial interval with its own E.
        xvalues = sorted(mean)
        stresses = [
            E["LEFT" if b <= 50 else "RIGHT"] * (mean[b] - mean[a]) / (b - a)
            for a, b in itertools.pairwise(xvalues)
        ]
        assert all(math.isclose(s, ref["stress_mpa"], rel_tol=0.005) for s in stresses)
        parts[kind] = {
            "load_n": force,
            "fixed_nodes": sorted(support),
            "interface_mm": mean[50],
            "tip_mm": mean[100],
            "max_displacement_error_mm": worst,
            "reaction_n": reaction,
            "stress_range_mpa_from_u": [min(stresses), max(stresses)],
            "balance_error": balance,
            "energy_j": energy,
        }
    return {"bars": parts, "reaction_n": total, "loads_n": loads}


def check(folder: Path, bars: list[Bar]) -> dict[str, Any]:
    job, source, normalized, dat, frd = output(folder.resolve(strict=True))
    [bar] = [b for b in bars if source.startswith(f"** VE EXTERNAL 2 {b.digest} mm\n")]
    modal = job["analysis"] == "frequency"
    assert job["analysis"] in ("static", "frequency") and job["modes"] == (
        3 if modal else 0
    )
    assert (job["nodes"], job["elements"], job["constrained_dofs"]) == (
        len(bar.points),
        len(bar.cells),
        3 * len(bar.fixed),
    )
    assert job["element_types"] == sorted(bar.bodies)
    hdr = ["** ELSET " + k + (f" KG/M3 {RHO[k]}" if modal else "") for k in E]
    hdr.append("** FIXED NSET:FIXED")
    if not modal:
        hdr.append(f"** LOAD SURFACE:TIP N {10000 * len(bar.bodies)},0,0")
    assert source.splitlines()[1 : len(hdr) + 2] == hdr + ["*NODE"]
    deck(bar, source, modal, False)
    loads = deck(bar, normalized, modal, True)
    result = (
        modal_check(bar, job, dat, frd)
        if modal
        else static_check(bar, job, dat, frd, loads)
    )
    keys = (
        "job_id",
        "request_id",
        "ticket_id",
        "model_id",
        "run_id",
        "analysis",
        "input_sha256",
        "normalized_sha256",
        "outputs_sha256",
    )
    return {
        "sample": bar.name,
        "source_sha256": bar.digest,
        **{k: job[k] for k in keys},
        **result,
    }


def main() -> None:
    if not __debug__:
        raise SystemExit("Python assertions required")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("paths", nargs="*", type=Path)
    args = ap.parse_args()
    bars = [sample(name) for name in FILES]
    report: dict[str, Any] = {
        "reference_per_bar": reference(10000),
        "samples": [],
        "runs": [],
    }
    for bar in bars:
        report["samples"].append(
            {
                "sample": bar.name,
                "source_sha256": bar.digest,
                "nodes": len(bar.points),
                "elements": len(bar.cells),
                "kinds": sorted(bar.bodies),
                "fixed": bar.fixed,
                "interface": [n for n, xyz in bar.points.items() if xyz[0] == 50],
                "tip_area_mm2_by_node": bar.areas,
                "total_load_n": len(bar.bodies) * 10000,
            }
        )
    for root in args.paths:
        if (root / "model-jobs").is_dir():
            root = root / "model-jobs"
        jobs = sorted(root.glob("job-*")) if root.name == "model-jobs" else [root]
        assert jobs, root
        report["runs"].extend(check(folder, bars) for folder in jobs)
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
