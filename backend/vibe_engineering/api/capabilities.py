"""工作台能力来自已通过启动检查的路由配置，不包含文件路径或执行授权。"""

import sys
from typing import Literal

from pydantic import BaseModel


class Feature(BaseModel):
    available: bool
    missing: list[str]


class Capabilities(BaseModel):
    schema_version: Literal[1] = 1
    features: dict[str, Feature]
    replay_sources: list[str]
    deck: str | None
    desktop: bool = False
    platform: str = sys.platform
    unavailable: list[Literal["kit", "gmsh", "ccx"]] = []

    def legacy_headers(self) -> dict[str, str]:
        headers = {"X-VE-Capabilities": str(self.schema_version)}
        for name, feature in self.features.items():
            headers[f"X-VE-{name.title()}"] = "1" if feature.available else "0"
        if self.replay_sources:
            headers["X-VE-Replay-Sources"] = ",".join(self.replay_sources)
        if self.deck:
            headers["X-VE-Deck"] = self.deck
        return headers


def capabilities(
    *,
    abaqus: bool = False,
    gmsh: bool,
    solver: bool,
    kit: bool,
    archive: bool,
    replay_sources: list[str],
    deck: str | None,
) -> Capabilities:
    configured = {
        "abaqus-le": abaqus,
        "gmsh": gmsh,
        "calculix": solver,
        "personal-kit": kit,
        "modal-archive": archive,
        "modal-deck": bool(deck),
    }
    features = {}

    def register(names: str, *requires: str) -> None:
        missing = [key for key in requires if not configured[key]]
        for name in names.split():
            features[name] = Feature(available=not missing, missing=missing)

    register(
        "assistant assistant-receipts analysis-bench analysis-trials document-pdf cleanup object-transactions object-history object-patch session-patch session-events project-activity blob-chunks session-receipts recovery material-library"
    )
    register("kit", "personal-kit")
    register("abaqus-odb", "abaqus-le")
    register("validation-runs")
    register("archive", "modal-archive")
    register(
        "models model-batches job-browser model-stress model-summaries model-reports model-extraction scheduler scheduler-resources restart-drill job-cancel job-stop job-logs job-live-logs job-log-export",
        "calculix",
    )
    register("deck-summaries deck-extraction", "calculix", "modal-deck")
    register(
        "step-edit step-replay topology-mapping mesh-quality balanced-mesh "
        "graded-mesh mesh connectors",
        "gmsh",
    )
    register(
        "mechanics mechanics-v2 mechanics-v3 mechanics-v4 contact job-summaries mesh-extraction mesh-plans",
        "gmsh",
        "calculix",
    )
    return Capabilities(features=features, replay_sources=replay_sources, deck=deck)
