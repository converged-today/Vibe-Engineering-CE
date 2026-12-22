"""隔离的真实会话、票据库和队列。仅用合成进程回放失败，绝不运行求解器。"""

import os
import socket
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

import uvicorn
from vibe_engineering.api.app import create_app
from vibe_engineering.solver import model_jobs, r05
from vibe_engineering.solver.model_input import Deck
from vibe_engineering.solver.scheduler import LocalScheduler

ROOT = Path(__file__).resolve().parents[2]


def main() -> None:
    with TemporaryDirectory(prefix="ve-model-batches-") as temp:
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
        launches = []

        def failure(
            exe: Path, folder: Path, deck: Deck, started: Callable[[int], None]
        ) -> int:
            assert (
                exe == solver
                and not solver.exists()
                and folder.parent == workspace / "model-jobs"
            )
            run = folder / "run"
            run.mkdir()
            (run / "mod.inp").write_bytes(deck.normalized)
            started(123)
            launches.append(folder.name)
            (run / "ccx.log").write_bytes(b"*ERROR: synthetic process failed\n")
            return 17

        scheduler = LocalScheduler(paused=True)
        with (
            patch.object(r05, "check_solver", lambda _: None),
            patch.object(model_jobs, "solve", failure),
            patch("vibe_engineering.api.app.LocalScheduler", return_value=scheduler),
            socket.socket() as sock,
        ):
            app = create_app(
                workspace, agent_home=root / "assistant", web_dist=dist, solver=solver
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
                    ["node", str(ROOT / "tests/live/v1-model-batches.cjs")],
                    check=True,
                    cwd=ROOT,
                    env={
                        **os.environ,
                        "V1_URL": f"http://127.0.0.1:{port}/",
                        "V1_TEST_WORK": str(workspace),
                        "V1_SHOTS": "",
                        "V1_RESTART": "",
                        "V1_BATCH_SYNTHETIC": "1",
                    },
                    timeout=160,
                )
                assert len(launches) == 1 and scheduler.state().paused
            finally:
                server.should_exit = True
                thread.join(5)
                assert not thread.is_alive()


if __name__ == "__main__":
    main()
