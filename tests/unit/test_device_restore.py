"""AC-071 离线传递。子进程只操作临时副本，TestClient 不监听端口。"""

import json
import os
import shutil
import subprocess
import sys
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from typing import Any
from zipfile import ZipFile, ZipInfo

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from vibe_engineering.api.personal import personal_router
from vibe_engineering.api.portable import portable_router
from vibe_engineering.workspace.portable import BlobStore
from vibe_engineering.workspace.portable_state import encode
from vibe_engineering.workspace.project import ProjectStore

type Row = dict[str, Any]
SCRIPT = Path(__file__).resolve().parents[2] / "scripts/device_restore.py"
DOC = encode({"format": "solidcraft/91", "features": [], "name": "private-marker"})
HASH = sha256(DOC).hexdigest()
ARCHIVE = "原件.zip"
BUNDLE = "transfer"
DEST = "恢复 工作区"
RECEIPT = "receipt.json"
PACK = ("pack", "--source", ARCHIVE, "--bundle", BUNDLE)
RESTORE = ("restore", "--bundle", BUNDLE, "--workspace", DEST, "--receipt", RECEIPT)
VERIFY = ("verify", "--source", ARCHIVE, "--bundle", BUNDLE, "--receipt", RECEIPT)
# 合成 Part 21 仅用于预检和引用测试，无实体生成或求解。
STEP = b"""ISO-10303-21;
HEADER;
FILE_NAME('sample.step','',(''),(''),'','','');
FILE_DESCRIPTION(('sample'),'2;1');
FILE_SCHEMA(('AUTOMOTIVE_DESIGN'));
ENDSEC;
DATA;
#1=(LENGTH_UNIT() NAMED_UNIT(*) SI_UNIT(.MILLI.,.METRE.));
#2=(GEOMETRIC_REPRESENTATION_CONTEXT(3) GLOBAL_UNIT_ASSIGNED_CONTEXT((#1)));
ENDSEC;
END-ISO-10303-21;"""


def _run(folder: Path, *args: str, ok: bool = True) -> Row:
    proc = subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", str(SCRIPT), *args],
        cwd=folder,
        capture_output=True,
        timeout=40,
        check=False,
    )
    assert not proc.stderr, proc.stderr.decode(errors="replace")
    result = json.loads(proc.stdout)
    assert isinstance(result, dict)
    assert proc.returncode == (0 if ok else 2), result
    assert result["ok"] is ok and result["physical_verified"] is False
    assert (
        str(folder) not in proc.stdout.decode() and b"private-marker" not in proc.stdout
    )
    return result


def _state() -> Row:
    ref = {"blob_sha256": HASH}
    record = {"id": "design", "rev": "V8", "ref": ref}
    entry = {
        "key": "V8",
        "base": "V8",
        "trial": "",
        "records": [record],
        "cad": {"vtSnap": "design", "scDraft": ref},
        "states": {},
        "cache": {},
        "focus": {},
    }
    state: Row = {
        "nodes": [
            {
                "id": "engine",
                "name": "private-marker",
                "type": "assembly",
                "parent": "",
                "rev": "V1",
            },
            {
                "id": "block",
                "name": "气缸体",
                "type": "part",
                "parent": "engine",
                "rev": "V8",
                "scDraft": ref,
                "vtSnap": "design",
            },
            {
                "id": "modal",
                "name": "模态",
                "type": "analysis",
                "parent": "block",
                "input": "block",
                "status": "运行中",
                "rev": "V8",
                "vtSnap": "design",
                "cases": [{"id": "case"}],
            },
            {"id": "req", "name": "需求", "type": "req", "parent": "block"},
        ],
        "edges": [{"a": "modal", "b": "req", "kind": "data"}],
        "selected": "block",
        "runs": [
            {
                "id": "history",
                "node": "modal",
                "rev": "V8",
                "caseId": "case",
                "vtSnap": "design",
                "input": {"analysisId": "modal", "object": "block"},
            }
        ],
        "cadVersions": [record],
        "assembly": "V8",
        "rev": "V8",
        "vt": {
            "schema": 1,
            "parts": {
                "block": {
                    "active": "V8",
                    "adopted": "V8",
                    "view": "V8",
                    "entries": {"V8": entry},
                }
            },
        },
        "enabled": {"CLI": False, "SolidCraft": False},
        "mode": "只读",
        "paused": False,
        "tabs": [{"k": "cad", "id": "block", "key": "cad:block"}],
        "active": "cad:block",
        "jobsConfig": {"tray": True, "cpu": 8},
        "lib": {
            "extConfig": {},
            "plugEvents": [],
            "req": {
                "req": {
                    "list": [
                        {
                            "sources": [
                                {"kind": "CAE", "key": "modal"},
                                {"kind": "手工录入", "ref": "manual", "x": 10},
                            ]
                        }
                    ]
                }
            },
        },
    }
    state["snaps"] = [{"id": "s1", "data": deepcopy(state)}]
    return state


def _archive(
    path: Path,
    state: Row,
    *,
    doc: bytes = DOC,
    extra: str = "",
    files: dict[str, bytes] | None = None,
) -> None:
    raw = encode(state)
    blobs = {HASH: doc, **(files or {})}
    manifest = encode(
        {
            "format": "VE-P1",
            "version": 1,
            "state_sha256": sha256(raw).hexdigest(),
            "blobs": {k: len(blobs[k]) for k in sorted(blobs)},
        }
    )
    with ZipFile(path, "w") as archive:
        for key, data in [
            ("state.json", raw),
            *(("blobs/" + k, v) for k, v in blobs.items()),
            ("manifest.json", manifest),
        ]:
            archive.writestr(ZipInfo(key), data)
        if extra:
            archive.writestr(ZipInfo(extra), b"x")


def _resign(path: Path, value: Row) -> None:
    # 模拟修改者也重算普通校验和。复核仍须根据原包重建期望值。
    def data() -> bytes:
        return (
            json.dumps(value, sort_keys=True, ensure_ascii=False, indent=2) + "\n"
        ).encode()

    value.pop("record_sha256")
    value["record_sha256"] = sha256(data()).hexdigest()
    path.write_bytes(data())


def _session(root: Path, archive: Path) -> Row:
    app = FastAPI()
    app.include_router(personal_router(root))
    app.include_router(portable_router(root))
    with TestClient(app) as client, ZipFile(archive) as package:
        response = client.get("/api/personal/session")
        assert (
            response.status_code == 200 and "X-VE-CAD-Damaged" not in response.headers
        )
        assert response.json() == client.get("/api/personal/recovery/1").json()
        assert response.json()["revision"] == 1
        db = response.json()["state"]
        assert len(db["catalog"]) == len(db["systems"]) == len(db["states"]) == 1
        system = db["index"]
        row = db["systems"][0]
        assert row[:2] == [system, db["catalog"][0][0]] and system.startswith("restore")
        state = db["states"][system]
        assert isinstance(state, dict)
        assert row[2] == state["nodes"][0]["name"]
        assert state["active"] == "flow:" and state["tabs"] == [
            {"id": "", "key": "flow:", "k": "flow"}
        ]
        assert (
            state["paused"] is True
            and state["mode"] == "只读"
            and not any(state["enabled"].values())
        )
        assert (
            state["memory"] == state["chatDraft"] == ""
            and state["messages"] == state["convos"] == state["jobs"] == []
        )
        source = json.loads(package.read("state.json"))
        assert (
            state["recoveredFrom"]["state_sha256"]
            == sha256(package.read("state.json")).hexdigest()
        )
        for key in ("vt", "runs", "edges", "cadVersions", "lib"):
            assert state[key] == source[key]
        for digest in json.loads(package.read("manifest.json"))["blobs"]:
            content = client.get("/api/personal/blobs/" + digest)
            assert content.status_code == 200 and content.content == package.read(
                "blobs/" + digest
            )
            assert sha256(content.content).hexdigest() == digest
        return state


def test_copy_reopens_and_remains_independent(tmp_path: Path) -> None:
    src = tmp_path / ARCHIVE
    _archive(src, _state())
    before = src.read_bytes(), src.stat().st_mtime_ns
    packed = _run(tmp_path, *PACK)
    assert (tmp_path / BUNDLE / "project.zip").read_bytes() == before[0]
    result = _run(tmp_path, *RESTORE, "--manifest-sha256", packed["manifest_sha256"])
    report = _run(tmp_path, *VERIFY, "--receipt-sha256", result["receipt_sha256"])
    assert report["source_unchanged"] and report["summary"] == packed["summary"]
    assert report["physical_status"] in {
        "same_signal_unverified",
        "insufficient_evidence",
    }
    for record in [tmp_path / RECEIPT, tmp_path / BUNDLE / "manifest.json"]:
        assert b"private-marker" not in record.read_bytes()
        assert str(tmp_path) not in record.read_text(encoding="utf8")
    state = _session(tmp_path / DEST, src)
    snapshot = state["snaps"][0]["data"]
    assert snapshot["paused"] is True and "jobs" not in snapshot
    assert state["nodes"][2]["status"] == snapshot["nodes"][2]["status"] == "待复核"
    other = _run(
        tmp_path,
        "restore",
        "--bundle",
        BUNDLE,
        "--workspace",
        "other",
        "--receipt",
        "other.json",
    )
    assert result["checkpoint_sha256"] != other["checkpoint_sha256"]
    assert (tmp_path / DEST / "project.vibe").read_bytes() != (
        tmp_path / "other" / "project.vibe"
    ).read_bytes()
    (tmp_path / BUNDLE / "project.zip").rename(tmp_path / "removed.zip")
    (BlobStore(tmp_path / "other").objects / HASH).write_bytes(b"x" * len(DOC))
    assert _session(tmp_path / DEST, src) == state
    assert (src.read_bytes(), src.stat().st_mtime_ns) == before


@pytest.mark.parametrize(
    "damage", ["truncated", "duplicate", "escape", "wrong_bytes", "missing"]
)
def test_zip_refused(tmp_path: Path, damage: str) -> None:
    src = tmp_path / ARCHIVE
    if damage == "duplicate":
        with pytest.warns(UserWarning, match="Duplicate"):
            _archive(src, _state(), extra="state.json")
    else:
        state = _state()
        if damage == "missing":
            state["nodes"][1]["scDraft"] = {"blob_sha256": "a" * 64}
        _archive(
            src,
            state,
            doc=b"x" * len(DOC) if damage == "wrong_bytes" else DOC,
            extra="../outside" if damage == "escape" else "",
        )
        if damage == "truncated":
            src.write_bytes(src.read_bytes()[:-22])
    before = src.read_bytes()
    _run(tmp_path, *PACK, ok=False)
    assert list(tmp_path.iterdir()) == [src] and src.read_bytes() == before


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("nodes.1.parent", "modal"),
        ("nodes.1.parent", "ghost"),
        ("edges.0.a", "gone"),
        ("graph", {"pos": {}, "groups": [{"id": "g", "ids": ["gone"]}], "pick": []}),
        ("cae", {"missing": {}}),
        ("nodes.2.name", "<img onerror=bad>"),
        ("nodes.2.input", "elsewhere"),
        ("vt.parts.block.adopted", "V9"),
        ("vt.parts.block.view", "V9"),
        ("vt.parts.block.entries.V8.records.0.id", "not-recorded"),
        ("vt.parts.block.entries.V8.cad.vtSnap", "wrong"),
        ("runs.0.node", "engine"),
        ("runs.0.caseId", "ghost"),
        ("runs.0.vtSnap", "ghost"),
        ("runs.0.input.analysisId", "wrong"),
        ("runs.0.sourceRun", "history"),
        ("snaps.0.data.nodes.1.parent", "gone"),
        ("snaps.0.data.enabled.CLI", True),
        ("snaps.0.data.nodes.1.scDraft", {"key": "scprivate"}),
        ("lib.extConfig", {"CLI": True}),
        ("jobs", []),
        ("credentials", "private-marker"),
        ("snaps.0.data.session", "private-marker"),
        ("nodes.1.auto_execute", True),
        ("nodes.1.runOnOpen", True),
        ("lib.queuedJobs", ["private-marker"]),
        ("nodes.1.clientSecret", "private-marker"),
        ("nodes.2.argv", ["test"]),
        ("lib.req.req.list.0.sources.0.key", "gone"),
        ("cadVersions.0.preview", {"blob_sha256": HASH}),
    ],
)
def test_reject_nonportable_state(tmp_path: Path, path: str, value: object) -> None:
    state = _state()
    obj: Any = state
    *parts, last = path.split(".")
    for key in parts:
        obj = obj[int(key)] if key.isdecimal() else obj[key]
    obj[last] = value
    _archive(tmp_path / ARCHIVE, state)
    _run(tmp_path, *PACK, ok=False)
    assert not (tmp_path / BUNDLE).exists()


@pytest.mark.parametrize(
    "fault",
    [
        "workspace",
        "receipt",
        "nested",
        "bundle",
        "pin",
        "archive",
        "sheet",
        "extra",
        "linked",
    ],
)
def test_target_never_overwrites(tmp_path: Path, fault: str) -> None:
    _archive(tmp_path / ARCHIVE, _state())
    _run(tmp_path, *PACK)
    folder, receipt = tmp_path / DEST, tmp_path / RECEIPT
    bundle = tmp_path / BUNDLE
    cmd = list(RESTORE)
    if fault == "workspace":
        folder.mkdir()
    if fault == "receipt":
        receipt.write_bytes(b"existing")
    if fault == "nested":
        folder.mkdir()
        (folder / "project.vibe").write_bytes(b"existing")
        cmd[4] = DEST + "/nested"
    if fault == "bundle":
        cmd[4] = BUNDLE + "/nested"
    if fault == "pin":
        cmd += ["--manifest-sha256", "b" * 64]
    if fault == "archive":
        data = (bundle / "project.zip").read_bytes()
        (bundle / "project.zip").write_bytes(data[:-1] + b"x")
    if fault == "sheet":
        sheet = bundle / "manifest.json"
        value = json.loads(sheet.read_bytes())
        value["summary"]["counts"]["runs"] += 1
        _resign(sheet, value)
    if fault == "extra":
        (bundle / "unwanted").write_bytes(b"x")
    if fault == "linked":
        try:
            os.link(bundle / "project.zip", tmp_path / "alias.zip")
        except OSError:
            pytest.skip("当前环境无法创建硬链接")

    def snapshot() -> dict[Path, bytes]:
        return {p: p.read_bytes() if p.is_file() else b"" for p in tmp_path.rglob("*")}

    before = snapshot()
    _run(tmp_path, *cmd, ok=False)
    assert snapshot() == before


def test_failed_restore_cleans_deep_objects(tmp_path: Path) -> None:
    # 暂存目录中的 data/cad/sha256/<摘要> 跨越 Windows MAX_PATH。
    root = tmp_path / ("深" * max(1, 178 - len(str(tmp_path))))
    root.mkdir()
    _archive(root / ARCHIVE, _state())
    _run(root, *PACK)
    manifest = root / BUNDLE / "manifest.json"
    value = json.loads(manifest.read_bytes())
    value["summary"]["counts"]["designs"] += 1
    _resign(manifest, value)
    failure = _run(root, *RESTORE, ok=False)
    assert "核验单格式" in failure["error"]
    assert {p.name for p in root.iterdir()} == {ARCHIVE, BUNDLE}


def test_receipt_must_match_origin_and_round_trip(tmp_path: Path) -> None:
    _archive(tmp_path / ARCHIVE, _state())
    _run(tmp_path, *PACK)
    _run(tmp_path, *PACK[:-1], "second")
    result = _run(tmp_path, *RESTORE)
    first = json.loads((tmp_path / BUNDLE / "manifest.json").read_bytes())
    other = json.loads((tmp_path / "second/manifest.json").read_bytes())
    assert first["challenge"] != other["challenge"]
    assert all(v != other["source"][k] for k, v in first["source"].items() if v)
    _run(tmp_path, *VERIFY[:4], "second", *VERIFY[5:], ok=False)
    _run(tmp_path, *VERIFY, "--machine-id", "private-marker", ok=False)
    _run(tmp_path, *VERIFY, "--receipt-sha256", "0" * 64, ok=False)
    receipt = tmp_path / RECEIPT
    original = receipt.read_bytes()
    for key, value in [
        ("physical_verified", True),
        ("physical_status", "verified"),
        ("checkpoint_sha256", "0" * 64),
        ("revision", True),
        ("restored", {"jobs": 1}),
        ("machine_id", "private-marker"),
        ("receiver", {"firmware": "fake"}),
    ]:
        _resign(receipt, {**json.loads(original), key: value})
        _run(tmp_path, *VERIFY, ok=False)
    receipt.write_bytes(original)
    _run(tmp_path, *VERIFY, "--receipt-sha256", result["receipt_sha256"])
    (tmp_path / ARCHIVE).write_bytes(b"changed")
    _run(tmp_path, *VERIFY, ok=False)
    assert (tmp_path / ARCHIVE).read_bytes() == b"changed"


def test_absent_machine_data_stays_unverified(tmp_path: Path) -> None:
    _archive(tmp_path / ARCHIVE, _state())
    _run(tmp_path, *PACK)
    sheet = tmp_path / BUNDLE / "manifest.json"
    value = json.loads(sheet.read_bytes())
    value["source"] = {"firmware": None, "installation": None}
    _resign(sheet, value)
    assert _run(tmp_path, *RESTORE)["physical_status"] == "insufficient_evidence"
    assert _run(tmp_path, *VERIFY)["physical_status"] == "insufficient_evidence"


@pytest.mark.parametrize(
    "fault",
    [
        "ok",
        "external",
        "out_of_range",
        "bool_index",
        "wrong_unit",
        "order",
        "count",
        "swap",
        "lost_node",
        "control",
        "script",
        "alias",
        "snapshot",
        "elsewhere",
        "wrong_id",
        "old_connectors",
        "old_assembly",
        "old_friction",
        "old_spatial",
        "old_multifriction",
        "old_joint",
        "old_gap",
        "old_clamp",
        "old_statics",
    ],
)
def test_step_and_mesh_roles(tmp_path: Path, fault: str) -> None:
    step = STEP
    mesh = b"*NODE\n1,0,0,0\n2,1,0,0\n3,0,1,0\n4,0,0,1\n*ELEMENT,TYPE=C3D4,ELSET=SOLID\n1,1,2,3,4\n"
    if fault == "external":
        step = step.replace(b"sample.step", b"../sample.step")
    if fault == "control":
        mesh += b"*STEP\n*FREQUENCY\n3\n*END STEP\n"
    if fault == "lost_node":
        mesh = mesh.replace(b"1,1,2,3,4", b"1,1,2,3,7")
    if fault == "script":
        mesh += b"*INCLUDE,INPUT=other.inp\n"
    if fault == "swap":
        step, mesh = mesh, step
    source, block = sha256(step).hexdigest(), sha256(mesh).hexdigest()
    settings = {"size_mm": 0, "order": "1", "fineness": "5"}
    ident = sha256(
        json.dumps(["step-v1", "4.15.2", source, 0.0, 1, 5]).encode()
    ).hexdigest()
    version: Row = {
        "element_type": "C3D4",
        "nodes": 4,
        "elements": 1,
        "settings": settings,
        "gmsh_version": "4.15.2",
        "source_unit": "mm",
        "mesh": {"blob_sha256": block},
        "mesh_id": ident,
    }
    record: Row = {
        "source": {"blob_sha256": source},
        "selected": 1,
        "versions": [deepcopy(version), version],
    }
    version["mesh_id"] = sha256(
        json.dumps(["step-v2", "4.15.2", source, 0.0, 1, 5]).encode()
    ).hexdigest()
    state = _state()
    state["nodes"][1]["stepMesh"] = record
    state["snaps"][0]["data"]["nodes"][1]["stepMesh"] = deepcopy(record)
    if fault == "out_of_range":
        record["selected"] = 2
    if fault == "bool_index":
        record["selected"] = True
    if fault == "snapshot":
        state["snaps"][0]["data"]["nodes"][1]["stepMesh"]["selected"] = -1
    if fault == "wrong_unit":
        version["source_unit"] = "m"
    if fault == "order":
        settings["order"] = "2"
    if fault == "wrong_id":
        version["mesh_id"] = "e" * 64
    if fault.startswith("old_"):
        version[fault[4:]] = [] if fault == "old_connectors" else {}
    if fault == "count":
        record["versions"][0]["elements"] = 2
    if fault == "alias":
        state["nodes"][1]["modelRef"] = record["source"]
    if fault == "elsewhere":
        state["lib"]["stepMesh"] = record
    _archive(tmp_path / ARCHIVE, state, files={source: step, block: mesh})
    result = _run(tmp_path, *PACK, ok=fault == "ok")
    if fault != "ok":
        assert not (tmp_path / BUNDLE).exists()
        return
    files = result["summary"]["files"]
    assert files[source] == {"role": "step", "references": 2, "bytes": len(step)}
    assert files[block] == {"role": "mesh", "references": 4, "bytes": len(mesh)}
    _run(tmp_path, *RESTORE)
    _run(tmp_path, *VERIFY)
    restored = _session(tmp_path / DEST, tmp_path / ARCHIVE)
    assert restored["nodes"][1]["stepMesh"] == record
    assert restored["snaps"][0]["data"]["nodes"][1]["stepMesh"] == record


def _b5_mesh(solids: int, order: int, fault: str) -> tuple[bytes, int, int]:
    # 首体的两个四面体共享 S1，第二体与首体坐标贴合但独立编号。
    pts = [
        (0.0, 0.0, 0.0),
        (1.0, 0.0, 0.0),
        (0.0, 1.0, 0.0),
        (0.0, 0.0, 1.0),
        (0.0, 0.0, -1.0),
    ]
    cells = [[1, 2, 3, 4], [1, 3, 2, 5]]
    if solids == 2:
        if fault == "shared_vertex":
            pts.extend([pts[1], pts[3], (0.0, -1.0, 0.0)])
            cells.append([1, 6, 7, 8])
        else:
            pts.extend([pts[0], pts[1], pts[3], (0.0, -1.0, 0.0)])
            cells.append([6, 7, 8, 9])
    if order == 2:
        mids: dict[tuple[int, ...], int] = {}
        for cell in cells:
            for i, j in ((0, 1), (1, 2), (2, 0), (0, 3), (1, 3), (2, 3)):
                a, b = cell[i], cell[j]
                edge = tuple(sorted((a, b)))
                if edge not in mids or fault == "split_edge" and edge == (1, 2):
                    x, y, z = pts[a - 1]
                    u, v, w = pts[b - 1]
                    pts.append(((x + u) / 2, (y + v) / 2, (z + w) / 2))
                    mids[edge] = len(pts)
                cell.append(mids[edge])
    rows = [
        "*NODE",
        *(f"{i},{x},{y},{z}" for i, (x, y, z) in enumerate(pts, 1)),
        f"*ELEMENT,TYPE=C3D{len(cells[0])},ELSET=SOLID",
        *(f"{i}," + ",".join(map(str, cell)) for i, cell in enumerate(cells, 1)),
    ]
    return ("\n".join(rows) + "\n").encode(), len(pts), len(cells)


def _b5_mapping(block: str, solids: int, fault: str) -> bytes:
    pairs = [[[1, 2], [2, 4]], [[1, 4], [2, 2]], [[1, 3]], [[2, 3]]]
    if solids == 2:
        pairs.extend([[[3, i]] for i in range(1, 5)])
    faces: list[Row] = [
        {"id": 10 * i, "body": 1 if i <= 4 else 2, "kind": "Plane", "sides": sides}
        for i, sides in enumerate(pairs, 1)
    ]
    mapping: Row = {"schema": 1, "mesh_sha256": block, "faces": faces}
    if fault == "unbound":
        mapping["mesh_sha256"] = HASH
    if fault == "bad_schema":
        mapping["schema"] = True
    if fault == "duplicate_id":
        faces[1]["id"] = 10
    if fault == "invalid_kind":
        faces[1]["kind"] = ""
    if fault == "mix_bodies":
        faces[4]["body"] = 1
    if fault == "body_gap":
        faces[4]["body"] = 3
    if fault == "missing_side":
        pairs[0].pop()
    if fault == "empty_face":
        faces.append({"body": 1, "kind": "Plane", "id": 5, "sides": []})
    bad_side = {
        "interior": [1, 1],
        "duplicate_side": [1, 3],
        "bad_side": [1, 5],
        "bool_label": [True, 2],
    }
    if fault in bad_side:
        pairs[0][0] = bad_side[fault]
    # 即使重算所有普通摘要，仍应从 INP 重新判定几何外表面与归属。
    return encode(mapping)


def _b5_support(ident: str, solids: int, fault: str) -> Row:
    # maxCAD=40。42 是面 10 的 S2，43 是面 30 的 S3，41 为内部面。
    group: Row = {
        "name": "支承组",
        "ids": [20, 42] if solids == 1 else [20, 82],
    }
    support: Row = {
        "mesh_id": ident,
        "ids": [10, 43] if solids == 1 else [],
        "sets": [group],
    }
    if fault == "support_multi":
        # 多体允许命名选集，但不能同时应用接触与模态支承。
        support["ids"] = [20]
    if fault == "wrong_version":
        support["mesh_id"] = HASH
    bad_ids = {
        "nonexistent": [1],
        "bool_id": [True],
        "internal_id": [41],
        "duplicate": [42, 42],
        "overlap": [10, 42],
    }
    if fault in bad_ids:
        support["ids"] = bad_ids[fault]
    if fault == "set_overlap":
        group["ids"] = [20, 44]
    if fault == "empty_set":
        group["ids"] = []
    group["name"] = {
        "bad_name": "<bad>",
        "control_name": "支\x7f承",
        "untrimmed": " 支承",
        "long_name": "面" * 49,
    }.get(fault, group["name"])
    if fault == "duplicate_name":
        support["sets"].append(deepcopy(group))
    return support


def _b5_contact(ident: str, block: str, topo: str, source: str, fault: str) -> Row:
    key = f"stack-v1:{ident}:{block}:{topo}".encode()
    contact: Row = {
        "mesh_id": ident,
        "candidate_sha256": sha256(key).hexdigest(),
        "guide": "xmin-ymin",
        "master_face": 10,
        "support_face": 20,
        "slave_face": 50,
        "load_face": 60,
        "young_mpa": 100,
        "poisson": 0.45,
        "force_n": 0.1,
    }
    faults: dict[str, Row] = {
        "bad_candidate": {"candidate_sha256": source},
        "other_version": {"mesh_id": source},
        "face_owner": {"load_face": 40},
        "repeated_face": {"load_face": 50},
        "unknown_face": {"load_face": 90},
        "wrong_guide": {"guide": "custom"},
        "young": {"young_mpa": 99},
        "poisson": {"poisson": 0.46},
        "force": {"force_n": 0},
        "boolean": {"force_n": True},
        "confirmed": {"confirmed": True},
        "ticket": {"ticket": "bogus"},
    }
    contact.update(faults.get(fault, {}))
    return contact


@pytest.mark.parametrize(
    ("solids", "order", "fault"),
    [
        (1, 1, "ok"),
        (1, 2, "ok"),
        (2, 1, "ok"),
        (2, 2, "ok"),
        (1, 2, "split_edge"),
        *(
            (1, 1, key)
            for key in (
                "missing_topology",
                "v2_with_topology",
                "unbound",
                "bad_schema",
                "wrong_count",
                "duplicate_id",
                "interior",
                "duplicate_side",
                "missing_side",
                "bad_side",
                "empty_face",
                "invalid_kind",
                "bool_label",
                "wrong_version",
                "nonexistent",
                "bool_id",
                "internal_id",
                "duplicate",
                "overlap",
                "set_overlap",
                "empty_set",
                "bad_name",
                "control_name",
                "untrimmed",
                "long_name",
                "duplicate_name",
                "snapshot",
                "strategy",
                "contact_single",
                "duplicate_mesh",
                "snapshot_rebind",
                "bad_unselected",
                "version_grant",
                "metric_grant",
            )
        ),
        *(
            (2, 1, key)
            for key in (
                "shared_vertex",
                "mix_bodies",
                "body_gap",
                "support_multi",
                "bad_candidate",
                "other_version",
                "face_owner",
                "repeated_face",
                "unknown_face",
                "wrong_guide",
                "young",
                "poisson",
                "force",
                "boolean",
                "confirmed",
                "ticket",
            )
        ),
        (2, 2, "contact_quadratic"),
    ],
)
def test_topology_and_choices(
    tmp_path: Path, solids: int, order: int, fault: str
) -> None:
    mesh, nodes, elements = _b5_mesh(solids, order, fault)
    source, block = sha256(STEP).hexdigest(), sha256(mesh).hexdigest()
    raw = _b5_mapping(block, solids, fault)
    topo = sha256(raw).hexdigest()
    files = {source: STEP, block: mesh, topo: raw}
    schema = "step-v2" if fault == "v2_with_topology" else "step-v3"
    ident = sha256(
        json.dumps([schema, "4.15.2", source, 0.0, order, 5]).encode()
    ).hexdigest()
    version: Row = {
        "element_type": "C3D4" if order == 1 else "C3D10",
        "nodes": nodes,
        "elements": elements,
        "settings": {"size_mm": 0, "order": order, "fineness": "5"},
        "gmsh_version": "4.15.2",
        "source_unit": "mm",
        "mesh": {"blob_sha256": block},
        "mesh_id": ident,
        "solids": 3 if fault == "wrong_count" else solids,
        "topology": {"blob_sha256": topo},
    }
    if fault == "missing_topology":
        del version["topology"], files[topo]
    elif fault != "v2_with_topology":
        version["strategy"] = False if fault == "strategy" else "default"
        if solids == 1 or fault == "support_multi":
            version["support"] = _b5_support(ident, solids, fault)
        if (solids == 2 and order == 1) or fault in (
            "contact_quadratic",
            "contact_single",
        ):
            version["contact"] = _b5_contact(ident, block, topo, source, fault)
    state = _state()
    record: Row = {
        "source": {"blob_sha256": source},
        "selected": 0,
        "versions": [version],
    }
    state["nodes"][1]["stepMesh"] = record
    if fault in ("duplicate_mesh", "bad_unselected"):
        other = deepcopy(version)
        if fault == "bad_unselected":
            # 相同单元连接、不同设置的两个网格版本不能共用未重新绑定的选集。
            other["settings"]["size_mm"] = 1.0
            other["mesh_id"] = sha256(
                json.dumps([schema, "4.15.2", source, 1.0, order, 5]).encode()
            ).hexdigest()
        record["versions"].append(other)
    snapshot = deepcopy(version)
    if fault == "snapshot_rebind":
        # 同一版本在快照中另挂一份通过摘要检查的面映射。
        alternate = raw + b"\n"
        digest = sha256(alternate).hexdigest()
        files[digest] = alternate
        snapshot["topology"] = {"blob_sha256": digest}
    if fault == "version_grant":
        snapshot["confirmed"] = True
    if fault == "metric_grant":
        snapshot["size_mm"] = {"confirmed": True}
    if "support" in snapshot:
        snapshot["support"]["ids"] = [1] if fault == "snapshot" else []
    state["snaps"][0]["data"]["nodes"][1]["stepMesh"] = {
        **record,
        "versions": [snapshot],
    }
    _archive(tmp_path / ARCHIVE, state, files=files)
    result = _run(tmp_path, *PACK, ok=fault == "ok")
    if fault != "ok":
        assert not (tmp_path / BUNDLE).exists()
        return
    assert result["summary"]["files"][topo] == {
        "role": "topology",
        "bytes": len(raw),
        "references": 2,
    }
    _run(tmp_path, *RESTORE)
    _run(tmp_path, *VERIFY)
    restored = _session(tmp_path / DEST, tmp_path / ARCHIVE)
    assert restored["nodes"][1]["stepMesh"] == record
    assert restored["snaps"][0]["data"]["nodes"][1]["stepMesh"]["versions"] == [
        snapshot
    ]


@pytest.mark.skipif(
    not os.environ.get("VE_DEVICE_MESH_ZIP"), reason="未指定真实网格 ZIP"
)
def test_optional_b4_mesh(tmp_path: Path) -> None:
    source = Path(os.environ["VE_DEVICE_MESH_ZIP"])
    expected = sha256(source.read_bytes()).hexdigest()
    shutil.copyfile(source, tmp_path / ARCHIVE)
    _run(tmp_path, *PACK)
    result = _run(tmp_path, *RESTORE)
    assert _run(tmp_path, *VERIFY)["summary"]["archive_sha256"] == expected
    state = _session(tmp_path / DEST, tmp_path / ARCHIVE)
    records = [n["stepMesh"] for n in state["nodes"] if "stepMesh" in n]
    with ZipFile(source) as archive:
        original = json.loads(archive.read("state.json"))
        assert records == [n["stepMesh"] for n in original["nodes"] if "stepMesh" in n]
    assert records
    files = result["summary"]["files"]
    for record in records:
        assert 0 <= record["selected"] < len(record["versions"])
        assert files[record["source"]["blob_sha256"]]["role"] == "step"
        for version in record["versions"]:
            assert version["nodes"] >= 4 and version["elements"] > 0
            assert version["element_type"] in {"C3D4", "C3D10"}
            assert files[version["mesh"]["blob_sha256"]]["role"] == "mesh"
            if "topology" in version:
                assert files[version["topology"]["blob_sha256"]]["role"] == "topology"
    assert sha256(source.read_bytes()).hexdigest() == expected


@pytest.mark.skipif(
    not os.environ.get("VE_DEVICE_CAD_ZIP"), reason="未指定 B3 真实 VE-P1 ZIP"
)
def test_optional_b3_cad(tmp_path: Path) -> None:
    source = Path(os.environ["VE_DEVICE_CAD_ZIP"])
    expected = "b823c269c6285197a54ba618d872f2a546df039b83ce629252bedc127688010a"
    assert sha256(source.read_bytes()).hexdigest() == expected
    shutil.copyfile(source, tmp_path / ARCHIVE)
    _run(tmp_path, *PACK)
    result = _run(tmp_path, *RESTORE)
    assert _run(tmp_path, *VERIFY)["summary"]["archive_sha256"] == expected
    state = _session(tmp_path / DEST, tmp_path / ARCHIVE)
    assert state["rib"] == 6 and state["assembly"] == "V8" and len(state["nodes"]) == 56
    version = state["vt"]["parts"]["block"]["entries"]["V8-T1"]
    draft = next(n for n in state["nodes"] if n["id"] == "block")["scDraft"]
    assert draft == version["cad"]["scDraft"] == version["records"][-1]["ref"]
    files = result["summary"]["files"]
    assert files[draft["blob_sha256"]] == {
        "role": "document",
        "bytes": 194802,
        "references": 3,
    }
    preview = version["records"][-1]["preview"]["blob_sha256"]
    assert files[preview] == {"role": "preview", "bytes": 222563, "references": 1}
    _, data = ProjectStore(tmp_path / DEST).read()
    assert data and sha256(data).hexdigest() == result["checkpoint_sha256"]
    assert sha256(source.read_bytes()).hexdigest() == expected
