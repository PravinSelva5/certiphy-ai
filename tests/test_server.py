"""The MCP surface."""

from __future__ import annotations

import governance_mcp.server as server_module
from governance_mcp.orchestrator import Orchestrator
from governance_mcp.subagents import ComplianceAssessor, RiskClassifier
from tests.support import HUMANOID_LOGISTICS, FakeClient


def test_server_module_imports() -> None:
    """Server module should import without error or credentials."""
    assert server_module.mcp is not None


async def test_evaluate_compliance_is_registered() -> None:
    tools = await server_module.mcp.list_tools()
    assert "evaluate_compliance" in {tool.name for tool in tools}


async def test_evaluate_compliance_returns_json_ready_result(monkeypatch, knowledge) -> None:
    orchestrator = Orchestrator(
        RiskClassifier(FakeClient(HUMANOID_LOGISTICS.recorded_classification), knowledge=knowledge),
        ComplianceAssessor(knowledge=knowledge),
    )
    monkeypatch.setattr(server_module, "get_orchestrator", lambda: orchestrator)
    profile = HUMANOID_LOGISTICS.profile

    result = await server_module.evaluate_compliance(
        name=profile.name,
        description=profile.description,
        deployment_context=profile.deployment_context,
        autonomy_level=profile.autonomy_level,
        sector=profile.sector,
    )

    assert result["disposition"] == "obligations_routed"
    assert result["requires_human_review"] is False
    assert result["assessment"]["knowledge_version"] == knowledge.version
