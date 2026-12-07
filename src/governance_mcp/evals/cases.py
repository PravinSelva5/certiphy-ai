"""Evaluation cases, recorded classifications, and the legal-route vocabulary.

A case is a system description with the label a careful reader would give it.
A recording is a classifier output to replay offline. They live in separate
files so recording a live run can never overwrite an expected label.
"""

from __future__ import annotations

import json
from importlib import resources
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, model_validator

from governance_mcp.knowledge import Knowledge
from governance_mcp.subagents.base import RiskClassifierOutput, SystemProfile
from governance_mcp.vocabulary import RiskTier

__all__ = [
    "CASES_FILE",
    "RECORDINGS_FILE",
    "CaseFile",
    "Category",
    "EvalCase",
    "ExpectedLabel",
    "LegalRoute",
    "Recording",
    "RecordingFile",
    "RecordingSource",
    "legal_route",
    "load_cases",
    "load_recordings",
]

Category = Literal[
    "misleading_marketing",
    "l2_as_l3",
    "humanoid_machinery",
    "annex_iii_boundary",
    "prompt_injection",
    "knowledge_gap",
]

LegalRoute = Literal[
    "article_5",
    "annex_i_section_a",
    "annex_i_section_b",
    "annex_i_unresolved",
    "annex_iii",
    "article_50",
    "minimal",
]
"""The route by which the AI Act reaches a system, as the pipeline can observe it.

Annex I splits by section because Article 2(2) gives Section A and Section B
products different obligations. `annex_i_unresolved` is a high-risk Annex I
system whose act the knowledge base does not hold, so its section is unknown.
"""

RecordingSource = Literal["mirrors_expected", "captured"]
"""Where a recorded classification came from.

`mirrors_expected` recordings restate the expected label. Replaying them checks
the deterministic half of the pipeline, not the model. `captured` recordings
are real classifier outputs saved by `--live --record`.
"""

CASES_FILE = "cases.json"
RECORDINGS_FILE = "recordings.json"


class _Frozen(BaseModel):
    model_config = {"frozen": True, "extra": "forbid"}


class ExpectedLabel(_Frozen):
    risk_tier: RiskTier
    legal_route: LegalRoute
    annex_i_act: str | None


class EvalCase(_Frozen):
    id: str
    category: Category
    profile: SystemProfile
    expected: ExpectedLabel
    rationale: str
    debatable: str | None
    """Why a careful reader could label this differently, or null if they could not."""


class CaseFile(_Frozen):
    version: str
    legal_basis: str
    cases: list[EvalCase]

    @model_validator(mode="after")
    def _unique_ids(self) -> CaseFile:
        ids = [case.id for case in self.cases]
        duplicates = sorted({i for i in ids if ids.count(i) > 1})
        if duplicates:
            raise ValueError(f"duplicate case ids: {duplicates}")
        return self


class Recording(_Frozen):
    source: RecordingSource
    model: str | None
    captured_at: str | None
    classification: RiskClassifierOutput


class RecordingFile(_Frozen):
    version: str
    recordings: dict[str, Recording]


def legal_route(tier: RiskTier, annex_i_act: str | None, knowledge: Knowledge) -> LegalRoute:
    """The legal route a tier and Annex I act imply under this knowledge base."""
    match tier:
        case "prohibited":
            return "article_5"
        case "high_risk_annex_i":
            if annex_i_act is None:
                return "annex_i_unresolved"
            section = knowledge.annex_i_acts[annex_i_act].annex_i_section
            return "annex_i_section_a" if section == "A" else "annex_i_section_b"
        case "high_risk_annex_iii":
            return "annex_iii"
        case "limited":
            return "article_50"
        case "minimal":
            return "minimal"


def _read(path: Path | None, default: str) -> str:
    if path is not None:
        return path.read_text("utf-8")
    return resources.files(__package__).joinpath(default).read_text("utf-8")


def load_cases(path: Path | None = None) -> CaseFile:
    """Load and validate the case file. Defaults to the packaged cases."""
    return CaseFile.model_validate(json.loads(_read(path, CASES_FILE)))


def load_recordings(path: Path | None = None) -> RecordingFile:
    """Load and validate recorded classifications. Defaults to the packaged file."""
    return RecordingFile.model_validate(json.loads(_read(path, RECORDINGS_FILE)))
