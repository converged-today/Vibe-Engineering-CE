"""四孔固定工况复用当前发布件的实体网格，独立冻结约束与提交物。"""

from hashlib import sha256
from pathlib import Path

from .solver import Record, Solver, _record, _reference, _stage

HOLES = ["H01", "H03", "H05", "H07"]


class FourSolver(Solver):
    @_stage("audit")
    def _audit(self, review: Path, sha: str) -> tuple[Record, Record]:
        audit = _record(self._call("m4_input.py", *_reference(review, sha)))
        raw = (review / "review.json").read_bytes()
        doc = _record(raw)
        if not (
            sha256(raw).hexdigest() == audit["review_sha256"] == sha
            and doc["condition"] == "four"
            and doc["revision"] == "R05"
            and sorted(audit["constraints"]) == sorted(doc["mesh"]["holes"]) == HOLES
            and audit["source_sha256"] == doc["source_sha256"]
        ):
            raise ValueError("四孔工况与本次输入不符")
        return doc, audit

    @_stage("prepare")
    def reuse(self, eight: Path, out: Path, expected: Record) -> Record:
        out = self._output(out, "prepare")
        source = eight / "source"
        out.mkdir(parents=True, exist_ok=False)
        review = out / "review"
        pending = _record(
            self._call(
                "m0_modal.py",
                "prepare",
                "--condition",
                "four",
                "--revision",
                "R05",
                "--geometry",
                source / "geometry.json",
                "--step",
                source / "R05.step",
                "--mesh",
                source / "mesh.json",
                "--out",
                review,
            )
        )
        if pending["state"] != "pending_review":
            raise ValueError("四孔预检未形成独立复核包")
        doc, audit = self._audit(review, pending["sha256"])
        hashes = doc["source_sha256"]
        if not (
            hashes["R05.step"] == expected["step_sha256"]
            and hashes["geometry.json"] == expected["geometry_sha256"]
            and hashes["mesh.json"] == expected["mesh_sha256"]
            and hashes["R05.inp"] != expected["inp_sha256"]
            and pending["sha256"] != expected["sha256"]
        ):
            raise ValueError("未绑定同一 R05 的几何、网格或四孔输入")
        return self._summary(out, pending, doc, audit)

    def pair(self, eight: Path, four: Path, sources: Record) -> Record:
        a, b = sources["eight"], sources["four"]
        result = _record(
            self._call(
                "m4_pair.py",
                "--eight",
                eight,
                "--four",
                four,
                "--run8",
                a["run_id"],
                "--run4",
                b["run_id"],
                "--sha8",
                a["review_sha256"],
                "--sha4",
                b["review_sha256"],
            )
        )
        if (
            result["run8"] != a["run_id"]
            or result["run4"] != b["run_id"]
            or len(result["pairs"]) != 6
            or len(result["mac_matrix"]) != 6
        ):
            raise ValueError("工况对照与两次运行不符")
        return result
