"""B6 至 B8 力学接口。同源中间件、请求验证、模拟票据和独立实机链路。"""

import json
import os
from collections.abc import Iterator
from hashlib import sha256
from pathlib import Path
from unittest.mock import Mock, create_autospec, patch

import pytest
from fastapi.testclient import TestClient
from pydantic import RootModel
from vibe_engineering.api import mechanics, step_mesh
from vibe_engineering.api.app import create_app
from vibe_engineering.solver import jobs, r05
from vibe_engineering.solver.mechanics_jobs import (
    Conflict,
    Kind,
    MechanicsQueue,
    Ticket,
)
from vibe_engineering.solver.model_input import InvalidModel
from vibe_engineering.solver.step_mesh import DamagedMesh

ORIGIN = "http://127.0.0.1:8765"
SESSION = "/api/personal/session"
JSON = {"Content-Type": "application/json; charset=utf-8"}
MESH = "1" * 64
CANDIDATE = "2" * 64
V2: tuple[Kind, ...] = ("spatial", "multifriction", "joint")
V3: tuple[Kind, ...] = ("gap", "clamp", "statics")
WITH_VALIDATE = V2 + V3
KINDS: tuple[Kind, ...] = ("assembly", "friction", *WITH_VALIDATE)


def _options(kind: Kind) -> dict[str, object]:
    common: dict[str, object] = {
        "mesh_id": MESH,
        "candidate_sha256": CANDIDATE,
        "confirmed": True,
        "young_mpa": 210000,
        "poisson": 0.3,
    }
    if kind == "statics":
        return common | {
            "support_faces": [1],
            "loads": [
                {"kind": "force", "faces": [2], "force_n": [0, 0, -100]},
                {"kind": "pressure", "faces": [3], "pressure_mpa": 1},
            ],
        }
    common.update(support_face=1, load_face=12)
    if kind == "gap":
        return common | {
            "support_face": 5,
            "load_face": 9,
            "vector": [0, 0, -0.05],
            "pairs": [{"master_face": 3, "slave_face": 11, "confirmed": True}],
        }
    if kind == "clamp":
        return common | {
            "support_face": 2,
            "load_face": 8,
            "force_n": [0, 0, 200],
            "pairs": [{"master_face": 3, "slave_face": 9, "confirmed": True}],
            "connectors": [
                {
                    "mesh_id": MESH,
                    "id": "bolt_1",
                    "name": "螺栓 1",
                    "type": "bolt",
                    "enabled": True,
                    "behavior": "RBE3",
                    "boltType": "nut",
                    "head": 12,
                    "headEdge": 11,
                    "nut": 6,
                    "nutEdge": 5,
                    "diameter": 0.006,
                    "young": 205e9,
                    "poisson": 0.28,
                    "density": 7870,
                    "preload": True,
                    "force": 1000,
                    "display": {"force": {"unit": "kN", "text": "1.0"}},
                }
            ],
        }
    if kind == "assembly":
        return common | {
            "guide": "two-point",
            "force_n": 1000,
            "pairs": [{"master_face": 2, "slave_face": 5, "confirmed": True}],
        }
    if kind == "spatial":
        return common | {
            "mode": "displacement",
            "vector": [0.0001, 0.0002, -0.001],
            "pairs": [{"master_face": 6, "slave_face": 7, "confirmed": True}],
        }
    if kind == "joint":
        return common | {
            "load_face": 14,
            "force_n": [0, 0, 100],
            "connectors": [
                {
                    "id": "pin_1",
                    "name": "销连接 1",
                    "mesh_id": MESH,
                    "type": "pin",
                    "enabled": True,
                    "behavior": "RBE2",
                    "interaction": "body",
                    "rotation": "spring",
                    "torsion": 80,
                    "axial": "spring",
                    "stiffness": 1e7,
                    "faces": [7, 15],
                    "display": {"stiffness": {"unit": "N/mm", "text": "10000"}},
                }
            ],
        }
    if kind == "multifriction":
        return common | {
            "load_face": 18,
            "friction": True,
            "compression_mm": 0.001,
            "tangential_mm": 0.002,
            "pairs": [
                {
                    "master_face": m,
                    "slave_face": s,
                    "confirmed": True,
                    "use_friction": True,
                    "mu": mu,
                    "t_penalty_n_mm3": 1e5,
                }
                for m, s, mu in [(6, 11, 0.1), (12, 17, 0.6)]
            ],
        }
    return common | {
        "master_face": 6,
        "slave_face": 11,
        "friction": True,
        "use_friction": True,
        "mu": 0.1,
        "t_penalty_n_mm3": 100000,
        "compression_mm": 0.001,
        "tangential_mm": 0.002,
    }


def _client(path: Path, gmsh: bool = True, solver: bool = True) -> TestClient:
    with patch.object(step_mesh, "check_gmsh"), patch.object(r05, "check_solver"):
        app = create_app(
            path,
            # 禁止已构建的前端静态站点代答未启用的 POST 路由。
            web_dist=path.parent / "absent-web-dist",
            gmsh=path.parent / "gmsh" if gmsh else None,
            solver=path.parent / "ccx.exe" if solver else None,
        )
    return TestClient(app, base_url=ORIGIN)


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    with _client(tmp_path / "测试工作区") as http:
        yield http


@pytest.mark.parametrize(
    ("gmsh", "solver"), [(False, False), (True, False), (False, True), (True, True)]
)
def test_capability_matches_registered_routes(
    tmp_path: Path, gmsh: bool, solver: bool
) -> None:
    with _client(tmp_path / "工作区", gmsh, solver) as http:
        headers = http.get(SESSION).headers
        enabled = gmsh and solver
        assert headers["x-ve-mechanics"] == str(int(enabled))
        assert headers["x-ve-mechanics-v2"] == str(int(enabled))
        assert headers["x-ve-mechanics-v3"] == str(int(enabled))
        assert headers["x-ve-mechanics-v4"] == str(int(enabled))
        assert headers["x-ve-mesh"] == str(int(gmsh))
        assert headers["x-ve-models"] == str(int(solver))
        assert "x-ve-deck" not in headers
        for kind in KINDS:
            url = f"/api/personal/{kind}"
            jobs = http.get(url + "/jobs")
            assert jobs.status_code == (200 if enabled else 404)
            if enabled:
                assert jobs.json() == {"jobs": []}
            assert http.post(url + "/candidates", json={}).status_code == (
                422 if enabled else 404
            )
            assert http.get(url + "/validate").status_code == (
                405 if enabled and kind in WITH_VALIDATE else 404
            )
            assert http.post(url + "/jobs/demo/field").status_code == (
                405 if enabled and kind == "statics" else 404
            )


def test_routes_use_only_the_bound_queue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "工作区"
    queues: dict[Kind, Mock] = {
        k: create_autospec(MechanicsQueue(root, tmp_path / "ccx.exe", k), spec_set=True)
        for k in KINDS
    }

    def bind(workspace: Path, solver: Path, kind: Kind) -> Mock:
        assert workspace == root.resolve() and solver == tmp_path / "ccx.exe"
        return queues[kind]

    monkeypatch.setattr(mechanics, "MechanicsQueue", bind)
    with _client(root) as http:
        key = http.get(SESSION).headers["x-ve-workspace"]
        http.headers.update({"X-VE-Workspace": key, "Origin": ORIGIN})
        for i, kind in enumerate(KINDS):
            q = queues[kind]
            url = f"/api/personal/{kind}"
            candidate: dict[str, object] = {
                "mesh_id": MESH,
                "candidate_sha256": CANDIDATE,
            }
            model_id = kind + "-" + "3" * 64
            options = _options(kind)
            model: dict[str, object] = candidate | {
                "model_id": model_id,
                "settings": options,
            }
            q.detect.return_value = RootModel[dict[str, object]](candidate)
            q.validate.return_value = options
            q.freeze.return_value = q.model.return_value = RootModel[dict[str, object]](
                model
            )
            ticket = Ticket(
                version=1,
                kind=kind,
                job_id="job-" + str(i) * 32,
                ticket_id="ticket-" + "4" * 32,
                previous_job_id=None,
                model_id=model_id,
                model=model,
                mesh_id=MESH,
                input_sha256="5" * 64,
                candidate_sha256=CANDIDATE,
                request_id="demo.1:run-3",
            )
            q.submit.return_value = ticket
            details = (
                {"pairs": [{"contact_force_n": 20.0}]}
                if kind in {"assembly", "spatial"}
                else {"connectors": [{"id": "pin_1", "axial_force_n": 100.0}]}
                if kind == "joint"
                else {"state": "slip", "history": [{"shear_force_n": 2.0}]}
            )
            completed = ticket.model_copy(
                update={
                    "status": "completed",
                    "run_id": "run-" + "6" * 32,
                    "results": {"balance_error": 0.0001, **details},
                }
            )
            q.read.return_value = [completed]
            log = {
                "job_id": ticket.job_id,
                "run_id": completed.run_id,
                "text": "模拟日志",
            }
            q.log.return_value = log
            frozen = url + "/models/" + model_id
            job = url + "/jobs/" + ticket.job_id
            assert (
                http.post(url + "/candidates", json={"mesh_id": MESH}).json()
                == candidate
            )
            reviewed = http.post(url + "/validate", json=options)
            if kind in WITH_VALIDATE:
                assert reviewed.status_code == 200 and reviewed.json() == options
                q.validate.assert_called_once_with(options)
            else:
                assert reviewed.status_code == 404
                q.validate.assert_not_called()
            q.freeze.assert_not_called()
            assert http.post(url + "/preflight", json=options).json() == model
            assert http.get(frozen).json() == model
            q.submit.assert_not_called()
            sent = http.post(frozen + "/jobs", json={"request_id": ticket.request_id})
            assert sent.status_code == 200 and sent.json() == ticket.model_dump(
                mode="json"
            )
            assert (
                sent.headers["x-ve-workspace"] == key
                and sent.headers["cache-control"] == "no-store"
            )
            done = completed.model_dump(mode="json")
            assert http.get(url + "/jobs").json() == {"jobs": [done]}
            assert http.get(job).json() == done
            assert http.get(job + "/log").json() == log
            field = {
                "job_id": ticket.job_id,
                "run_id": completed.run_id,
                "model_id": model_id,
                "mesh_id": MESH,
                "input_sha256": ticket.input_sha256,
                "frd_sha256": "a" * 64,
                "field": {"frd_sha256": "a" * 64, "points": [[1, 0, 0, 0]]},
            }
            q.field.return_value = field
            result = http.get(job + "/field")
            if kind == "statics":
                assert result.status_code == 200 and result.json() == field
                assert result.headers["cache-control"] == "no-store"
                assert result.headers["x-ve-workspace"] == key
                q.field.assert_called_once_with(ticket.job_id)
            else:
                assert result.status_code == 404
                q.field.assert_not_called()
            q.detect.assert_called_once_with(MESH)
            q.freeze.assert_called_once_with(options)
            q.model.assert_called_once_with(model_id)
            admission = q.submit.call_args.kwargs["admission"]
            q.submit.assert_called_once_with(
                model_id, ticket.request_id, admission=admission
            )
            with admission as granted:
                assert granted is None
            assert [item.args for item in q.read.call_args_list] == [
                (),
                (ticket.job_id,),
            ]
            q.log.assert_called_once_with(ticket.job_id)


def test_workspace_switch_and_origin_precede_dispatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    submit = Mock(side_effect=AssertionError("未授权请求不应进入队列"))
    monkeypatch.setattr(MechanicsQueue, "submit", submit)
    with _client(tmp_path / "甲") as old, _client(tmp_path / "乙") as new:
        prior = old.get(SESSION).headers["x-ve-workspace"]
        key = new.get(SESSION).headers["x-ve-workspace"]
        assert len(key) == 64 and prior != key
        for kind in KINDS:
            url = f"/api/personal/{kind}"
            target = f"{url}/models/{kind}-" + "a" * 64 + "/jobs"
            stale = {"X-VE-Workspace": prior}
            assert new.get(url + "/jobs", headers=stale).status_code == 409
            if kind in WITH_VALIDATE:
                assert (
                    new.post(
                        url + "/validate", json=_options(kind), headers=stale
                    ).status_code
                    == 409
                )
            data = {"request_id": "test"}
            assert new.post(target, json=data, headers=stale).status_code == 409
            for headers in (
                {"Origin": "http://localhost:8765"},
                {"Sec-Fetch-Site": "cross-site"},
                {"Host": "outside.invalid"},
            ):
                assert new.post(target, json=data, headers=headers).status_code == 403
            assert (
                new.get(url + "/jobs", headers={"X-VE-Workspace": key}).headers[
                    "x-ve-workspace"
                ]
                == key
            )
    submit.assert_not_called()


@pytest.mark.parametrize("kind", KINDS)
def test_payload_validation_before_mesh_access(client: TestClient, kind: Kind) -> None:
    url = f"/api/personal/{kind}"
    key = client.get(SESSION).headers["x-ve-workspace"]
    args = _options(kind)
    # 完整合法的参数应到达网格查找，空工作区中没有该网格。
    assert client.post(url + "/preflight", json=args).status_code == 404
    if kind in WITH_VALIDATE:
        assert client.post(url + "/validate", json=args).status_code == 404
    other = _options("friction" if kind == "assembly" else "assembly")
    assert client.post(url + "/preflight", json=other).status_code == 422
    assert client.get(url + "/preflight").status_code == 405
    assert client.post(url + "/jobs", json={"request_id": "once"}).status_code == 405
    duplicate = ('{"mesh_id":"' + MESH + '","mesh_id":"' + MESH + '"}').encode()
    assert (
        client.post(url + "/candidates", content=duplicate, headers=JSON).status_code
        == 422
    )
    assert (
        client.post(
            url + "/candidates",
            content=('{"mesh_id":"' + MESH + '"}').encode().ljust(65536),
            headers=JSON,
        ).status_code
        == 404
    )
    assert (
        client.post(
            url + "/models/missing/jobs",
            content=b'{"request_id":"valid"}'.ljust(4096),
            headers=JSON,
        ).status_code
        == 404
    )
    for data in (
        {"mesh_id": "../source"},
        {"mesh_id": "A" * 64},
        {"mesh_id": MESH, "path": "local.step"},
    ):
        assert client.post(url + "/candidates", json=data).status_code == 422
    if kind in ("joint", "clamp"):
        wrong: dict[str, object] = {"connectors": [{"type": "invalid"}]}
        expected = "连接器"
    elif kind in ("spatial", "gap"):
        wrong = {"vector": [1, 2]}
        expected = "XYZ"
    elif kind == "statics":
        wrong = {"loads": [{"kind": "force", "force_n": [1, 2], "faces": [2]}]}
        expected = "载荷"
    elif kind == "multifriction":
        wrong = {
            "pairs": [
                {
                    "master_face": m,
                    "slave_face": s,
                    "confirmed": True,
                    "use_friction": True,
                    "mu": mu,
                    "t_penalty_n_mm3": 1e5,
                }
                for m, s, mu in [(6, 11, 0.1), (12, 17, -1)]
            ]
        }
        expected = "第 2 对"
    elif kind == "assembly":
        wrong = {"pairs": [{"master_face": 2, "slave_face": 5, "confirmed": "true"}]}
        expected = "第 1 对"
    else:
        wrong = {"mu": -1}
        expected = "摩擦系数"
    for change in (
        wrong,
        {"confirmed": 1},
        {"confirmed": False},
        {"candidate_sha256": "bad"},
        {"solver": "ccx.exe"},
        {"input_path": "model.inp"},
        {"command": "ignored"},
    ):
        for endpoint in (
            ["/validate", "/preflight"] if kind in WITH_VALIDATE else ["/preflight"]
        ):
            error = client.post(url + endpoint, json=args | change)
            assert error.status_code == 422
            assert (
                error.headers["x-ve-workspace"] == key and "ignored" not in error.text
            )
            if change == wrong:
                assert expected in error.json()["detail"]
    assert client.get(url + "/models/missing").status_code == 404
    assert client.get(url + "/jobs/missing").status_code == 404
    assert client.get(url + "/jobs/missing/log").status_code == 404
    assert client.get(url + "/jobs").json() == {"jobs": []}


@pytest.mark.parametrize("kind", ("spatial", "multifriction", "gap", "clamp"))
def test_each_pair_requires_confirmation(client: TestClient, kind: Kind) -> None:
    # 不存在网格时仍需先拒绝未逐对确认的操作，明确指出对应项。
    options = _options(kind)
    pairs = options["pairs"]
    assert isinstance(pairs, list)
    if kind in ("gap", "clamp"):
        pairs.append({"master_face": 20, "slave_face": 21, "confirmed": True})
    pairs[-1]["confirmed"] = False
    for route in ("validate", "preflight"):
        r = client.post(f"/api/personal/{kind}/{route}", json=options)
        assert r.status_code == 422 and f"第 {len(pairs)} 对" in r.json()["detail"]


def test_clamp_preserves_preload_units_and_disabled_connectors(
    client: TestClient, tmp_path: Path
) -> None:
    options = _options("clamp")
    connectors = options["connectors"]
    assert isinstance(connectors, list)
    bolt = connectors[0]
    rows = [bolt] + [
        bolt | {"enabled": False, "name": f"停用 {i}", "id": f"c{i}"}
        for i in range(200)
    ]
    settings = options | {"connectors": rows}
    content = json.dumps(settings).encode()
    assert 65536 < len(content) <= 1024**2
    q = MechanicsQueue(tmp_path, tmp_path / "ccx.exe", "clamp")
    assert q._conditions(settings).model_dump(mode="json") == settings
    for route in ("validate", "preflight"):
        url = f"/api/personal/clamp/{route}"
        assert client.post(url, content=content, headers=JSON).status_code == 404
        for change in (
            {"mesh_id": "7" * 64},
            {"preload": False},
            {"preload": 1},
            {"force": 0},
            {"force": 500},
            {"display": {"force": {"unit": "kN", "text": "1000"}}},
            {"thread": None},
        ):
            wrong = options | {"connectors": [bolt | change]}
            assert client.post(url, json=wrong).status_code == 422


def test_static_field_is_scoped_and_rejects_invalid_requests(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    job_id = "job-" + "a" * 32
    url = "/api/personal/statics/jobs/" + job_id + "/field"
    assert client.get(url).status_code == 404
    assert client.get(url.replace(job_id, "mod.frd")).status_code == 404
    field = Mock(side_effect=Conflict("本次静力场校验失败。"))
    monkeypatch.setattr(MechanicsQueue, "field", field)
    assert client.get(url, headers={"X-VE-Workspace": "stale"}).status_code == 409
    assert (
        client.get(url, headers={"Origin": "http://outside.invalid"}).status_code == 403
    )
    assert client.get(url + "?run_id=other").status_code == 422
    assert client.get(url + "?path=other.frd").status_code == 422
    assert client.post(url, json={"file": "other.frd"}).status_code == 405
    field.assert_not_called()
    response = client.get(url)
    assert response.status_code == 409 and "校验失败" in response.json()["detail"]
    field.assert_called_once_with(job_id)


@pytest.mark.parametrize(
    ("kind", "sample", "size", "order"),
    [
        ("gap", "gap-cylinder", 1.5, 1),
        ("clamp", "clamp-flanges", 3.0, 1),
        ("statics", "statics-beam", 5.0, 2),
    ],
)
def test_v3_real_job_round_trip(
    tmp_path: Path, kind: Kind, sample: str, size: float, order: int
) -> None:
    gmsh, ccx = os.getenv("VE_STEP_GMSH"), os.getenv("VE_V1_CCX")
    if not gmsh or not ccx:
        pytest.skip("设置 VE_STEP_GMSH 与 VE_V1_CCX 以验证原生票据和结果场。")
    source = Path(__file__).parents[2] / f"examples/personal-v1/{sample}.step"
    app = create_app(tmp_path, gmsh=Path(gmsh), solver=Path(ccx))
    url = f"/api/personal/{kind}"
    with TestClient(app, base_url=ORIGIN) as http:
        http.headers["X-VE-Workspace"] = http.get(SESSION).headers["x-ve-workspace"]
        mesh = http.post(
            "/api/personal/step-mesh",
            params={"size_mm": size, "order": order},
            content=source.read_bytes(),
        )
        assert mesh.status_code == 200, mesh.text
        mid = mesh.json()["mesh_id"]
        detected = http.post(url + "/candidates", json={"mesh_id": mid})
        assert detected.status_code == 200, detected.text
        settings = _options(kind) | {
            "mesh_id": mid,
            "candidate_sha256": detected.json()["candidate_sha256"],
        }
        if kind == "clamp":
            connectors = settings["connectors"]
            assert isinstance(connectors, list)
            connectors[0]["mesh_id"] = mid
            connectors.append(
                connectors[0] | {"enabled": False, "name": "停用副本", "id": "off"}
            )
        elif kind == "statics":
            settings.update(
                young_mpa=200000,
                loads=[{"kind": "force", "faces": [2], "force_n": [0, 0, -10]}],
            )
        review = http.post(url + "/validate", json=settings)
        assert review.status_code == 200 and review.json() == settings, review.text
        assert not (tmp_path / f"{kind}-jobs").exists()
        model = http.post(url + "/preflight", json=settings)
        assert model.status_code == 200 and model.json()["settings"] == settings, (
            model.text
        )
        submit = url + "/models/" + model.json()["model_id"] + "/jobs"
        request = {"request_id": "review.1"}
        ticket = http.post(submit, json=request)
        assert ticket.status_code == 200, ticket.text
        jobs._worker.submit(lambda: None).result(timeout=120)
        job = url + "/jobs/" + ticket.json()["job_id"]
        done = http.get(job).json()
        assert done["status"] == "completed" and done["model"] == model.json()
        assert http.post(submit, json=request).json() == done
        results = done["results"]
        if kind == "clamp":
            assert results["preload"]["connectors"][0][
                "axial_force_n"
            ] == pytest.approx(1000, rel=0.001)
        elif kind == "gap":
            assert results["pairs"][0]["closed"] and results["history"]
        else:
            field = http.get(job + "/field").json()
            for key in ("job_id", "run_id", "model_id", "mesh_id", "input_sha256"):
                assert field[key] == done[key]
            frd = tmp_path / "statics-jobs" / done["job_id"] / "run" / "mod.frd"
            assert (
                sha256(frd.read_bytes()).hexdigest()
                == done["outputs_sha256"]["mod.frd"]
                == results["frd_sha256"]
                == field["frd_sha256"]
                == field["field"]["frd_sha256"]
            )
            assert max(field["field"]["mises_mpa"]) == results["max_mises_mpa"]
            frd.write_bytes(b"damaged")
            assert http.get(job + "/field").status_code == 409


def test_joint_validates_hidden_fields_mesh_and_units(client: TestClient) -> None:
    options = _options("joint")
    connectors = options["connectors"]
    assert isinstance(connectors, list)
    pin = connectors[0]
    for change in (
        {"mesh_id": "7" * 64},
        {"rotation": "rigid"},  # 不允许保留失效的扭转刚度
        {"display": {"stiffness": {"unit": "N/mm", "text": "12"}}},
        {"type": "bolt", "extra": "not-allowed"},
    ):
        for route in ("validate", "preflight"):
            r = client.post(
                f"/api/personal/joint/{route}",
                json=options | {"connectors": [pin | change]},
            )
            assert r.status_code == 422
    # 接地销必须能保留显式空支承，含停用对象的完整版本可超过 64 KiB。
    ground = pin | {"interaction": "ground", "faces": [7]}
    rows = [ground] + [
        pin | {"id": f"p{i}", "name": f"停用 {i}", "enabled": False} for i in range(220)
    ]
    content = json.dumps(options | {"support_face": None, "connectors": rows}).encode()
    assert 65536 < len(content) <= 1024**2
    for route in ("validate", "preflight"):
        r = client.post(f"/api/personal/joint/{route}", content=content, headers=JSON)
        assert r.status_code == 404


@pytest.mark.parametrize("kind", KINDS)
def test_raw_bodies_and_query_rejected_before_dispatch(
    client: TestClient, kind: Kind, monkeypatch: pytest.MonkeyPatch
) -> None:
    blocked = Mock(side_effect=AssertionError("无效参数进入队列"))
    for method in ("detect", "validate", "freeze", "submit", "read", "log", "model"):
        monkeypatch.setattr(MechanicsQueue, method, blocked)
    base = f"/api/personal/{kind}"
    model = f"{base}/models/{kind}-" + "a" * 64
    submit = model + "/jobs"
    limit_settings = 1024**2 if kind in ("joint", "clamp", "statics") else 65536
    endpoints = [
        (base + "/preflight", limit_settings),
        (base + "/candidates", 65536),
        (submit, 4096),
    ]
    if kind in WITH_VALIDATE:
        endpoints.append((base + "/validate", limit_settings))
    for endpoint, limit in endpoints:
        assert (
            client.post(
                endpoint, content=b"{}", headers={"Content-Type": "text/plain"}
            ).status_code
            == 422
        )
        assert (
            client.post(endpoint, content=b" " * (limit + 1), headers=JSON).status_code
            == 413
        )
        assert client.post(endpoint + "?file=extra", json={}).status_code == 422
        for raw in (b"\xff", b"[]", b"{", b'{"request_id":"a","request_id":"b"}'):
            assert client.post(endpoint, content=raw, headers=JSON).status_code == 422
    for raw in (
        b'{"pairs":[{"confirmed":true,"confirmed":false}]}',
        b'{"mesh_id":42,"mesh_id":42}',
    ):
        assert (
            client.post(base + "/preflight", content=raw, headers=JSON).status_code
            == 422
        )
    for body in (
        {"request_id": 1},
        {"request_id": "x/y"},
        {"request_id": "x" * 129},
        {"request_id": "run", "solver": "other"},
    ):
        assert client.post(submit, json=body).status_code == 422
    for path in (
        model,
        base + "/jobs",
        base + "/jobs/missing",
        base + "/jobs/missing/log",
    ):
        assert client.get(path + "?extra=true").status_code == 422
    blocked.assert_not_called()


@pytest.mark.parametrize(
    ("exception", "status"),
    [
        (InvalidModel("请重新确认目标面。"), 422),
        (LookupError("sensitive"), 404),
        (Conflict("冻结记录已改变。"), 409),
        (DamagedMesh("sensitive"), 409),
        (ValueError("sensitive"), 409),
        (OSError("sensitive"), 503),
    ],
)
def test_errors_keep_diagnostics_local(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    exception: Exception,
    status: int,
) -> None:
    monkeypatch.setattr(MechanicsQueue, "detect", Mock(side_effect=exception))
    for kind in KINDS:
        response = client.post(
            f"/api/personal/{kind}/candidates", json={"mesh_id": MESH}
        )
        assert response.status_code == status and "sensitive" not in response.text
        if isinstance(exception, (InvalidModel, Conflict)):
            assert response.json()["detail"] == str(exception)
