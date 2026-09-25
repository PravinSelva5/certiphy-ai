"""Typed contracts for compliance evaluation subagents.

The orchestration model: each Subagent declares the exact shape of what it
consumes and what it produces. The dependency edge between subagents
(risk_classifier -> compliance_assessor) is therefore expressed in the type
system: ComplianceAssessor's input is constructed from RiskClassifier's output,
so a mismatch is a static type error, not a runtime surprise.

Orchestrator stays deterministic (it routes based on typed fields it can read);
LLM calls live inside subagent .execute() implementations only.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Generic, TypeVar

from pydantic import BaseModel, Field, model_validator

from governance_mcp.vocabulary import Confidence, Obligation, RiskTier

__all__ = [
    "ComplianceAssessorInput",
    "ComplianceAssessorOutput",
    "Obligation",
    "RiskClassifierInput",
    "RiskClassifierOutput",
    "RiskTier",
    "Subagent",
    "SubagentInput",
    "SubagentOutput",
    "SystemProfile",
]


# --- Contract primitives -----------------------------------------------------


class SubagentInput(BaseModel):
    """Base class for everything a subagent consumes.

    Pydantic gives validation + a stable serialized form for logging/audit.
    Subclasses add the fields a specific subagent needs.
    """

    model_config = {"frozen": True}  # inputs are immutable once constructed


class SubagentOutput(BaseModel):
    """Base class for everything a subagent produces."""

    model_config = {"frozen": True}


TInput = TypeVar("TInput", bound=SubagentInput)
TOutput = TypeVar("TOutput", bound=SubagentOutput)


# --- The generic subagent contract -------------------------------------------


class Subagent(ABC, Generic[TInput, TOutput]):
    """Abstract base for a specialized compliance subagent.

    Generic over its input and output contract. A concrete subagent binds the
    type parameters, e.g.:

        class RiskClassifier(Subagent[RiskClassifierInput, RiskClassifierOutput]):
            ...

    which makes the I/O shape part of the class's identity and lets the
    orchestrator (and a type checker) reason about how subagents compose.
    """

    @property
    @abstractmethod
    def name(self) -> str:
        """Human-readable subagent identifier (e.g. 'risk_classifier')."""
        ...

    @abstractmethod
    async def execute(self, payload: TInput) -> TOutput:
        """Run subagent logic against a typed, validated payload.

        Implementations may call the LLM here. The return value must satisfy
        the declared TOutput contract.
        """
        ...


# --- Concrete contracts: the risk_classifier -> compliance_assessor edge -----
#
# These live here (rather than in each subagent module) so the dependency edge
# is readable in one place. The knowledge they reason over (Annex I acts,
# Annex III areas, obligation sets) lives in eu_ai_act.json, not in these
# types, so a second jurisdiction is a data change, not a code change.


class SystemProfile(BaseModel):
    """Description of the physical-AI system being assessed.

    This is the user-facing entry payload. Keep it descriptive, not
    EU-specific, so the same profile could be evaluated against another
    jurisdiction later.
    """

    model_config = {"frozen": True}

    name: str
    description: str
    deployment_context: str  # e.g. "passenger vehicle, public roads"
    autonomy_level: str  # free-text or enum-like, e.g. "SAE L3"
    sector: str  # e.g. "automotive", "industrial logistics"


class RiskClassifierInput(SubagentInput):
    system_description: str
    deployment_context: str
    sector: str

    @classmethod
    def from_profile(cls, profile: SystemProfile) -> RiskClassifierInput:
        """The single sanctioned construction from a user-facing profile."""
        return cls(
            system_description=(
                f"{profile.name}: {profile.description} "
                f"Autonomy: {profile.autonomy_level}."
            ),
            deployment_context=profile.deployment_context,
            sector=profile.sector,
        )


class RiskClassifierOutput(SubagentOutput):
    """What the risk_classifier produces.

    `applicable_pathway` is the EU AI Act article the classifier identified;
    `annex_i_act` names the knowledge-file entry for the Annex I Union
    harmonisation act when there is one; `reasoning` carries the model's
    reasoning for audit. The orchestrator reads `risk_tier` and `confidence`
    to decide where the result goes next.
    """

    risk_tier: RiskTier
    applicable_pathway: str = Field(
        description=(
            "Article of Regulation (EU) 2024/1689 that places the system in its "
            "tier, e.g. '6(1)', '6(2)', '50' or '5(1)(f)'."
        )
    )
    annex_i_act: str | None = Field(
        description=(
            "Knowledge-base key of the Annex I Union harmonisation act covering "
            "the product. Only for risk_tier 'high_risk_annex_i'; null when the "
            "tier is anything else or the act is not in the knowledge base."
        )
    )
    reasoning: str
    confidence: Confidence

    @model_validator(mode="after")
    def _act_only_for_annex_i(self) -> RiskClassifierOutput:
        if self.annex_i_act is not None and self.risk_tier != "high_risk_annex_i":
            raise ValueError(
                "annex_i_act is set but risk_tier is "
                f"{self.risk_tier!r}; only 'high_risk_annex_i' names an Annex I act"
            )
        return self


class ComplianceAssessorInput(SubagentInput):
    """What the compliance_assessor consumes.

    Constructed *from* a RiskClassifierOutput — this is the typed handoff. The
    classmethod is the single sanctioned way to build it, so the edge is
    explicit and the orchestrator can't accidentally hand over a half-built
    payload.
    """

    classification: RiskClassifierOutput

    @classmethod
    def from_classification(
        cls, output: RiskClassifierOutput
    ) -> ComplianceAssessorInput:
        return cls(classification=output)


class ComplianceAssessorOutput(SubagentOutput):
    """What the compliance_assessor produces: the routed obligation set.

    `knowledge_version` makes the result reproducible: the same classification
    against the same knowledge version always yields the same obligations.
    `knowledge_gaps` names anything the knowledge base could not resolve.
    """

    risk_tier: RiskTier
    applicable_article: str
    applies_from: str | None
    obligations: list[Obligation]
    knowledge_gaps: list[str]
    knowledge_version: str
    summary: str
