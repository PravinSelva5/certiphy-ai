# certiphy-ai

MCP server for EU AI Act compliance evaluation of physical AI systems — robots, autonomous vehicles, industrial automation. Agent-first: a deterministic orchestrator dispatches a Claude-backed risk classifier, then hands its typed output to a compliance assessor that routes the obligations that follow.

**Status:** gate met. Two subagents joined by a typed dependency edge, a deterministic orchestrator, and both locked demo systems pinned as regression tests.

## What it does

Describe a system. Get back its risk tier, the legal route, and every obligation with a citation.

| | Highway Pilot L3 | Logistics Humanoid |
| --- | --- | --- |
| Risk tier | High-risk, Article 6(1) | High-risk, Article 6(1) |
| Annex I act | Reg. (EU) 2019/2144, vehicle type-approval (Section B) | Reg. (EU) 2023/1230, machinery (Section B) |
| AI Act requirements, Arts. 9–15 | Via type-approval acts, not directly | Via Machinery Regulation Annex III delegated acts, not directly |
| Legal requirements routed | 5 | 4 |
| Technical standards routed | 2 | 3 |

Same tier, same section, different sectoral routes. Article 2(2) applies only a handful of AI Act articles directly to Section B products, so the requirements arrive through each sector's own legislation. Reg. (EU) 2026/1744 moved the Machinery Regulation from Section A to Section B, so the humanoid now takes this route too. The system encodes that as data. Details in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## What's committed

| Layer | State | What it is |
| --- | --- | --- |
| Typed contracts (`subagents/base.py`, `vocabulary.py`) | **Committed** | Frozen Pydantic I/O; generic `Subagent[TInput, TOutput]`; typed handoff via `ComplianceAssessorInput.from_classification()` |
| Knowledge (`knowledge/eu_ai_act.json`) | **Committed** | Obligation sets, all five tiers, Annex I Sections A and B, two Annex I acts, all eight Annex III areas. Validated on load |
| `RiskClassifier` | **Committed** | Claude with structured output; schema generated from the knowledge file; refusal fallback |
| `ComplianceAssessor` | **Committed** | Deterministic obligation routing over versioned knowledge |
| Orchestrator | **Committed** | Exhaustive routing on `risk_tier`; human-review policy on typed fields |
| MCP `evaluate_compliance` tool | **Committed** | End-to-end evaluation, JSON result |
| `sim_to_real_evaluator`, `audit_reporter` | Stub | Not wired into the orchestrator |

## Design rationale

Three constraints shape the system:

1. **Orchestrator stays deterministic.** It reads typed fields and routes. It does not call the model.
2. **LLM calls live inside one subagent.** The classifier reasons; the assessor looks up. Composition is checkable at the type boundary.
3. **Knowledge is data.** A regime's obligations live in JSON, and the classifier's output schema is generated from it, so the model can only name acts the knowledge base holds. A second regime is a knowledge-file change, not a rewrite.

The load-bearing edge is `risk_classifier → compliance_assessor`. That topology, classify by risk tier and then route obligations, is what most tiered AI regimes share. The EU AI Act is the first instantiation. The same pattern with a swapped knowledge file extends to OSFI Guideline E-23, ISO 26262 / ISO 21448, dual-use safety cases, and UK AISI-style evaluation frameworks.

## Definition of done

| Gate item | Evidence |
| --- | --- |
| A fixed fixture enters and exits the type system cleanly | `tests/test_demos.py`, both locked demos |
| Classifier output is validated with no coercion on failure | `tests/test_risk_classifier.py` |
| Output carries `risk_tier`, `applicable_pathway`, `annex_i_act`, `reasoning`, `confidence` | `RiskClassifierOutput` |
| Handoff only through `ComplianceAssessorInput.from_classification()` | `tests/test_orchestrator.py` |
| Deterministic orchestrator routing | `tests/test_orchestrator.py` |
| Architecture document | [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) |

## Layout

```
src/governance_mcp/
  server.py                # MCP entry + evaluate_compliance tool
  vocabulary.py            # shared terms: RiskTier, Obligation
  orchestrator/            # deterministic routing + review policy
  subagents/
    base.py                # typed contracts
    risk_classifier.py     # the one model call
    compliance_assessor.py # deterministic obligation routing
    sim_to_real_evaluator.py  # stub
    audit_reporter.py         # stub
  knowledge/
    __init__.py            # typed loader, validated on load
    eu_ai_act.json         # the regime, as data
docs/
  ARCHITECTURE.md
tests/                     # offline suite + opt-in live test
```

## Install

Requires Python 3.11 or newer.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env   # set ANTHROPIC_API_KEY
```

## Run

```bash
governance-mcp
```

To use it from Claude Code:

```bash
claude mcp add certiphy-ai -- /absolute/path/to/certiphy-ai/.venv/bin/governance-mcp
```

Then ask Claude to evaluate a system, for example a Level 3 highway pilot in a passenger car.

## Test

```bash
pytest                       # offline, no API calls
RUN_LIVE=1 pytest -m live -v # classifies both demos with Claude; costs a few cents
```

The offline suite replaces the model call with a recorded response and pins everything downstream of it. The live test checks what Claude actually returns for the two demos.

## Scope

Capability demonstration, not legal advice. High-risk application dates follow Regulation (EU) 2026/1744 (entered into force 27 Jul 2026): 2 Dec 2027 for Annex III systems and 2 Aug 2028 for Annex I systems.
