"""Routing and human-review policy."""

from __future__ import annotations

from governance_mcp.orchestrator import Orchestrator
from governance_mcp.subagents import ComplianceAssessor, RiskClassifier
from governance_mcp.subagents.base import (
    ComplianceAssessorInput,
    ComplianceAssessorOutput,
    Subagent,
)
from tests.support import L3_HIGHWAY_PILOT, FakeClient, classification

PROFILE = L3_HIGHWAY_PILOT.profile


class SpyAssessor(Subagent[ComplianceAssessorInput, ComplianceAssessorOutput]):
    def __init__(self, knowledge) -> None:
        self.inner = ComplianceAssessor(knowledge)
        self.calls: list[ComplianceAssessorInput] = []

    @property
    def name(self) -> str:
        return "compliance_assessor"

    async def execute(self, payload: ComplianceAssessorInput) -> ComplianceAssessorOutput:
        self.calls.append(payload)
        return await self.inner.execute(payload)


def build(knowledge, recorded):
    spy = SpyAssessor(knowledge)
    orchestrator = Orchestrator(RiskClassifier(FakeClient(recorded), knowledge=knowledge), spy)
    return orchestrator, spy


async def test_prohibited_halts_before_assessment(knowledge):
    orchestrator, spy = build(
        knowledge,
        classification(risk_tier="prohibited", applicable_pathway="5(1)(f)", confidence="high"),
    )
    result = await orchestrator.evaluate(PROFILE)

    assert result.disposition == "halted_prohibited"
    assert result.assessment is None
    assert result.route == ["risk_classifier"]
    assert spy.calls == []
    assert result.requires_human_review  # regardless of confidence


async def test_assessor_receives_the_classification_it_was_handed(knowledge):
    recorded = classification(risk_tier="limited", applicable_pathway="50")
    orchestrator, spy = build(knowledge, recorded)
    result = await orchestrator.evaluate(PROFILE)

    assert len(spy.calls) == 1
    assert spy.calls[0].classification == result.classification


async def test_minimal_routes_literacy_and_voluntary_codes(knowledge):
    orchestrator, _ = build(knowledge, classification())
    result = await orchestrator.evaluate(PROFILE)

    assert result.disposition == "obligations_routed"
    assert {o.id for o in result.assessment.obligations} == {"art4_ai_literacy", "art95_codes_of_conduct"}
    assert result.requires_human_review is False


async def test_limited_routes_transparency(knowledge):
    orchestrator, _ = build(knowledge, classification(risk_tier="limited", applicable_pathway="50"))
    result = await orchestrator.evaluate(PROFILE)

    assert "art50_1_interaction_disclosure" in {o.id for o in result.assessment.obligations}


async def test_low_confidence_requires_review(knowledge):
    orchestrator, _ = build(knowledge, classification(confidence="low"))
    result = await orchestrator.evaluate(PROFILE)

    assert result.review_reasons == ["The classifier reported low confidence."]


async def test_high_risk_needs_high_confidence(knowledge):
    recorded = {**L3_HIGHWAY_PILOT.recorded_classification, "confidence": "medium"}
    orchestrator, _ = build(knowledge, recorded)
    result = await orchestrator.evaluate(PROFILE)

    assert result.review_reasons == [
        "A high-risk tier needs high confidence to proceed without review."
    ]


async def test_unlisted_annex_i_act_is_a_gap_not_a_guess(knowledge):
    # High-risk under an Annex I act the knowledge base doesn't hold, e.g. a
    # medical device. Nothing sectoral is invented; a human is asked instead.
    recorded = classification(
        risk_tier="high_risk_annex_i", applicable_pathway="6(1)", annex_i_act=None
    )
    orchestrator, _ = build(knowledge, recorded)
    result = await orchestrator.evaluate(PROFILE)

    assert result.assessment.obligations == []
    assert result.assessment.knowledge_gaps
    assert "The knowledge base does not fully cover this system." in result.review_reasons
