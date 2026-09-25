"""Deterministic orchestrator.

Reads typed fields and routes. It never calls the model. Routing branches over
the closed RiskTier vocabulary, so a new tier is a type error until it is
handled here.
"""

from __future__ import annotations

from typing import Literal, assert_never

from pydantic import BaseModel, computed_field

from governance_mcp.subagents.base import (
    ComplianceAssessorInput,
    ComplianceAssessorOutput,
    RiskClassifierInput,
    RiskClassifierOutput,
    RiskTier,
    Subagent,
    SystemProfile,
)

Disposition = Literal["halted_prohibited", "obligations_routed"]

_HIGH_RISK: frozenset[RiskTier] = frozenset({"high_risk_annex_i", "high_risk_annex_iii"})


class EvaluationResult(BaseModel):
    """Everything one evaluation produced, including the path it took."""

    model_config = {"frozen": True}

    system_name: str
    disposition: Disposition
    classification: RiskClassifierOutput
    assessment: ComplianceAssessorOutput | None
    review_reasons: list[str]
    route: list[str]

    @computed_field  # type: ignore[prop-decorator]
    @property
    def requires_human_review(self) -> bool:
        return bool(self.review_reasons)


def review_reasons(
    classification: RiskClassifierOutput,
    assessment: ComplianceAssessorOutput | None,
) -> list[str]:
    """The human-review policy. Every reason is a typed field the orchestrator can read."""
    reasons: list[str] = []
    if classification.risk_tier == "prohibited":
        reasons.append("A prohibited finding always goes to a human.")
    if classification.confidence == "low":
        reasons.append("The classifier reported low confidence.")
    elif classification.risk_tier in _HIGH_RISK and classification.confidence != "high":
        reasons.append("A high-risk tier needs high confidence to proceed without review.")
    if assessment is not None and assessment.knowledge_gaps:
        reasons.append("The knowledge base does not fully cover this system.")
    return reasons


class Orchestrator:
    """Classify, then route: prohibited systems halt, every other tier is assessed."""

    def __init__(
        self,
        classifier: Subagent[RiskClassifierInput, RiskClassifierOutput],
        assessor: Subagent[ComplianceAssessorInput, ComplianceAssessorOutput],
    ) -> None:
        self._classifier = classifier
        self._assessor = assessor

    async def evaluate(self, profile: SystemProfile) -> EvaluationResult:
        classification = await self._classifier.execute(
            RiskClassifierInput.from_profile(profile)
        )
        route = [self._classifier.name]
        assessment: ComplianceAssessorOutput | None = None
        disposition: Disposition

        match classification.risk_tier:
            case "prohibited":
                # Nothing to route: the system may not be placed on the market.
                disposition = "halted_prohibited"
            case "high_risk_annex_i" | "high_risk_annex_iii" | "limited" | "minimal":
                assessment = await self._assessor.execute(
                    ComplianceAssessorInput.from_classification(classification)
                )
                route.append(self._assessor.name)
                disposition = "obligations_routed"
            case unreachable:
                assert_never(unreachable)

        return EvaluationResult(
            system_name=profile.name,
            disposition=disposition,
            classification=classification,
            assessment=assessment,
            review_reasons=review_reasons(classification, assessment),
            route=route,
        )
