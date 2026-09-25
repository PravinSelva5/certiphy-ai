"""Risk classification subagent.

The only subagent that calls the model. Claude returns structured output whose
schema is generated from the knowledge file, so it can only name Annex I acts
the knowledge base contains. The response is validated into a frozen
RiskClassifierOutput; the orchestrator never sees untyped model text.
"""

from __future__ import annotations

from typing import Any, Literal, Optional

import anthropic
from pydantic import Field, create_model

from governance_mcp.knowledge import Knowledge, load_knowledge
from governance_mcp.subagents.base import (
    RiskClassifierInput,
    RiskClassifierOutput,
    Subagent,
)

DEFAULT_MODEL = "claude-opus-5"

# Server-side refusal fallback: if the model declines, the API re-runs the
# request on a fallback model inside the same call.
_FALLBACK_BETA = "server-side-fallback-2026-07-01"


class ClassificationError(RuntimeError):
    """The classifier could not produce a valid classification."""


class ClassificationRefused(ClassificationError):
    """The model, and any fallback, declined the request."""


def build_output_model(knowledge: Knowledge) -> type[RiskClassifierOutput]:
    """RiskClassifierOutput with annex_i_act narrowed to the knowledge file's keys.

    Structured output constrains generation to this schema, so the model cannot
    invent an act. Adding an act to the JSON widens the schema with no code change.
    """
    keys = tuple(sorted(knowledge.annex_i_acts))
    act_key: Any = Literal[keys]  # type: ignore[valid-type]
    field = RiskClassifierOutput.model_fields["annex_i_act"]
    return create_model(
        "RiskClassification",
        __base__=RiskClassifierOutput,
        annex_i_act=(Optional[act_key], Field(description=field.description)),
    )


def build_system_prompt(knowledge: Knowledge) -> str:
    """Render the classifier's instructions from the knowledge file."""
    acts = "\n".join(
        f"- {key}: {act.title} ({act.sector})"
        for key, act in sorted(knowledge.annex_i_acts.items())
    )
    areas = "\n".join(
        f"{area.point}. {area.title}: {area.scope}"
        for area in knowledge.annex_iii_areas
    )
    return f"""\
You classify physical AI systems under the {knowledge.regime} ({knowledge.instrument}).

Choose exactly one risk_tier:
- prohibited: a practice banned by Article 5.
- high_risk_annex_i: Article 6(1). The AI system is a safety component of a product, or is itself a product, covered by Union harmonisation legislation in Annex I, and that product must undergo third-party conformity assessment.
- high_risk_annex_iii: Article 6(2). The system's use case is listed in Annex III.
- limited: only the Article 50 transparency obligations apply.
- minimal: none of the above.

Annex I acts in this knowledge base, by annex_i_act key:
{acts}

Annex III areas:
{areas}

For high_risk_annex_i, set annex_i_act to the key of the listed act that covers the product. If the product falls under an Annex I act that is not listed, set annex_i_act to null and name the act in reasoning. For every other tier, annex_i_act is null.

Put the article that places the system in its tier in applicable_pathway, for example "6(1)". Explain the decisive facts in reasoning. If the description leaves a decisive fact open, say which one and set confidence to low; low confidence sends the result to a human reviewer."""


def _render(payload: RiskClassifierInput) -> str:
    return (
        "Classify this system.\n\n"
        f"system_description: {payload.system_description}\n"
        f"deployment_context: {payload.deployment_context}\n"
        f"sector: {payload.sector}"
    )


class RiskClassifier(Subagent[RiskClassifierInput, RiskClassifierOutput]):
    """Classifies a system into an EU AI Act risk tier via Claude."""

    def __init__(
        self,
        client: anthropic.AsyncAnthropic | None = None,
        *,
        model: str = DEFAULT_MODEL,
        knowledge: Knowledge | None = None,
        refusal_fallback: bool = True,
    ) -> None:
        # Inject a client in tests; production resolves credentials from the
        # environment (ANTHROPIC_API_KEY, or an `ant auth login` profile).
        self._client = client or anthropic.AsyncAnthropic()
        self._model = model
        self._knowledge = knowledge or load_knowledge()
        self._output_model = build_output_model(self._knowledge)
        self._system_prompt = build_system_prompt(self._knowledge)
        self._refusal_fallback = refusal_fallback

    @property
    def name(self) -> str:
        return "risk_classifier"

    async def execute(self, payload: RiskClassifierInput) -> RiskClassifierOutput:
        fallback: dict[str, Any] = (
            {"betas": [_FALLBACK_BETA], "fallbacks": "default"}
            if self._refusal_fallback
            else {}
        )
        response = await self._client.beta.messages.parse(
            model=self._model,
            max_tokens=16000,
            system=self._system_prompt,
            messages=[{"role": "user", "content": _render(payload)}],
            output_format=self._output_model,
            **fallback,
        )

        if response.stop_reason == "refusal":
            raise ClassificationRefused(f"{self.name}: the model declined to classify")

        parsed = response.parsed_output
        if parsed is None:
            raise ClassificationError(
                f"{self.name}: no structured output (stop_reason={response.stop_reason!r})"
            )
        # Hand the rest of the pipeline the plain contract type, not the
        # knowledge-narrowed subclass used to constrain generation.
        return RiskClassifierOutput.model_validate(parsed.model_dump())
