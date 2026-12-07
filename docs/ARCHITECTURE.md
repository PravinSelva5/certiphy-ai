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

Article 6(1) high-risk products get different obligations depending on whether
their sectoral legislation sits in Annex I Section A or Section B.

| | Highway Pilot L3 | Logistics Humanoid |
|---|---|---|
| Annex I act | Reg. (EU) 2019/2144, vehicle type-approval | Reg. (EU) 2023/1230, machinery |
| Annex I section | B | B (moved from A by Reg. (EU) 2026/1744) |
| AI Act requirements (Arts. 9–15) | Not directly. Via type-approval acts | Not directly. Via delegated acts under Machinery Regulation Art. 8 |
| Conformity assessment | Vehicle type-approval | Machinery notified body, Art. 25(2) |
| Legal requirements routed | 5 | 4 |
| Technical standards routed | 2 | 3 |

Article 2(2) is why. As amended by Reg. (EU) 2026/1744, it means that for
products under Annex I Section B (vehicles, aviation, rail, marine equipment and
now machinery) only Article 6(1), Article 60a and Articles 102–112 apply
directly. Articles 57–59 apply only once the requirements are integrated into
the sectoral legislation. The AI Act's requirements are instead written into the
sectoral legislation: for vehicles through the type-approval acts, and for
machinery through delegated acts amending Annex III of Reg. (EU) 2023/1230,
which apply by 2 August 2028. Section A products get the requirements directly.
No act in the knowledge base sits in Section A any more, so that route is
defined but not exercised by a demo.

## Known ambiguities

The Section B route for machinery follows the consolidated text of
Reg. (EU) 2024/1689 as amended by Reg. (EU) 2026/1744. These points in that
text are unsettled. The knowledge file takes the position shown for each, and
they should be checked before anyone relies on the output.

| Provision | Ambiguity | Position taken |
|---|---|---|
| Annex I, as amended | 2026/1744 deleted Directive 2006/42/EC from Section A and added Reg. (EU) 2023/1230 to Section B. Machinery is still governed by the Directive until the Regulation applies in January 2027, and that Directive is now listed in neither section. Recital (42) of 2026/1744 says the reference was "moved … and updated", but no operative text covers the interim. | Machinery is modelled under 2023/1230 in Section B only. The practical effect is small, because Article 6(1) obligations apply from 2 August 2028. |
| Art. 111(2) | Article 2(2) now applies Article 111 directly to Section B products. Article 111(2) relieves high-risk systems placed on the market before Chapter III applies unless their design changes significantly. Chapter III does not apply directly to Section B products, so how this interacts with the Machinery Regulation's delegated acts is unclear. | Not routed as an obligation. |
| Arts. 57–59 | Article 2(2) applies the AI regulatory sandbox provisions to Section B products only "in so far as" the high-risk requirements have been integrated into the sectoral legislation. For machinery that depends on the delegated acts under Article 8 of Reg. (EU) 2023/1230, and the knowledge base does not track whether they have been adopted. | Not routed as an obligation. |
| Arts. 60a and 110 | Both apply directly to Section B products, but neither places a duty on the provider. Article 60a lets Member States adopt real-world testing frameworks, and Article 110 amends Directive (EU) 2020/1828 on representative actions. | Named in the Section B summary, not routed as obligations. |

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
- The evaluation harness (`evals/`) runs 23 adversarial descriptions and
  scores tier, legal route and Annex I act on the 16 with a settled label. The
  7 whose label is itself debatable are stored with NULL scores and reported as
  answer beside label. No live run exists yet: the packaged recordings restate
  the expected labels, so the offline run checks the pipeline, not Claude.
  Measuring the classifier needs `python -m governance_mcp.evals --live`, and
  `--live --record` saves those outputs for offline replay. Tests check scores
  against the recordings, never a fixed accuracy, so real misses keep CI green.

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
