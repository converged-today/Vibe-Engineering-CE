"""公开样件双工况 API 演练。只允许独立的 Fixed-Conditions 联调目录及固定 R05。"""

import argparse
import json
from hashlib import sha256
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from vibe_engineering.api.app import create_app

type Record = dict[str, Any]
BASE = Path(__file__).resolve().parents[3]
OUT = BASE / "outputs/Vibe-Engineering-CE"
ARCHIVE = OUT / "M0-20261219-Rztnykz9i-Rc5fj00ri-design"
PACKAGE = OUT / "Fixed-Conditions"
WORK = PACKAGE / "work"
URL = "/api/iteration/validation"
PRESET = ["H01", "H03", "H05", "H07"]
REVIEWER = "PYTEST-SIMULATION-ONLY (no engineer sign-off)"
EIGHT = "8b0f02b60a44444143d5a80bcf0fefca2df0fbd58fede333319b55d7cf30639f"


def require(test: object, msg: str) -> None:
    if not test:
        raise ValueError(msg)


def digest(p: Path) -> str:
    return sha256(p.read_bytes()).hexdigest()


def source(s: Record) -> None:
    require(
        s["sources"]["eight"]["run_id"] == "R01w3zf7t"
        and s["sources"]["eight"]["simulated"] is True
        and s["sources"]["eight"]["review_sha256"] == EIGHT
        and s["id"] == "P0001",
        "需原始公开联调提案",
    )
    require(not s["events"] and s["head"] == "R04", "此入口仅用于未评审的独立验收件")


def checked(s: Record, expected: str) -> Record:
    f = s["four"]
    r = f["review"]
    target = WORK / "validation/P0001" / f["attempt"]
    review = target / "review"
    audit = json.loads((target / "audit.json").read_bytes())
    require(
        digest(review / "review.json")
        == r["sha256"]
        == expected
        == audit["review_sha256"],
        "核对摘要不匹配",
    )
    require(
        r["units"] == "mm-N-MPa"
        and r["material"]
        == {"E_MPa": 70000, "nu": 0.33, "rho_kg_m3": 2700, "rho_t_mm3": 2.7e-9}
        and r["loads"] == "无外加载荷"
        and sorted(audit["constraints"]) == PRESET
        and (r["nodes"], r["elements"], r["fixed_nodes"], r["midpoints"])
        == (10647, 5264, 704, 506)
        and r["min_sicn"] > 0
        and r["min_det_jac"] > 0
        and r["request"] == "约束模态，第 1 至 6 阶，DAT 频率 Hz，FRD 振型 U（相对值）",
        "材料、覆盖、网格或请求不符",
    )
    require(
        r["checklist"]
        == ["units", "materials", "loads", "constraints", "mesh_quality", "conversion"],
        "复核项变化",
    )
    require(
        r["mesh_sha256"] == s["eight"]["review"]["mesh_sha256"]
        and r["step_sha256"] == s["sources"]["step_sha256"]
        and r["inp_sha256"]
        == digest(review / "source/R05.inp")
        != s["sources"]["eight"]["inp_sha256"],
        "混用了八孔输入",
    )
    return dict(r)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["prepare", "simulate", "submit", "report"])
    parser.add_argument("--checked-sha")
    args = parser.parse_args()
    require(
        WORK.resolve(strict=True) == WORK
        and (WORK / "PUBLIC-FIXTURE").read_bytes() == EIGHT.encode(),
        "须显式准备公开联调目录",
    )
    with TestClient(
        create_app(WORK, design_base=BASE, modal_archive=ARCHIVE),
        base_url="http://127.0.0.1:18772",
    ) as api:
        state = api.get(URL + "?id=P0001").raise_for_status().json()
        source(state)

        def act(name: str, body: Record, status: int = 200) -> Record:
            reply = api.post(
                URL + "/" + name,
                json={
                    "id": "P0001",
                    "version": state["version"],
                    "release_id": state["sources"]["release_id"],
                    **body,
                },
            )
            require(reply.status_code == status, reply.text[:300])
            return dict(reply.json())

        if args.action == "prepare":
            require(state["four"]["phase"] == "idle", "请勿重复准备")
            act("prepare", {"supports": PRESET[:-1]}, 409)
            act("approve", {"reason": "缺证据拦截测试"}, 409)
            state = act("prepare", {"supports": PRESET})
            require(state["four"]["phase"] == "prepared", str(state["four"]["error"]))
        else:
            r = checked(state, args.checked_sha)
            if args.action == "simulate":
                require(state["four"]["phase"] == "prepared", "需要未签署的公开输入")
                act("run", {"sha256": r["sha256"]}, 409)
                act(
                    "confirm",
                    {
                        "reviewer": REVIEWER,
                        "checklist": r["checklist"],
                        "sha256": EIGHT,
                    },
                    409,
                )
                state = act(
                    "confirm",
                    {
                        "reviewer": REVIEWER,
                        "checklist": r["checklist"],
                        "sha256": r["sha256"],
                    },
                )
                require(
                    state["four"]["phase"] == "confirmed"
                    and not state["four"]["trace"]["ticket_id"],
                    "复核不得入队",
                )
            elif args.action == "submit":
                require(
                    state["four"]["reviewer"] == REVIEWER
                    and state["four"]["phase"] == "confirmed",
                    "先完成隔离演练的模拟核对",
                )
                state = act("run", {"sha256": r["sha256"]})
                require(
                    state["four"]["phase"] == "completed", str(state["four"]["error"])
                )
                act("run", {"sha256": r["sha256"]}, 409)
            else:
                require(state["four"]["phase"] == "completed", "四孔尚未完成")
                for case in ("eight", "four", "pairing"):
                    value = (
                        api.get(
                            URL + "/" + case,
                            params={"id": "P0001", "version": state["version"]},
                        )
                        .raise_for_status()
                        .json()
                    )
                    if case == "pairing":
                        print(value["pairs"])
                    else:
                        require(
                            len(value["fields"]) == 6
                            and value["run"] == state["sources"][case]["run_id"]
                            and all(
                                f["covered_nodes"] == 10647 for f in value["fields"]
                            ),
                            "缺少本次全场数据",
                        )
        print(
            json.dumps(
                {
                    **state["four"],
                    "trace": state["four"].get("trace", {}).get("ticket_id"),
                },
                ensure_ascii=False,
            )
        )


if __name__ == "__main__":
    main()
