"""MCP server entry point and tool registration."""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from dotenv import load_dotenv
from mcp.server.mcpserver import MCPServer

from governance_mcp.knowledge import load_knowledge
from governance_mcp.orchestrator import Orchestrator
from governance_mcp.subagents import ComplianceAssessor, RiskClassifier
from governance_mcp.subagents.base import SystemProfile

mcp = MCPServer("certiphy-ai")


@lru_cache(maxsize=1)
def get_orchestrator() -> Orchestrator:
    """Build the pipeline once, on first use, so importing needs no credentials."""
    knowledge = load_knowledge()
    return Orchestrator(
        classifier=RiskClassifier(knowledge=knowledge),
        assessor=ComplianceAssessor(knowledge=knowledge),
    )


@mcp.tool()
async def evaluate_compliance(
    name: str,
    description: str,
    deployment_context: str,
    autonomy_level: str,
    sector: str,
) -> dict[str, Any]:
    """Classify a physical AI system under the EU AI Act and route its obligations.

    Args:
        name: System name, e.g. "Highway Pilot L3".
        description: What the system does and which safety functions its AI performs.
        deployment_context: Where and how it operates, e.g. "passenger car on EU motorways".
        autonomy_level: e.g. "SAE Level 3" or "supervised autonomy".
        sector: e.g. "automotive" or "industrial logistics".

    Returns the risk classification, the routed obligations with citations, the
    route the evaluation took, and whether a human must review the result.
    """
    profile = SystemProfile(
        name=name,
        description=description,
        deployment_context=deployment_context,
        autonomy_level=autonomy_level,
        sector=sector,
    )
    result = await get_orchestrator().evaluate(profile)
    return result.model_dump(mode="json")


def main() -> None:
    """Run the MCP server."""
    load_dotenv()
    mcp.run()


if __name__ == "__main__":
    main()
