"""Shared vocabulary for knowledge and reasoning.

The knowledge layer (what a regime requires) and the subagents (how a system is
classified) both speak these terms. Neither imports the other; they meet here.
That keeps the dependency graph acyclic and every term defined exactly once.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

RiskTier = Literal[
    "prohibited",
    "high_risk_annex_i",
    "high_risk_annex_iii",
    "limited",
    "minimal",
]
"""EU AI Act risk tiers. A closed vocabulary keeps routing exhaustive-checkable."""

ObligationKind = Literal["legal_requirement", "technical_standard", "voluntary"]
"""Binding law, a recognised means of showing conformity, or a voluntary code."""

Confidence = Literal["high", "medium", "low"]


class Obligation(BaseModel):
    """A single routed compliance obligation."""

    model_config = {"frozen": True}

    id: str  # stable key, unique across the knowledge file, e.g. "unece_r157_alks"
    source: str  # e.g. "Regulation (EU) 2019/2144", "ISO 26262"
    requirement: str
    citation: str  # article or clause, for traceability
    kind: ObligationKind
