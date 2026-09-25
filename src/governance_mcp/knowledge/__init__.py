"""Regulatory knowledge: jurisdictional obligations as versioned, validated data.

The subagents reason; this package knows. A regime is one JSON file validated
into typed models on load, so a malformed knowledge file fails at startup
rather than mid-evaluation. A second regime is a second file.
"""

from __future__ import annotations

import json
from functools import lru_cache
from importlib import resources
from typing import Literal, get_args

from pydantic import BaseModel, model_validator

from governance_mcp.vocabulary import Obligation, RiskTier

__all__ = [
    "AnnexIAct",
    "AnnexIIIArea",
    "AnnexISection",
    "Knowledge",
    "TierEntry",
    "load_knowledge",
]

SectionKey = Literal["A", "B"]


class _Frozen(BaseModel):
    model_config = {"frozen": True, "extra": "forbid"}


class TierEntry(_Frozen):
    article: str
    applies_from: str | None
    includes: list[str]  # names of obligation_sets routed for every system in this tier
    obligations: list[Obligation]


class AnnexISection(_Frozen):
    """How AI Act requirements reach products under one section of Annex I."""

    summary: str
    includes: list[str]
    obligations: list[Obligation]


class AnnexIAct(_Frozen):
    title: str
    sector: str
    annex_i_section: SectionKey
    obligations: list[Obligation]


class AnnexIIIArea(_Frozen):
    point: int
    title: str
    scope: str


class Knowledge(_Frozen):
    regime: str
    instrument: str
    version: str
    caveats: list[str]
    obligation_sets: dict[str, list[Obligation]]
    tiers: dict[RiskTier, TierEntry]
    annex_i_sections: dict[SectionKey, AnnexISection]
    annex_i_acts: dict[str, AnnexIAct]
    annex_iii_areas: list[AnnexIIIArea]

    @model_validator(mode="after")
    def _internally_consistent(self) -> Knowledge:
        missing = set(get_args(RiskTier)) - set(self.tiers)
        if missing:
            raise ValueError(f"tiers missing from knowledge: {sorted(missing)}")

        includers: list[TierEntry | AnnexISection] = [
            *self.tiers.values(),
            *self.annex_i_sections.values(),
        ]
        for entry in includers:
            unknown = set(entry.includes) - set(self.obligation_sets)
            if unknown:
                raise ValueError(f"unknown obligation_sets referenced: {sorted(unknown)}")

        seen: set[str] = set()
        for obligation in self.all_obligations():
            if obligation.id in seen:
                raise ValueError(f"duplicate obligation id: {obligation.id!r}")
            seen.add(obligation.id)
        return self

    def all_obligations(self) -> list[Obligation]:
        """Every obligation defined anywhere in the file, in file order."""
        found: list[Obligation] = []
        for group in self.obligation_sets.values():
            found.extend(group)
        for tier in self.tiers.values():
            found.extend(tier.obligations)
        for section in self.annex_i_sections.values():
            found.extend(section.obligations)
        for act in self.annex_i_acts.values():
            found.extend(act.obligations)
        return found


@lru_cache(maxsize=None)
def load_knowledge(name: str = "eu_ai_act") -> Knowledge:
    """Load and validate a packaged knowledge file by name."""
    raw = resources.files(__package__).joinpath(f"{name}.json").read_text("utf-8")
    return Knowledge.model_validate(json.loads(raw))
