"""Evaluation harness: adversarial cases, an offline/live runner, and SQLite results.

Cases and their expected labels are data (cases.json), as are the recorded
classifications replayed offline (recordings.json). The runner pushes every
case through the real orchestrator; queries.sql reads the stored results.
"""

from governance_mcp.evals.cases import (
    EvalCase,
    ExpectedLabel,
    LegalRoute,
    legal_route,
    load_cases,
    load_recordings,
)
from governance_mcp.evals.runner import main, run_live, run_offline
from governance_mcp.evals.store import CaseResult, load_queries, run_query, write_run

__all__ = [
    "CaseResult",
    "EvalCase",
    "ExpectedLabel",
    "LegalRoute",
    "legal_route",
    "load_cases",
    "load_queries",
    "load_recordings",
    "main",
    "run_live",
    "run_offline",
    "run_query",
    "write_run",
]
