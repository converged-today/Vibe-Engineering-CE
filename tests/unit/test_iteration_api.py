"""本机提案 HTTP 边界。用内存服务和合成归档，不读工程或执行 CAD、CAE。"""

import json
import sys
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import Mock, call

import pytest
from fastapi.testclient import TestClient
from vibe_engineering.api import app, iteration, server

HOST = "http://127.0.0.1:8765"
URL = "/api/iteration"
BASELINE = {"revision": "R04", "run_id": "R-base"}
MARK = '<meta name="ve-iteration" content="1">'
PAGE = "<!doctype html><head><title>CE</title></head><body></body>"


@pytest.fixture
def dist(tmp_path: Path) -> Path:
    folder = tmp_path / "dist"
    folder.mkdir()
    (folder / "index.html").write_text(PAGE, encoding="utf-8")
    return folder


@pytest.fixture
def services(monkeypatch: pytest.MonkeyPatch) -> Mock:
    mocks = Mock()
    mocks.archive.return_value.read.return_value = json.dumps(
        {"r04": BASELINE, "r05": {"revision": "R05", "run_id": "R-old"}}
    ).encode()
    monkeypatch.setattr(app, "ModalArchive", mocks.archive)
    monkeypatch.setattr(iteration, "Iterations", mocks.iterations)
    return mocks


@pytest.fixture
def api(tmp_path: Path, dist: Path, services: Mock) -> Iterator[TestClient]:
    application = app.create_app(
        tmp_path / "proposals",
        design_base=tmp_path,
        web_dist=dist,
        modal_archive=tmp_path / "archive",
    )
    with TestClient(application, base_url=HOST) as client:
        yield client


@pytest.mark.parametrize("configured", [False, True])
def test_legacy_workbench_keeps_design_disabled(
    tmp_path: Path, dist: Path, services: Mock, configured: bool
) -> None:
    workspace = tmp_path / "legacy"
    application = app.create_app(
        workspace,
        web_dist=dist,
        modal_archive=(tmp_path / "archive" if configured else None),
    )
    with TestClient(application, base_url=HOST) as client:
        for page in ("/", "/index.html"):
            assert client.get(page).text == PAGE
        for path in ("", "/model/cad", "/matching"):
            assert client.get(URL + path).status_code == 404
        assert client.post(URL + "/edit", json={}).status_code in (404, 405)
        response = client.get("/api/modal-comparison")
        assert response.status_code == (200 if configured else 404)
    services.iterations.assert_not_called()
    assert not workspace.exists()


def test_missing_baseline_cannot_enable_design(tmp_path: Path, services: Mock) -> None:
    with pytest.raises(ValueError, match="R04"):
        app.create_app(tmp_path / "proposals", design_base=tmp_path)
    services.iterations.assert_not_called()


def test_server_requires_explicit_workspace_and_archive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    launch = Mock()
    monkeypatch.setattr(server, "serve", launch)
    design = ["vibe-ce-api", "--design-base", str(tmp_path)]
    archive = ["--modal-archive", str(tmp_path / "archive")]
    workspace = ["--workspace", str(tmp_path / "proposals")]
    for options in (archive, workspace):
        monkeypatch.setattr(sys, "argv", [*design, *options])
        with pytest.raises(SystemExit) as failed:
            server.main()
        assert failed.value.code == 2
    launch.assert_not_called()
    monkeypatch.setattr(sys, "argv", [*design, *workspace, *archive])
    server.main()
    launch.assert_called_once()
    assert launch.call_args.args == (tmp_path / "proposals",)
    assert launch.call_args.kwargs["modal_archive"] == tmp_path / "archive"
    assert launch.call_args.kwargs["design_base"] == tmp_path


def test_explicit_design_registers_only_r04_baseline(
    tmp_path: Path, api: TestClient, services: Mock, dist: Path
) -> None:
    services.archive.assert_called_once_with(tmp_path / "archive")
    services.archive.return_value.read.assert_called_once_with(None)
    services.iterations.assert_called_once_with(
        tmp_path / "proposals", tmp_path, BASELINE
    )
    for page in ("/", "/index.html"):
        index = api.get(page)
        assert index.text == PAGE.replace("<head>", "<head>" + MARK)
        assert index.headers["cache-control"] == "no-store"
    assert (dist / "index.html").read_text(encoding="utf-8") == PAGE


@pytest.mark.parametrize(
    "headers",
    [
        {"Host": "external.example"},
        {"Origin": "http://127.0.0.1:9999"},
        {"Origin": "null"},
        {"Sec-Fetch-Site": "cross-site"},
    ],
)
def test_origin_checked_before_read_or_write(
    api: TestClient, services: Mock, headers: dict[str, str]
) -> None:
    for response in (
        api.get(URL, headers=headers),
        api.post(
            URL + "/edit",
            json={"id": "P0001", "version": 2, "rib_mm": 5},
            headers=headers,
        ),
    ):
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "ORIGIN"
    assert not services.iterations.return_value.method_calls


def test_different_proposals_and_missing_id_never_fall_back(
    api: TestClient, services: Mock
) -> None:
    service = services.iterations.return_value
    rows = {
        "P0001": {"id": "P0001", "version": 7},
        "P0002": {"id": "P0002", "version": 0},
    }
    service.read.side_effect = lambda key: rows[key if key is not None else "P0002"]
    assert api.get(URL).json() == rows["P0002"]
    assert api.get(URL + "?id=P0001").json() == rows["P0001"]
    assert api.get(URL + "?id=P0002").json() == rows["P0002"]
    assert api.get(URL + "?id=P0003").status_code == 409
    assert service.read.call_args_list == [
        call(None),
        call("P0001"),
        call("P0002"),
        call("P0003"),
    ]
    service.apply.assert_not_called()


@pytest.mark.parametrize(
    ("path", "method", "args"),
    [
        ("/model/cad", "model", ("cad", "P0001", 7)),
        ("/model/cae", "model", ("cae", "P0001", 7)),
        ("/matching", "matching", ("P0001", 7)),
    ],
)
def test_views_pass_exact_version_and_reject_stale_or_missing_data(
    api: TestClient, services: Mock, path: str, method: str, args: tuple[object, ...]
) -> None:
    service = services.iterations.return_value
    reader = getattr(service, method)
    data = {"proposal_id": "P0001", "version": 7, "run": "R-new"}
    reader.side_effect = [data, ValueError("stale"), OSError("private-path")]
    response = api.get(URL + path + "?id=P0001&version=7")
    assert response.status_code == 200 and response.json() == data
    assert response.headers["cache-control"] == "no-store"
    reader.assert_called_once_with(*args)
    for query in ("?id=P0001&version=6", "?id=P0002&version=7"):
        failure = api.get(URL + path + query)
        assert failure.status_code == 409 and "private-path" not in failure.text
    assert reader.call_args_list[-2:] == [
        call(*args[:-2], "P0001", 6),
        call(*args[:-2], "P0002", 7),
    ]
    services.archive.return_value.read.assert_called_once_with(None)
    service.apply.assert_not_called()


@pytest.mark.parametrize(
    "suffix",
    [
        "?id=P0001&id=P0002",
        "?workspace=other",
        "/model/cad?version=7",
        "/model/cae?id=P0001&version=7&version=8",
        "/model/cad?id=P0001&version=7&file=x",
        "/matching?id=P0001",
        "/matching?id=P0001&id=P0002&version=7",
        "/matching?id=P0001&version=7&run_id=R-old",
        "/matching?id=P0001&version=bad",
    ],
)
def test_invalid_query_does_not_reach_service(
    api: TestClient, services: Mock, suffix: str
) -> None:
    service = services.iterations.return_value
    for method in (service.read, service.model, service.matching):
        method.return_value = {"id": "P0001", "version": 7}
    assert api.get(URL + suffix).status_code == 422
    assert not service.method_calls


def test_edit_and_foreign_draft_conflict(api: TestClient, services: Mock) -> None:
    service = services.iterations.return_value
    saved = {"id": "P0001", "version": 3, "phase": "draft"}
    service.apply.side_effect = [saved, ValueError("草稿不属于该提案")]
    edit = api.post(
        URL + "/edit",
        headers={"Origin": HOST},
        json={"id": "P0001", "version": 2, "rib_mm": 5},
    )
    assert edit.status_code == 200 and edit.json() == saved
    conflict = api.post(
        URL + "/publish", json={"id": "P0002", "version": 3, "draft_id": "P0001-draft"}
    )
    assert conflict.status_code == 409
    assert service.apply.call_args_list == [
        call("edit", "P0001", 2, {"rib_mm": 5}),
        call("publish", "P0002", 3, {"draft_id": "P0001-draft"}),
    ]


def test_bad_command_requests_do_not_mutate(api: TestClient, services: Mock) -> None:
    endpoint = URL + "/edit"
    valid = {"id": "P0001", "version": 1, "rib_mm": 5}
    bodies: tuple[object, ...] = (
        [],
        {},
        {"version": 1},
        {"id": "P0001"},
        valid | {"version": True},
        valid | {"version": "1"},
    )
    for body in bodies:
        assert api.post(endpoint, json=body).status_code == 422
    for media, content in (
        ("application/json", "{"),
        ("application/problem+json", json.dumps(valid)),
    ):
        response = api.post(endpoint, content=content, headers={"content-type": media})
        assert response.status_code == 422
    assert api.post(endpoint + "?id=P0002", json=valid).status_code == 422
    services.iterations.return_value.apply.assert_not_called()
