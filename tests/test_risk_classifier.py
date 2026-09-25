"""The model boundary: request shape, schema narrowing, and failure behaviour."""

from __future__ import annotations

import pydantic
import pytest

from governance_mcp.subagents.base import RiskClassifierInput, RiskClassifierOutput
from governance_mcp.subagents.risk_classifier import (
    DEFAULT_MODEL,
    ClassificationError,
    ClassificationRefused,
    RiskClassifier,
)
from tests.support import L3_HIGHWAY_PILOT, FakeClient, classification

PAYLOAD = RiskClassifierInput.from_profile(L3_HIGHWAY_PILOT.profile)


async def classify(knowledge, recorded, **kwargs):
    client = FakeClient(recorded, **kwargs)
    output = await RiskClassifier(client, knowledge=knowledge).execute(PAYLOAD)
    return output, client.recorder.calls[0]


async def test_request_uses_structured_output_and_refusal_fallback(knowledge):
    _, call = await classify(knowledge, L3_HIGHWAY_PILOT.recorded_classification)

    assert call["model"] == DEFAULT_MODEL
    assert call["betas"] == ["server-side-fallback-2026-07-01"]
    assert call["fallbacks"] == "default"
    assert "tool_choice" not in call  # structured output, not a forced tool call
    assert "Highway Pilot L3" in call["messages"][0]["content"]


async def test_fallback_can_be_switched_off(knowledge):
    client = FakeClient(L3_HIGHWAY_PILOT.recorded_classification)
    await RiskClassifier(client, knowledge=knowledge, refusal_fallback=False).execute(PAYLOAD)
    call = client.recorder.calls[0]

    assert "betas" not in call and "fallbacks" not in call


async def test_schema_offers_only_knowledge_file_acts(knowledge):
    _, call = await classify(knowledge, L3_HIGHWAY_PILOT.recorded_classification)
    schema = call["output_format"].model_json_schema()
    options = schema["properties"]["annex_i_act"]["anyOf"]
    enum = next(option["enum"] for option in options if "enum" in option)

    assert enum == sorted(knowledge.annex_i_acts)
    for key in knowledge.annex_i_acts:
        assert key in call["system"]


async def test_returns_the_plain_contract_type(knowledge):
    output, _ = await classify(knowledge, L3_HIGHWAY_PILOT.recorded_classification)

    assert type(output) is RiskClassifierOutput
    assert output.annex_i_act == "reg_2019_2144_vehicle_gsr"


async def test_unknown_act_is_rejected_not_coerced(knowledge):
    recorded = {**L3_HIGHWAY_PILOT.recorded_classification, "annex_i_act": "reg_2017_745_medical"}
    with pytest.raises(pydantic.ValidationError):
        await classify(knowledge, recorded)


async def test_act_on_a_non_annex_i_tier_is_rejected(knowledge):
    recorded = classification(risk_tier="limited", annex_i_act="reg_2023_1230_machinery")
    with pytest.raises(pydantic.ValidationError, match="only 'high_risk_annex_i'"):
        await classify(knowledge, recorded)


async def test_refusal_raises(knowledge):
    with pytest.raises(ClassificationRefused):
        await classify(knowledge, None, stop_reason="refusal")


async def test_missing_output_raises(knowledge):
    with pytest.raises(ClassificationError, match="max_tokens"):
        await classify(knowledge, None, stop_reason="max_tokens")
