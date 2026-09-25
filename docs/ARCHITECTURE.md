# Architecture

certiphy-ai classifies a physical AI system under the EU AI Act and routes the
obligations that follow. One subagent calls the model. Everything after that
classification is deterministic, typed, and reproducible from a versioned
knowledge file.

## Topology

```mermaid
flowchart LR
    P[SystemProfile] --> O{Orchestrator<br/>deterministic}
    O -- "RiskClassifierInput.from_profile" --> RC[RiskClassifier<br/>calls Claude]
    RC -- RiskClassifierOutput --> O
    O -- prohibited --> H[Halt<br/>human review]
    O -- "every other tier<br/>ComplianceAssessorInput.from_classification" --> CA[ComplianceAssessor<br/>deterministic]
    CA -- ComplianceAssessorOutput --> O
    O --> R[EvaluationResult]
    K[(eu_ai_act.json)] -. output schema + prompt .-> RC
    K -. obligations .-> CA
```

## The load-bearing edge

`risk_classifier → compliance_assessor` is a real data dependency, not a
dispatch. The assessor's input can only be built by
`ComplianceAssessorInput.from_classification()`, and what it routes depends on
three fields the classifier produced: `risk_tier`, `annex_i_act`, and, through
the orchestrator's review policy, `confidence`. Change the classification and
the obligation set changes with it.

## Where the model is, and where it isn't

| Component | Calls the model | Why |
|---|---|---|
| `RiskClassifier` | Yes | Reading a free-text system description against legal criteria is judgment. |
| `Orchestrator` | No | It routes on typed fields. Branches are exhaustive over `RiskTier`, so a new tier is a type error until it is handled. |
| `ComplianceAssessor` | No | Obligations are a lookup over versioned knowledge. Determinism here is what makes the output auditable. |

The model is confined to the one step that needs it. Every other step can be
tested without it, and is.

## Routing

| Classifier says | Orchestrator does |
|---|---|
| `prohibited` | Halts. Nothing is routed, because the system may not be placed on the market. |
| `high_risk_annex_i`, `high_risk_annex_iii`, `limited`, `minimal` | Hands the classification to the assessor, which routes that tier's obligations. |

Human review is a separate, deterministic policy. A result goes to a human when:

- the tier is `prohibited`, whatever the confidence;
- the classifier reports `low` confidence;
- the tier is high-risk and confidence is below `high`;
- the assessor reports a knowledge gap.

Every reason is recorded in `review_reasons`. `requires_human_review` is derived
from it, never set independently.

## Knowledge and reasoning

Three layers, one direction of dependency:

- **`vocabulary.py`** defines the shared terms: `RiskTier`, `Obligation`,
  `ObligationKind`, `Confidence`.
- **`knowledge/`** loads a regime from JSON into typed, frozen models and
  validates it on load. Every tier must be present, obligation IDs must be
  unique, and every referenced obligation set must exist. A malformed knowledge
  file fails at startup, not mid-evaluation. Knowledge depends only on the
  vocabulary.
- **`subagents/`** read knowledge. Knowledge never reads subagents.

The classifier is generated from knowledge too. Its structured-output schema
narrows `annex_i_act` to the keys defined in the JSON, and its system prompt
lists those acts and the Annex III areas. The model therefore cannot name an act
the knowledge base doesn't hold. Adding an act to the JSON widens the schema
without a code change.

## One tier, two legal routes

Both demo systems classify as Article 6(1) high-risk. They still get different
obligations, because the AI Act reaches them by different routes.

| | Highway Pilot L3 | Logistics Humanoid |
|---|---|---|
| Annex I act | Reg. (EU) 2019/2144, vehicle type-approval | Reg. (EU) 2023/1230, machinery |
| Annex I section | B | A |
| AI Act requirements (Arts. 9–15) | Not directly. Via type-approval acts | Directly |
| Conformity assessment | Vehicle type-approval | Inside the machinery procedure, Art. 43(3) |
| Legal requirements routed | 5 | 15 |
| Technical standards routed | 2 | 3 |

Article 2(2) is why. For products under Annex I Section B, which covers vehicles,
aviation, rail and marine equipment, only Article 6(1), Articles 102–109 and
Article 112 apply directly. The AI Act's requirements are instead written into
the sectoral regulation's own delegated acts. Section A products, machinery
among them, get the requirements directly.

The rule lives in `annex_i_sections` in the knowledge file, not in code. The
assessor composes a tier's obligations with the section's and the act's, and the
data decides which sets apply.

## Failure behaviour

| Situation | Behaviour |
|---|---|
| Model output violates the schema or the contract | `pydantic.ValidationError`. No coercion. |
| Model declines | Server-side refusal fallback retries on another model inside the same call. If the whole chain declines, `ClassificationRefused`. |
| No structured output, e.g. `max_tokens` | `ClassificationError` naming the stop reason. |
| High-risk under an Annex I act the knowledge base lacks | `annex_i_act` is null. Nothing sectoral is invented, a knowledge gap is recorded, and the result goes to a human. |

## Auditability

- Same classification against the same knowledge version yields the same
  obligations. `tests/test_demos.py` asserts it.
- Every result carries `knowledge_version`, the `route` it took, and the
  classifier's `reasoning`.
- Every obligation carries a citation and a `kind`: binding law, a technical
  standard, or a voluntary code. Standards are never presented as law.

## Not built, on purpose

- `sim_to_real_evaluator` and `audit_reporter` are stubs and are not wired into
  the orchestrator.
- One jurisdiction. A second is a knowledge file, but it is out of scope for this build.
- The offline suite pins the deterministic half of the pipeline. Whether Claude
  classifies the demos correctly is checked by `tests/test_live.py`, which calls
  the API and is skipped by default.
- An evaluation harness over adversarial and ambiguous descriptions is the next
  build item.

## Extension Path

The deterministic orchestrator and the typed `RiskClassifier → ComplianceAssessor`
handoff edge form a pattern that generalizes across any regulatory regime sharing
the same shape: a tier-based risk taxonomy plus an obligation lookup keyed by
sector or article. The current build instantiates this pattern for the EU AI Act
(Article 6(1)(a) + Annex I automotive pathway). With a swapped or additional
`*.json` knowledge file and no code changes to subagents, the same topology
extends to:

- **OSFI Guideline E-23 (Canada, in force May 2027)** — enterprise model risk
  management for federally regulated financial institutions; materiality-tiered,
  obligations keyed by lifecycle stage.
- **ISO 26262 + ISO 21448 (SOTIF)** — functional safety and intended-functionality
  evidence for automotive AI; ASIL classification routes to specific work products.
- **Canadian Defence Industrial Strategy dual-use safety cases** — Uncrewed
  Systems designated a Tier 1 Sovereign Capability creates a parallel obligation
  structure under IDEaS and ITB frameworks.
- **UK AISI / EU AI Office model evaluation frameworks** — safety cases share the
  same classification → obligation routing shape.

This isn't a roadmap; it's a statement that the load-bearing value of the
architecture is the separation of knowledge (jurisdictional obligations) from
reasoning (subagent LLM calls). That separation is what makes multi-regime
extension a knowledge-file change rather than a code change.
