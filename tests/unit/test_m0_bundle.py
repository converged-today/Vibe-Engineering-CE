"""M0 归档回归只用合成 ZIP，不启动实机程序。"""

import importlib
import json
from hashlib import sha256
from pathlib import Path
from types import ModuleType
from zipfile import ZipFile

import pytest


@pytest.fixture
def verifier(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    return importlib.import_module("m0_verify_bundle")


def sample(path: Path, change: str = "", *, revision: str = "R04") -> str:
    def encode(data: object) -> bytes:
        return json.dumps(data).encode()

    def digest(data: bytes) -> str:
        return sha256(data).hexdigest()

    other = "R05" if revision == "R04" else "R04"
    width = 4 if revision == "R04" else 5
    inp, step = revision + ".inp", revision + ".step"
    archive = {}
    geometry = {}
    for name, rib in [("R04", 4), ("R05", 5)]:
        native = encode({"rib_mm": rib})
        solid = name.encode()
        archive[f"native/{name}.native.json"] = native
        archive[f"native/{name}.step"] = solid
        archive[f"mesh/{name}/nominal/mesh.json"] = encode(
            {"step_sha256": digest(solid)}
        )
        geometry[name] = {
            "rib_mm": rib,
            "native_sha256": digest(native),
            "step_sha256": digest(solid),
        }
    archive["native/geometry.json"] = encode({"revisions": geometry})
    deck = inp.encode()
    originals = {
        "geometry.json": archive["native/geometry.json"],
        "mesh.json": archive[
            f"mesh/{other if change == 'mesh' else revision}/nominal/mesh.json"
        ],
        step: archive["native/" + step],
        inp: deck,
    }
    source = {name: digest(raw) for name, raw in originals.items()}
    for name, contents in originals.items():
        archive["review/source/" + name] = contents
    for name in (
        "input/" + inp,
        "work/v001/" + inp,
        "work/v001/.submission/model.inp",
        "run/R1/" + inp,
    ):
        archive["review/jobs/J1/" + name] = deck
    review = {
        "revision": revision,
        "rib_mm": width,
        "source_sha256": source,
        "target": {
            "job_id": "J1",
            "version": "work/v001/" + inp,
            "submission": {
                "sources": {inp: digest(deck)},
                "files": {"model.inp": digest(deck)},
            },
        },
    }
    sig = digest(encode(review))
    replay = {"review_sha256": sig}
    if change != "legacy":
        replay["revision"] = other if change == "replay" else revision
    raw = {
        "model.inp": deck,
        "model.dat": b"dat",
        "model.frd": b"frd",
        "ccx.log": b"log",
    }
    table = [str(500 + mode) for mode in range(1, 7)]
    metrics = {"frequencies": table}
    published = {
        "job_id": "J1",
        "run_id": "R2" if change == "metric-run" else "R1",
        "metrics": metrics,
        "vtu": "other.vtu" if change == "metric-vtu" else "a.vtu",
    }
    outputs = {
        "results/metrics.json": encode(published),
        "results/a.vtu": b"simulated",
        **{"run/R1/ccx/" + name: payload for name, payload in raw.items()},
    }
    for key, payload in outputs.items():
        archive["review/jobs/J1/" + key] = payload
    data = {
        "job_id": "J1",
        "run_id": "R1",
        "input": review | {"revision": other} if change == "input" else review,
        "review_sha256": sig,
        "signoff": {
            "review_sha256": sig,
            "confirmation": {
                "reviewer": "PYTEST-SIMULATION-ONLY (no engineer sign-off)"
            },
        },
        "metrics": metrics,
        "fields": [
            {"mode": n, "dat_hz": hz}
            for n, hz in enumerate(table, 1)
            if not (change == "field" and n == 4)
        ],
        "sha256": {}
        if change == "empty-index"
        else {key: digest(payload) for key, payload in outputs.items()},
    }
    archive.update(
        {
            "review/result.json": encode(data),
            "review/review.json": encode(review),
            "review/confirmation.json": encode(data["signoff"]),
            "review/raw.json": encode(
                {
                    "run_id": "R1",
                    "dat_hz": table[::-1] if change == "raw" else table,
                    "sha256": {key: digest(payload) for key, payload in raw.items()},
                }
            ),
            "audit.json": encode({"review_sha256": sig, "source_sha256": source}),
            "replay.json": encode(replay),
        }
    )
    if change == "extra-step":
        archive[f"review/source/{other}.step"] = archive[f"native/{other}.step"]
    if change == "wrong-deck":
        archive["review/jobs/J1/run/R1/ccx/model.inp"] = other.encode()
    if change == "foreign":
        archive[f"native/{revision}.native.json"] = archive[
            f"native/{other}.native.json"
        ]
    if change == "renamed":
        archive["review/source/" + step] = archive[f"native/{other}.step"]
    if change == "outside":
        archive["../report.json"] = b"no extraction"
    if change == "cross":
        archive["review/jobs/J1/results/a.vtu"] = b"different"
    manifest = {
        "run_id": "R1",
        "review_sha256": sig,
        "sha256": {name: sha256(blob).hexdigest() for name, blob in archive.items()},
    }
    if change == "tampered":
        archive["review/review.json"] = b"modified"
    if change == "extra":
        archive["unexpected.txt"] = b"unlisted"
    with ZipFile(path, "x") as z:
        z.writestr("manifest.json", json.dumps(manifest))
        for key, value in archive.items():
            z.writestr(key, value)
    return sha256(path.read_bytes()).hexdigest()


@pytest.mark.parametrize(
    ("revision", "change"), [("R04", "legacy"), ("R04", ""), ("R05", "")]
)
def test_reads_without_extracting(
    tmp_path: Path, verifier: ModuleType, revision: str, change: str
) -> None:
    path = tmp_path / "回归 记录.zip"
    sig = sample(path, change, revision=revision)
    with ZipFile(path) as z:
        n = len(z.namelist()) - 1
    assert verifier.verify_bundle(path, sig, "R1") == n
    assert verifier.verify_bundle(path, sig, "R1", revision=revision) == n
    with pytest.raises(ValueError, match="指定修订"):
        verifier.verify_bundle(
            path, sig, "R1", revision="R05" if revision == "R04" else "R04"
        )
    assert list(tmp_path.iterdir()) == [path]
    assert sha256(path.read_bytes()).hexdigest() == sig


def test_rejects_unrelated_files_and_never_exports_editor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    bundle = importlib.import_module("m0_bundle")
    for name in ("native", "mesh", "review"):
        (tmp_path / name).mkdir()
    for name in (
        "audit.json",
        "replay.json",
        "TEST-ONLY.txt",
        "modes.html",
        "native/editor.html",
        "native/R04.step",
    ):
        (tmp_path / name).write_text("test", encoding="utf-8")
    selected = bundle.files(tmp_path)
    assert "native/editor.html" not in selected
    assert "native/R04.step" in selected
    (tmp_path / "review" / "unrelated.json").write_bytes(b"{}")
    with pytest.raises(ValueError, match="意外文件"):
        bundle.files(tmp_path)


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ("digest", "整包摘要"),
        ("run", "运行号"),
        ("cross", "运行结果"),
        ("tampered", "内容摘要"),
        ("field", "振型清单"),
        ("outside", "异常文件路径"),
        ("extra", "ZIP 内容"),
        ("extra-step", "输入文件混版"),
        ("wrong-deck", "冻结 INP"),
        ("mesh", "网格混版"),
        ("renamed", "复核源文件"),
        ("foreign", "原生件"),
        ("replay", "重放"),
        ("legacy", "重放"),
        ("input", "运行输入"),
        ("empty-index", "结果索引"),
        ("metric-run", "结果索引"),
        ("metric-vtu", "结果索引"),
        ("raw", "原表"),
    ],
)
def test_rejects_inconsistent_archive(
    tmp_path: Path, verifier: ModuleType, change: str, reason: str
) -> None:
    path = tmp_path / "test.zip"
    sig = sample(path, change, revision="R05")
    with pytest.raises(ValueError, match=reason):
        verifier.verify_bundle(
            path,
            "f" * 64 if change == "digest" else sig,
            "R2" if change == "run" else "R1",
        )
    assert list(tmp_path.iterdir()) == [path]
