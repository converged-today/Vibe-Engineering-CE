"""隔离的真实会话、票据库和队列。仅合成四面体，绝不运行 Gmsh 或求解器。"""

import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

import uvicorn
from vibe_engineering.api import step_mesh as api
from vibe_engineering.api.app import create_app
from vibe_engineering.solver import model_jobs, r05, step_mesh
from vibe_engineering.solver.scheduler import LocalScheduler

ROOT = Path(__file__).resolve().parents[2]


def main() -> None:
    sys.path.insert(0, str(ROOT / "tests/unit"))
    from test_mesh_plans import Worker

    with TemporaryDirectory(prefix="ve-mesh-plans-") as temp:
        root = Path(temp).resolve()
        dist = root / "web"
        subprocess.run(
            [
                "node",
                "node_modules/vite/bin/vite.js",
                "build",
                "--outDir",
                str(dist),
                "--logLevel",
                "error",
            ],
            check=True,
            cwd=ROOT / "frontend",
            timeout=150,
        )
        workspace = root / "work"
        solver = root / "missing"
        worker = Worker()
        (root / "synthetic.step").write_text("synthetic STEP")
        scheduler = LocalScheduler(paused=True)
        with (
            patch.object(r05, "check_solver", lambda _: None),
            patch.object(api, "check_gmsh", lambda _: None),
            patch.object(step_mesh, "check_gmsh", lambda _: None),
            patch.object(step_mesh, "inspect_source", lambda _: "mm"),
            patch.object(step_mesh, "_run", worker.run),
            patch.object(
                model_jobs, "solve", side_effect=AssertionError("禁止启动求解")
            ) as solver_call,
            patch("vibe_engineering.api.app.LocalScheduler", return_value=scheduler),
            socket.socket() as sock,
        ):
            app = create_app(
                workspace,
                agent_home=root / "assistant",
                web_dist=dist,
                solver=solver,
                gmsh=root / "absent-gmsh",
            )
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
            server = uvicorn.Server(
                uvicorn.Config(app, log_level="error", host="127.0.0.1", port=port)
            )
            thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
            thread.start()
            try:
                for _ in range(100):
                    if server.started:
                        break
                    time.sleep(0.05)
                assert server.started
                subprocess.run(
                    ["node", str(ROOT / "tests/live/v1-mesh-plans.cjs")],
                    check=True,
                    cwd=ROOT,
                    env={
                        **os.environ,
                        "V1_URL": f"http://127.0.0.1:{port}/",
                        "V1_TEST_WORK": str(workspace),
                        "V1_SHOTS": "",
                        "V1_RESTART": "",
                        "V1_MESH_PLAN_SYNTHETIC": str(root / "synthetic.step"),
                    },
                    timeout=160,
                )
                assert worker.calls == [0.0, 1.0], worker.calls
                solver_call.assert_not_called()
            finally:
                server.should_exit = True
                thread.join(5)
                assert not thread.is_alive()


if __name__ == "__main__":
    main()
