"""Build fresh local STEP fixtures for v1-faces.cjs. No solver or running server."""

import argparse
import asyncio
import json
import os
import shutil
import sys
import tempfile
from contextlib import chdir
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from vibe_engineering.solver import step_mesh


def samples(gmsh_dir: Path, out: Path) -> None:
    step_mesh.check_gmsh(gmsh_dir)
    sys.path.insert(0, str(gmsh_dir / "Lib/site-packages"))
    import gmsh

    gmsh.initialize([], readConfigFiles=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        model = gmsh.model
        occ = model.occ
        with tempfile.TemporaryDirectory(prefix="ce-v1-faces-") as work, chdir(work):
            model.add("plate")
            box = occ.addBox(0, 0, 0, 48, 24, 5)
            holes = [
                (3, occ.addCylinder(x, y, -1, 0, 0, 7, 2.5))
                for x in (6, 18, 30, 42)
                for y in (6, 18)
            ]
            occ.cut([(3, box)], holes)
            occ.synchronize()
            gmsh.write("plate.step")
            model.add("stack")
            for z in (0, 10):
                occ.addBox(0, 0, z, 10, 10, 10)
            occ.synchronize()
            gmsh.write("stack.step")
            for name in ("plate.step", "stack.step"):
                shutil.copyfile(name, out / name)
    finally:
        gmsh.finalize()


async def connected() -> bool:
    return False


async def build(gmsh_dir: Path, out: Path) -> None:
    root = step_mesh.mesh_root(out)
    fixtures = {}
    for name, order, size in (("plate", 2, 3.5), ("stack", 1, 2.5)):
        source = (out / f"{name}.step").read_bytes()
        result = await step_mesh.create_mesh(
            root, gmsh_dir, source, size, order, 5, connected
        )
        summary, inp = step_mesh.read_mesh(root, result.mesh_id)
        topology = step_mesh.read_topology(root, result.mesh_id)
        assert summary.mesh_sha256 == sha256(inp).hexdigest()
        assert summary.topology_sha256 == sha256(topology).hexdigest()
        fixtures[name] = result.mesh_id
    (out / "fixtures.json").write_text(json.dumps(fixtures, indent=2), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    parser.add_argument("--samples-only", action="store_true")
    args = parser.parse_args()
    gmsh_path = Path(os.environ["VE_STEP_GMSH"]).resolve()
    target = args.out.resolve()
    target.mkdir(parents=True, exist_ok=False)
    samples(gmsh_path, target)
    if not args.samples_only:
        asyncio.run(build(gmsh_path, target))
    print(target)
