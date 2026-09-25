"""Compliance assessment subagent.

Deterministic by design. Obligations are a function of the classification over
versioned knowledge: the same classification against the same knowledge version
always yields the same obligation set. That is what makes the output auditable,
and it is why the model is confined to the classifier.
"""

from __future__ import annotations

from governance_mcp.knowledge import AnnexISection, Knowledge, load_knowledge
from governance_mcp.subagents.base import (
    ComplianceAssessorInput,
    ComplianceAssessorOutput,
    Obligation,
    Subagent,
)

_KIND_ORDER = {"legal_requirement": 0, "technical_standard": 1, "voluntary": 2}


class ComplianceAssessor(Subagent[ComplianceAssessorInput, ComplianceAssessorOutput]):
    """Routes the obligations that follow from a classification."""

    def __init__(self, knowledge: Knowledge | None = None) -> None:
        self._knowledge = knowledge or load_knowledge()

    @property
    def name(self) -> str:
        return "compliance_assessor"

    async def execute(self, payload: ComplianceAssessorInput) -> ComplianceAssessorOutput:
        kb = self._knowledge
        classification = payload.classification
        tier = kb.tiers[classification.risk_tier]

        set_names = list(tier.includes)
        specific: list[Obligation] = list(tier.obligations)
        gaps: list[str] = []
        section: AnnexISection | None = None
        via = ""

        if classification.annex_i_act is not None:
            act = kb.annex_i_acts.get(classification.annex_i_act)
            if act is None:
                raise ValueError(
                    f"{self.name}: unknown Annex I act {classification.annex_i_act!r}"
                )
            section = kb.annex_i_sections[act.annex_i_section]
            set_names += section.includes
            specific += section.obligations + act.obligations
            via = f" via {act.title}"
        elif classification.risk_tier == "high_risk_annex_i":
            gaps.append(
                "The Annex I act covering this product is not in the knowledge "
                "base, so its sectoral obligations and Section A or B route are "
                "undetermined."
            )

        routed = [o for name in set_names for o in kb.obligation_sets[name]] + specific
        obligations = sorted(_dedupe(routed), key=lambda o: _KIND_ORDER[o.kind])

        return ComplianceAssessorOutput(
            risk_tier=classification.risk_tier,
            applicable_article=tier.article,
            applies_from=tier.applies_from,
            obligations=obligations,
            knowledge_gaps=gaps,
            knowledge_version=kb.version,
            summary=_summarize(tier.article, via, obligations, tier.applies_from, section, gaps),
        )


def _dedupe(obligations: list[Obligation]) -> list[Obligation]:
    seen: set[str] = set()
    unique: list[Obligation] = []
    for obligation in obligations:
        if obligation.id not in seen:
            seen.add(obligation.id)
            unique.append(obligation)
    return unique


def _summarize(
    article: str,
    via: str,
    obligations: list[Obligation],
    applies_from: str | None,
    section: AnnexISection | None,
    gaps: list[str],
) -> str:
    counts = {kind: sum(o.kind == kind for o in obligations) for kind in _KIND_ORDER}
    parts = [
        f"{article}{via}.",
        f"{counts['legal_requirement']} legal requirements, "
        f"{counts['technical_standard']} technical standards, "
        f"{counts['voluntary']} voluntary measures.",
    ]
    if applies_from:
        parts.append(f"AI Act obligations for this tier apply from {applies_from}.")
    if section:
        parts.append(section.summary)
    parts.extend(f"Knowledge gap: {gap}" for gap in gaps)
    return " ".join(parts)
