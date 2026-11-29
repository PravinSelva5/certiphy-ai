"""Offline stand-ins for the Claude client, and the locked demo systems."""

from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

from governance_mcp.subagents.base import SystemProfile


class FakeMessages:
    """Stands in for client.beta.messages.

    Validates the recorded payload through the same output model the real
    parse() receives, so tests exercise the knowledge-narrowed schema.
    """

    def __init__(self, payload: dict[str, Any] | None, stop_reason: str) -> None:
        self.payload = payload
        self.stop_reason = stop_reason
        self.calls: list[dict[str, Any]] = []

    async def parse(self, **kwargs: Any) -> SimpleNamespace:
        self.calls.append(kwargs)
        parsed = None
        if self.payload is not None and self.stop_reason != "refusal":
            parsed = kwargs["output_format"].model_validate(self.payload)
        return SimpleNamespace(stop_reason=self.stop_reason, parsed_output=parsed)


class FakeClient:
    def __init__(self, payload: dict[str, Any] | None, stop_reason: str = "end_turn") -> None:
        self.recorder = FakeMessages(payload, stop_reason)
        self.beta = SimpleNamespace(messages=self.recorder)


@dataclass(frozen=True)
class Demo:
    """A locked demo system and a representative classifier response.

    The response is hand-written to match the expected classification, not
    captured from a live call. tests/test_live.py checks what Claude returns.
    """

    profile: SystemProfile
    recorded_classification: dict[str, Any]


L3_HIGHWAY_PILOT = Demo(
    profile=SystemProfile(
        name="Highway Pilot L3",
        description=(
            "Conditionally automated driving function that controls steering, "
            "braking and acceleration on motorways up to 130 km/h. The driver may "
            "disengage from the driving task and must resume control when the "
            "system requests it. Perception fuses camera, radar and lidar with "
            "machine-learned object detection."
        ),
        deployment_context="Series-production passenger vehicle on EU motorways",
        autonomy_level="SAE Level 3",
        sector="automotive",
    ),
    recorded_classification={
        "risk_tier": "high_risk_annex_i",
        "applicable_pathway": "6(1)",
        "annex_i_act": "reg_2019_2144_vehicle_gsr",
        "reasoning": (
            "The function is a safety component of a motor vehicle, a product "
            "covered by Regulation (EU) 2019/2144 in Annex I Section B, and the "
            "vehicle requires third-party type-approval. Article 6(1) applies."
        ),
        "confidence": "high",
    },
)

HUMANOID_LOGISTICS = Demo(
    profile=SystemProfile(
        name="Logistics Humanoid",
        description=(
            "Bipedal humanoid robot that picks totes from shelving and loads "
            "conveyors alongside warehouse staff. A learned whole-body controller "
            "and vision-based collision avoidance perform the safety functions "
            "that keep contact forces within limits."
        ),
        deployment_context="Industrial warehouse, shared floor with human workers",
        autonomy_level="Supervised autonomy with remote teleoperation fallback",
        sector="industrial logistics",
    ),
    recorded_classification={
        "risk_tier": "high_risk_annex_i",
        "applicable_pathway": "6(1)",
        "annex_i_act": "reg_2023_1230_machinery",
        "reasoning": (
            "Machine-learned behaviour ensures safety functions, which places the "
            "robot in Annex I Part A of Regulation (EU) 2023/1230 and requires "
            "notified-body conformity assessment. Since Regulation (EU) 2026/1744 "
            "that regulation is listed in Annex I Section B, so Article 6(1) applies."
        ),
        "confidence": "high",
    },
)


def classification(**overrides: Any) -> dict[str, Any]:
    """A valid recorded classification with selected fields replaced."""
    base = {
        "risk_tier": "minimal",
        "applicable_pathway": "95",
        "annex_i_act": None,
        "reasoning": "No prohibited, high-risk or transparency trigger applies.",
        "confidence": "high",
    }
    return {**base, **overrides}
