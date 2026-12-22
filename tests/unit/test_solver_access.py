"""第 07 章 AC-053、067。停用工程执行器只影响新登记，不改变旧运行。"""

from uuid import uuid4

import pytest
from test_model_batches import Bench, bench

__all__ = ["bench"]


@pytest.mark.parametrize("report", [False, True])
def test_access_is_checked_before_registration_and_replay_is_readonly(
    bench: Bench, report: bool
) -> None:
    model = bench.system["nodes"][1]["externalBinding"]["model"]
    url = "/api/personal/models/" + model["model_id"]
    headers = {**bench.headers, "x-ve-system-id": "s"}
    request = {"request_id": "first"}
    if report:
        payload = {
            "targets": ["reaction"],
            "normalized_sha256": model["normalized_sha256"],
            "input_sha256": model["input_sha256"],
        }
        plan = bench.client.post(url + "/report-plan", headers=headers, json=payload)
        assert plan.status_code == 200, plan.text
        request.update(**payload, plan_sha256=plan.json()["plan_sha256"])
        url += "/report-jobs"
    else:
        url += "/jobs"
    for field in ("x-ve-project-id", "x-ve-system-id"):
        wrong = {**headers, field: str(uuid4())}
        assert bench.client.post(url, headers=wrong, json=request).status_code == 409
    assert bench.count() == 0
    existing = bench.client.post(url, headers=headers, json=request)
    assert existing.status_code == 200, existing.text
    bench.system["enabled"] = {"CalculiX": False}
    bench.save()
    assert (
        bench.client.post(url, headers=headers, json=request).json() == existing.json()
    )
    request["request_id"] = "second"
    for scope in (
        headers,
        bench.headers,
        {"x-ve-workspace": headers["x-ve-workspace"]},
    ):
        result = bench.client.post(url, headers=scope, json=request)
        assert result.status_code == 409 and "停用" in result.text
    assert bench.count() == 1
    bench.system["enabled"]["CalculiX"] = True
    bench.save()
    assert bench.client.post(url, headers=headers, json=request).status_code == 200
    assert bench.count() == 2


def test_no_ambiguous_header_or_restored_project(bench: Bench) -> None:
    model = bench.system["nodes"][1]["externalBinding"]["model"]
    url = "/api/personal/models/" + model["model_id"] + "/jobs"
    headers = [*bench.headers.items(), ("X-VE-System-Id", "s"), ("x-ve-system-id", "s")]
    body = {"request_id": "one"}
    assert bench.client.post(url, headers=headers, json=body).status_code == 422
    bench.state["systems"][0][6] = "restored"
    bench.save()
    assert bench.client.post(url, headers=bench.headers, json=body).status_code == 409
    assert bench.count() == 0
