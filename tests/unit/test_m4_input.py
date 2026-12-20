"""四孔输入和技术核验的离线反例。使用合成片段，不启动外部服务或求解器。"""

import json
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

type Record = dict[str, Any]
ALL = tuple(f"H0{i}" for i in range(1, 9))
ACTIVE = ("H01", "H03", "H05", "H07")
NSETS = "".join(f"*Nset, nset={h}\n{i}\n" for i, h in enumerate(ALL, 1))
BOUNDARY = "*Boundary\n" + "".join(f"{h},1,3\n" for h in ALL)
FOUR = "*Boundary\nH01,1,3\nH03,1,3\nH05,1,3\nH07,1,3\n"
END = "*Node File\nU\n*End Step\n"


@pytest.fixture
def m4(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    return import_module("m4_input")


@pytest.mark.parametrize("rev", ["R04", "R05"])
def test_only_boundary_and_its_summary_change(
    m4: ModuleType, monkeypatch: pytest.MonkeyPatch, rev: str
) -> None:
    modal = import_module("m0_modal")
    geo = {"source": "test", "revisions": {rev: {"volume_mm3": 1, "mass_kg": 0.1}}}
    mesh = {
        "quality": {},
        "gmsh_version": "test",
        "supports": {name: [i] for i, name in enumerate(ALL, 1)},
    }
    files = {
        f"{rev}.step": b"step",
        "geometry.json": json.dumps(geo).encode(),
        "mesh.json": json.dumps(mesh).encode(),
    }
    snapshot = files.copy()

    def eight(
        g: Record, step: bytes, cells: Record, hashes: Record, revision: str
    ) -> tuple[bytes, Record]:
        assert g == geo and cells == mesh and revision == rev
        assert step == files[f"{rev}.step"] and set(hashes) == set(files)
        return (NSETS + BOUNDARY + END).encode(), {
            "holes": {h: {"node_count": i} for i, h in enumerate(ALL, 1)}
        }

    monkeypatch.setattr(modal, "build", eight)
    original, baseline = modal.inputs(files, rev)
    deck, summary = m4.build_four(files, rev)
    assert files == snapshot
    assert original == (NSETS + BOUNDARY + END).encode()
    assert deck == (NSETS + FOUR + END).encode()
    assert tuple(baseline["mesh"]["holes"]) == ALL
    assert summary["condition"] == "four"
    assert tuple(summary["mesh"]["holes"]) == ACTIVE
    assert all((h in summary["constraints"]) == (h in ACTIVE) for h in ALL)
    assert summary["source_sha256"] == {
        **baseline["source_sha256"],
        f"{rev}.inp": sha256(deck).hexdigest(),
    }
    assert (
        baseline["source_sha256"][f"{rev}.inp"]
        != summary["source_sha256"][f"{rev}.inp"]
    )
    assert modal.inputs(files, rev) == (original, baseline)
    assert modal.inputs(files, rev, "four") == (deck, summary)
    m4._boundaries(deck)


@pytest.mark.parametrize(
    "bad", [BOUNDARY.replace("H04,1,3\n", ""), BOUNDARY + BOUNDARY, FOUR]
)
def test_four_cannot_be_derived_from_an_incomplete_eight(
    m4: ModuleType, monkeypatch: pytest.MonkeyPatch, bad: str
) -> None:
    modal = import_module("m0_modal")
    monkeypatch.setattr(
        modal, "inputs", lambda files, rev: ((NSETS + bad + END).encode(), {})
    )
    with pytest.raises(ValueError, match="八孔模板"):
        m4.build_four({}, "R05")


@pytest.mark.parametrize(
    "bad",
    [
        BOUNDARY,
        FOUR.replace("H05", "H06"),
        FOUR.replace("H05", "H07"),
        FOUR.replace("H03,1,3", "H03,2,3"),
        FOUR + "H08,1,3\n",
        FOUR + FOUR,
        FOUR.replace("H07,1,3\n", ""),
        FOUR.replace("*Boundary", "*Boundary,op=NEW"),
    ],
)
def test_actual_constraints_must_match_even_with_all_nsets(
    m4: ModuleType, bad: str
) -> None:
    with pytest.raises(ValueError, match="边界块|实际四孔"):
        m4._boundaries((NSETS + bad + END).encode())


@pytest.fixture
def geometry() -> tuple[Record, Record, Record]:
    # 每个目标孔取一个 C3D10 片段，前两个角点在孔壁，节点 5 是对应的边中点。
    supports = {name: [100 + i] for i, name in enumerate(ALL)}
    nodes = []
    elements = []
    for i, (name, (x, y)) in enumerate(
        zip(ACTIVE, ((0, 50), (50, 0), (0, -50), (-50, 0)), strict=True)
    ):
        k = i * 10
        nodes.extend(
            [
                [k + 1, x + 4, y, 0],
                [k + 2, x, y + 4, 0],
                [k + 3, x + 6, y, 0],
                [k + 4, x + 6, y, 2],
                [k + 5, x + 2, y + 2, 0],
            ]
        )
        elements.append([i + 1, *range(k + 1, k + 11)])
        supports[name] = [k + 1, k + 2, k + 5]
    sets = {h: {"size": len(ids), "members": list(ids)} for h, ids in supports.items()}
    return (
        {"nodes": nodes, "elements": elements, "supports": supports},
        {"nsets": sets},
        {name: {"node_count": 3} for name in ACTIVE},
    )


def test_cardinal_holes_include_edge_midpoints(
    m4: ModuleType, geometry: tuple[Record, Record, Record]
) -> None:
    assert m4._constraints(*geometry) == {
        h: {"corners": 2, "midpoints": 1} for h in ACTIVE
    }


@pytest.mark.parametrize(
    "wrong", ["missing_mid", "wrong_hole", "duplicate", "shifted_mid"]
)
def test_geometry_is_checked_even_if_precheck_matches(
    m4: ModuleType, geometry: tuple[Record, Record, Record], wrong: str
) -> None:
    mesh, model, holes = geometry
    if wrong == "shifted_mid":
        mesh["nodes"][4][1] += 0.1
    else:
        ids = {
            "missing_mid": [1, 2],
            "wrong_hole": [11, 12, 15],
            "duplicate": [1, 2, 5, 5],
        }[wrong]
        mesh["supports"]["H01"] = ids
        model["nsets"]["H01"] = {"size": len(ids), "members": ids}
        holes["H01"]["node_count"] = len(ids)
    with pytest.raises(ValueError, match="H01"):
        m4._constraints(mesh, model, holes)


def test_even_hole_still_checked_in_precheck(
    m4: ModuleType, geometry: tuple[Record, Record, Record]
) -> None:
    geometry[1]["nsets"]["H04"]["members"] = [999]
    with pytest.raises(ValueError, match="H04"):
        m4._constraints(*geometry)


@pytest.mark.parametrize(
    "fault",
    ["none", "missing", "duplicate", "failed", "changed", "submitted", "sources"],
)
def test_precheck_requires_the_matching_log_entry(
    m4: ModuleType, tmp_path: Path, fault: str
) -> None:
    job = tmp_path / "jobs/J1"
    job.mkdir(parents=True)
    entry = "work/v001/R05.inp"
    files = {"R05.inp": "a" * 64}
    model = {"node_count": 10}
    pre = {"entry": entry, "conversion": {"scopes": {"MODEL": model}}}
    raw = json.dumps(pre).encode()
    (tmp_path / "precheck.json").write_bytes(
        raw + (b" " if fault == "changed" else b"")
    )
    record = {
        "precheck_sha256": sha256(raw).hexdigest(),
        "units": "mm-N-MPa",
        "target": {
            "job_id": "J1",
            "version": entry,
            "submission": {
                "solver": "calculix",
                "sources": files,
                "files": {"model.inp": files["R05.inp"]},
            },
        },
    }
    details = {
        **pre,
        "units": record["units"],
        "precheck": {"solver": "calculix", "unsupported": False, "errors": []},
        "outcome": "failed" if fault == "failed" else "passed",
        "file_hashes": files,
        "input_file_hashes": {} if fault == "sources" else files,
        "submission_sha256": "b" * 64 if fault == "submitted" else files["R05.inp"],
    }
    event = json.dumps({"tool": "precheck", "details": details}) + "\n"
    copies = {"missing": 0, "duplicate": 2}.get(fault, 1)
    (job / "log.jsonl").write_bytes((event * copies).encode())
    if fault == "none":
        assert m4._precheck_model(tmp_path, record) == model
    else:
        with pytest.raises(ValueError, match="预检日志|已变化"):
            m4._precheck_model(tmp_path, record)


def test_wrong_review_digest_and_eight_hole_package_are_rejected(
    m4: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    modal = import_module("m0_modal")
    monkeypatch.setattr(modal, "baseline", lambda: None)
    (tmp_path / "review.json").write_bytes(b"{}")
    with pytest.raises(ValueError, match="复核包摘要"):
        m4.audit_four(tmp_path, "0" * 64)
    monkeypatch.setattr(modal, "load_review", lambda root, sha: {"revision": "R05"})
    with pytest.raises(ValueError, match="四孔工况"):
        m4.audit_four(tmp_path, sha256(b"{}").hexdigest())


def test_audit_rechecks_the_actual_submission(
    m4: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    modal = import_module("m0_modal")
    fixture = import_module("m0_audit").FIXTURES["R05"]
    monkeypatch.setattr(modal, "baseline", lambda: None)
    exe = tmp_path / "solver"
    exe.write_bytes(b"test")
    inp = sha256((FOUR + END).encode()).hexdigest()
    record = {
        "condition": "four",
        "revision": "R05",
        "rib_mm": 5,
        "source_sha256": {
            "R05.step": fixture.step,
            "mesh.json": fixture.mesh,
            "geometry.json": "f" * 64,
            "R05.inp": inp,
        },
        "submission_path": "model.inp",
        "target": {
            "submission": {
                "files": {"model.inp": inp},
                "executable": str(exe),
                "executable_sha256": sha256(b"test").hexdigest(),
            }
        },
    }
    monkeypatch.setattr(modal, "load_review", lambda root, sha: record)
    (tmp_path / "model.inp").write_bytes((BOUNDARY + END).encode())
    with pytest.raises(ValueError, match="提交物"):
        m4.audit_four(tmp_path, "a" * 64)
