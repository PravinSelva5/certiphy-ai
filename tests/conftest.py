"""Shared fixtures."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

import pytest

from governance_mcp.knowledge import Knowledge, load_knowledge
from governance_mcp.orchestrator import EvaluationResult, Orchestrator
from governance_mcp.subagents import ComplianceAssessor, RiskClassifier
from governance_mcp.subagents.base import SystemProfile
from tests.support import HUMANOID_LOGISTICS, L3_HIGHWAY_PILOT, Demo, FakeClient

RunPipeline = Callable[[SystemProfile, dict[str, Any]], Awaitable[EvaluationResult]]


@pytest.fixture
def knowledge() -> Knowledge:
    return load_knowledge()


@pytest.fixture
def l3_highway_pilot() -> Demo:
    return L3_HIGHWAY_PILOT


@pytest.fixture
def humanoid_logistics() -> Demo:
    return HUMANOID_LOGISTICS


@pytest.fixture
def run_pipeline(knowledge: Knowledge) -> RunPipeline:
    """Run the real orchestrator and subagents with the model call recorded."""

    async def run(profile: SystemProfile, recorded: dict[str, Any]) -> EvaluationResult:
        orchestrator = Orchestrator(
            classifier=RiskClassifier(FakeClient(recorded), knowledge=knowledge),  # type: ignore[arg-type]
            assessor=ComplianceAssessor(knowledge=knowledge),
        )
        return await orchestrator.evaluate(profile)

    return run
