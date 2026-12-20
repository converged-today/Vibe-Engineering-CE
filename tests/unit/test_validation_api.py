"""校验真实路由与本机同源中间件。归档、提案和验证服务全部使用内存替身。"""

import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import Mock, call

import pytest
from fastapi.testclient import TestClient
from vibe_engineering.api import app, iteration, validation
from vibe_engineering.flow.validation import Validation

HOST = "http://127.0.0.1:8765"
ROOT = "/api/iteration/validation"
QUERY = "?id=P0007&version=12"
BINDING = {"id": "P0007", "version": 12, "release_id": "r-fixture"}
POLICY = {"limit_hz": 520, "four_required": True}
BODY = BINDING | POLICY
ASSETS = ("eight", "four", "pairing")
PRIVATE = r"E:\private-fixture\validation.json SECRET Traceback"


@pytest.fixture
def services(monkeypatch: pytest.MonkeyPatch) -> Mock:
    services = Mock()
    services.archive.return_value.read.return_value = b'{"r04":{"revision":"R04"}}'
    services.validation.return_value = Mock(spec=Validation)
    monkeypatch.setattr(app, "ModalArchive", services.archive)
    monkeypatch.setattr(iteration, "Iterations", services.iterations)
    monkeypatch.setattr(validation, "Validation", services.validation)
    return services


@pytest.fixture
def api(tmp_path: Path, services: Mock) -> Iterator[TestClient]:
    workspace = tmp_path / "unused"
    application = app.create_app(
        workspace,
        design_base=tmp_path,
        modal_archive=tmp_path / "archive",
        web_dist=tmp_path / "no-frontend",
    )
    with TestClient(application, base_url=HOST) as client:
        yield client
    assert not workspace.exists()
    assert not services.iterations.return_value.method_calls
    services.archive.return_value.read.assert_called_once_with(None)


@pytest.mark.parametrize("archive", [False, True])
def test_no_validation_routes_without_design_mode(
    tmp_path: Path, services: Mock, archive: bool
) -> None:
    workspace = tmp_path / "disabled"
    application = app.create_app(
        workspace,
        modal_archive=tmp_path / "archive" if archive else None,
        web_dist=tmp_path / "no-frontend",
    )
    with TestClient(application, base_url=HOST) as client:
        assert client.get(ROOT + "?id=P0007").status_code == 404
        for name in ASSETS:
            assert client.get(f"{ROOT}/{name}{QUERY}").status_code == 404
        assert client.post(ROOT + "/policy", json=BODY).status_code == 404
    services.iterations.assert_not_called()
    services.validation.assert_not_called()
    assert not workspace.exists()


def test_state_and_assets_use_only_requested_proposal_and_version(
    api: TestClient, services: Mock
) -> None:
    service = services.validation.return_value
    service.read.return_value = {"id": "P0007", "version": 12}
    response = api.get(ROOT + "?id=P0007", headers={"Origin": HOST})
    assert response.status_code == 200 and response.json() == service.read.return_value
    assert response.headers["cache-control"] == "no-store"
    for name in ASSETS:
        data = {"name": name, "source": f"synthetic-{name}"}
        service.asset.return_value = data
        response = api.get(f"{ROOT}/{name}{QUERY}", headers={"Origin": HOST})
        assert response.status_code == 200 and response.json() == data
        assert response.headers["cache-control"] == "no-store"
    assert service.method_calls == [
        call.read("P0007"),
        *(call.asset("P0007", 12, name) for name in ASSETS),
    ]
    assert (
        services.validation.call_args_list
        == [call(services.iterations.return_value)] * 4
    )


def test_action_forwards_binding_separately_and_rejects_stale_release(
    api: TestClient, services: Mock
) -> None:
    service = services.validation.return_value
    updated = {"id": "P0007", "version": 13}
    service.apply.side_effect = [updated, ValueError("验证记录或发布件已更新")]
    response = api.post(
        ROOT + "/policy",
        content=json.dumps(BODY),
        headers={"Origin": HOST, "Content-Type": "application/json; charset=utf-8"},
    )
    assert response.status_code == 200 and response.json() == updated
    assert response.headers["cache-control"] == "no-store"
    stale = api.post(ROOT + "/policy", json=BODY | {"release_id": "r-old"})
    assert stale.status_code == 409
    assert service.method_calls == [
        call.apply("P0007", 12, "r-fixture", "policy", POLICY),
        call.apply("P0007", 12, "r-old", "policy", POLICY),
    ]


@pytest.mark.parametrize(
    "headers",
    [
        {"Host": "external.invalid"},
        {"Origin": "http://127.0.0.1:8766"},
        {"Origin": "https://127.0.0.1:8765"},
        {"Origin": "http://localhost:8765"},
        {"Origin": "null"},
        {"Sec-Fetch-Site": "cross-site"},
    ],
)
def test_cross_origin_rejected_before_dispatch(
    api: TestClient, services: Mock, headers: dict[str, str]
) -> None:
    for response in (
        api.get(ROOT + "?id=P0007", headers=headers),
        api.get(ROOT + "/four" + QUERY, headers=headers),
        api.post(ROOT + "/policy", json=BODY, headers=headers),
    ):
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "ORIGIN"
    services.validation.assert_not_called()


@pytest.mark.parametrize(
    "suffix",
    [
        "",
        "?id=P0007&id=P0007",
        "?id=P0007&id=P0008",
        "?id=P0007&version=12",
        "/eight?version=12",
        "/four?id=P0007",
        "/pairing?id=P0007&version=bad",
        "/four?id=P0007&id=P0008&version=12",
        "/pairing?id=P0007&version=12&version=12",
        "/eight?id=P0007&version=12&version=13",
        "/eight?id=P0007&version=12&run_id=Rold",
        "/four?id=P0007&version=12&path=other",
    ],
)
def test_missing_repeated_and_extra_query_arguments_never_fall_back(
    api: TestClient, services: Mock, suffix: str
) -> None:
    assert api.get(ROOT + suffix).status_code == 422
    services.validation.assert_not_called()


def test_unknown_assets_and_wrong_methods_are_not_actions(
    api: TestClient, services: Mock
) -> None:
    for name in ("policy", "Four", "latest"):
        assert api.get(f"{ROOT}/{name}{QUERY}").status_code == 404
    assert api.put(ROOT + "/policy", json=BODY).status_code == 405
    assert api.delete(ROOT + "/four" + QUERY).status_code == 405
    services.validation.assert_not_called()


@pytest.mark.parametrize("key", ["id", "version", "release_id"])
def test_action_requires_one_complete_binding_in_body(
    api: TestClient, services: Mock, key: str
) -> None:
    endpoint = ROOT + "/policy"
    partial = {k: v for k, v in BODY.items() if k != key}
    assert api.post(endpoint, json=partial).status_code == 422
    for body in (partial, BODY):
        assert api.post(f"{endpoint}?{key}=other", json=body).status_code == 422
    invalid: tuple[object, ...] = (None, True, [], {}, "12" if key == "version" else 12)
    for value in invalid:
        assert api.post(endpoint, json=BODY | {key: value}).status_code == 422
    services.validation.assert_not_called()


@pytest.mark.parametrize(
    "media,content",
    [
        ("application/json", "{"),
        ("application/json", "[]"),
        ("application/json", "null"),
        ("application/json", json.dumps(BODY | {"version": 12.0})),
        ("application/problem+json", json.dumps(BODY)),
        ("text/plain", json.dumps(BODY)),
        (
            "application/x-www-form-urlencoded",
            "id=P0007&version=12&release_id=r-fixture",
        ),
    ],
)
def test_wrong_request_type_does_not_reach_validation(
    api: TestClient, services: Mock, media: str, content: str
) -> None:
    response = api.post(
        ROOT + "/policy", content=content, headers={"Content-Type": media}
    )
    assert response.status_code == 422
    services.validation.assert_not_called()


@pytest.mark.parametrize("field", ["id", "version", "release_id", "limit_hz"])
def test_action_rejects_duplicate_json_members(
    api: TestClient, services: Mock, field: str
) -> None:
    # 直接传 JSON 字节，避免 Python 字典在请求发出前合并重复字段。
    content = json.dumps({field: "conflict"})[:-1] + "," + json.dumps(BODY)[1:]
    services.validation.return_value.apply.return_value = {"version": 13}
    response = api.post(
        ROOT + "/policy", content=content, headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 422
    services.validation.assert_not_called()


@pytest.mark.parametrize(
    "failure",
    [
        OSError,
        KeyError,
        sqlite3.DatabaseError,
        RuntimeError,
        TypeError,
        ValueError,
    ],
)
def test_corrupt_records_do_not_expose_internal_details_or_retry(
    api: TestClient, services: Mock, failure: type[Exception]
) -> None:
    service = services.validation.return_value
    for method in (service.read, service.asset, service.apply):
        method.side_effect = failure(PRIVATE)
    for response in (
        api.get(ROOT + "?id=P0007"),
        *(api.get(f"{ROOT}/{name}{QUERY}") for name in ASSETS),
        api.post(ROOT + "/policy", json=BODY),
    ):
        assert response.status_code == 409
        assert response.headers["cache-control"] == "no-store"
        assert response.json()["detail"]
        for fragment in ("Traceback", "SECRET", "private-fixture", "validation.json"):
            assert fragment not in response.text
    assert service.method_calls == [
        call.read("P0007"),
        *(call.asset("P0007", 12, name) for name in ASSETS),
        call.apply("P0007", 12, "r-fixture", "policy", POLICY),
    ]


@pytest.mark.parametrize("number", ["NaN", "Infinity", "-Infinity", "1e999"])
def test_policy_rejects_nonfinite_numbers_before_dispatch(
    api: TestClient, services: Mock, number: str
) -> None:
    # 传原始字面量，覆盖 JSON 解码后才溢出为无穷大的指数。
    content = (
        json.dumps(BINDING | {"four_required": True})[:-1]
        + ',"limit_hz":'
        + number
        + "}"
    )
    response = api.post(
        ROOT + "/policy", content=content, headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 422
    services.validation.assert_not_called()


@pytest.mark.parametrize(
    "conflict",
    [
        r'"four\u005frequired":false',
        '"source":{"condition":"four","condition":"eight"}',
    ],
)
def test_policy_rejects_escaped_and_nested_field_conflicts(
    api: TestClient, services: Mock, conflict: str
) -> None:
    content = json.dumps(BODY)[:-1] + "," + conflict + "}"
    response = api.post(
        ROOT + "/policy", content=content, headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 422
    services.validation.assert_not_called()


def test_stale_run_version_never_refreshes_or_resubmits(
    api: TestClient, services: Mock
) -> None:
    service = services.validation.return_value
    service.apply.side_effect = ValueError("验证记录或发布件已更新")
    frozen = {"sha256": "a" * 64}
    response = api.post(ROOT + "/run", json=BINDING | {"version": 11} | frozen)
    assert response.status_code == 409
    services.validation.assert_called_once_with(services.iterations.return_value)
    assert service.method_calls == [call.apply("P0007", 11, "r-fixture", "run", frozen)]
