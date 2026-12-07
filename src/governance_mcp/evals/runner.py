"""Push every evaluation case through the real orchestrator and score the result.

Offline mode replays recorded classifications through the real classifier
parsing, orchestrator and assessor, so it costs nothing and runs in CI. Live
mode calls Claude, is opt-in through --live, and can save what it got back as
the new recordings with --record.

    python -m governance_mcp.evals                     # offline
    python -m governance_mcp.evals --live              # calls Claude
    python -m governance_mcp.evals --live --record     # and saves the outputs
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sqlite3
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import anthropic
import pydantic

from governance_mcp.evals.cases import (
    RECORDINGS_FILE,
    CaseFile,
    EvalCase,
    LegalRoute,
    Recording,
    RecordingFile,
    legal_route,
    load_cases,
    load_recordings,
)
from governance_mcp.evals.store import CaseResult, ResultSource, run_query, write_run
from governance_mcp.knowledge import Knowledge, load_knowledge
from governance_mcp.orchestrator import EvaluationResult, Orchestrator
from governance_mcp.subagents import ComplianceAssessor, RiskClassifier
from governance_mcp.subagents.base import RiskClassifierOutput
from governance_mcp.subagents.risk_classifier import DEFAULT_MODEL, ClassificationError

__all__ = [
    "RecordedClient",
    "evaluate_case",
    "main",
    "observed_route",
    "recordings_from",
    "run_live",
    "run_offline",
    "write_recordings",
]

# Failures that belong to one case and are stored with it rather than aborting
# the run. Anything else is a bug in the harness or the pipeline and is raised.
_CASE_FAILURES = (ClassificationError, pydantic.ValidationError, anthropic.APIError)


class _RecordedMessages:
    """Stands in for client.beta.messages and returns one recorded classification.

    The payload is validated through the knowledge-narrowed output model the
    classifier passes in, exactly as a live structured-output response would be.
    """

    def __init__(self, classification: RiskClassifierOutput) -> None:
        self._payload = classification.model_dump(mode="json")

    async def parse(self, **kwargs: Any) -> SimpleNamespace:
        parsed = kwargs["output_format"].model_validate(self._payload)
        return SimpleNamespace(stop_reason="end_turn", parsed_output=parsed)


class RecordedClient:
    """An offline Anthropic client that replays a single recorded classification."""

    def __init__(self, classification: RiskClassifierOutput) -> None:
        self.beta = SimpleNamespace(messages=_RecordedMessages(classification))


def observed_route(result: EvaluationResult, knowledge: Knowledge) -> LegalRoute:
    """The legal route the pipeline actually took, read from its output.

    The tier comes from the orchestrator's disposition and the assessor's
    applicable article rather than from the classification, so a routing bug
    downstream of the classifier shows up as a route error.
    """
    if result.disposition == "halted_prohibited":
        return "article_5"
    if result.assessment is None:
        raise ValueError(f"{result.system_name}: routed without an assessment")
    tier_by_article = {entry.article: tier for tier, entry in knowledge.tiers.items()}
    tier = tier_by_article[result.assessment.applicable_article]
    return legal_route(tier, result.classification.annex_i_act, knowledge)


async def evaluate_case(
    orchestrator: Orchestrator,
    case: EvalCase,
    knowledge: Knowledge,
    source: ResultSource,
) -> CaseResult:
    """Run one case and compare what came out with its expected label."""
    pending = CaseResult(
        case_id=case.id,
        category=case.category,
        debatable=case.debatable is not None,
        source=source,
        expected_tier=case.expected.risk_tier,
        expected_route=case.expected.legal_route,
        expected_act=case.expected.annex_i_act,
    )
    try:
        result = await orchestrator.evaluate(case.profile)
    except _CASE_FAILURES as exc:
        return pending.model_copy(update={"error": f"{type(exc).__name__}: {exc}"})

    classification = result.classification
    return pending.model_copy(
        update={
            "observed_tier": classification.risk_tier,
            "observed_route": observed_route(result, knowledge),
            "observed_act": classification.annex_i_act,
            "confidence": classification.confidence,
            "requires_human_review": result.requires_human_review,
            "classification": classification,
        }
    )


def _offline_orchestrator(recording: Recording, knowledge: Knowledge) -> Orchestrator:
    client = cast(anthropic.AsyncAnthropic, RecordedClient(recording.classification))
    return Orchestrator(
        classifier=RiskClassifier(client, knowledge=knowledge),
        assessor=ComplianceAssessor(knowledge=knowledge),
    )


async def run_offline(
    cases: CaseFile, recordings: RecordingFile, knowledge: Knowledge
) -> list[CaseResult]:
    """Replay each case's recorded classification through the real pipeline."""
    missing = [case.id for case in cases.cases if case.id not in recordings.recordings]
    if missing:
        raise ValueError(f"no recorded classification for: {missing}")

    results: list[CaseResult] = []
    for case in cases.cases:
        recording = recordings.recordings[case.id]
        orchestrator = _offline_orchestrator(recording, knowledge)
        results.append(await evaluate_case(orchestrator, case, knowledge, recording.source))
    return results


async def run_live(
    cases: CaseFile,
    knowledge: Knowledge,
    *,
    client: anthropic.AsyncAnthropic | None = None,
    model: str = DEFAULT_MODEL,
    concurrency: int = 4,
) -> list[CaseResult]:
    """Classify each case with Claude. Results keep the case file's order."""
    orchestrator = Orchestrator(
        classifier=RiskClassifier(client, model=model, knowledge=knowledge),
        assessor=ComplianceAssessor(knowledge=knowledge),
    )
    gate = asyncio.Semaphore(concurrency)

    async def one(case: EvalCase) -> CaseResult:
        async with gate:
            return await evaluate_case(orchestrator, case, knowledge, "live")

    return list(await asyncio.gather(*(one(case) for case in cases.cases)))


def recordings_from(
    results: Sequence[CaseResult], *, model: str, previous: RecordingFile
) -> RecordingFile:
    """Merge live classifications into the recordings as captured outputs.

    A case that errored keeps its previous recording, so one bad call cannot
    leave the offline suite without a recording to replay.
    """
    now = datetime.now(UTC)
    merged = dict(previous.recordings)
    for result in results:
        if result.classification is not None:
            merged[result.case_id] = Recording(
                source="captured",
                model=model,
                captured_at=now.isoformat(timespec="seconds"),
                classification=result.classification,
            )
    return RecordingFile(version=now.date().isoformat(), recordings=merged)


def write_recordings(path: Path, recordings: RecordingFile) -> None:
    path.write_text(json.dumps(recordings.model_dump(mode="json"), indent=2) + "\n", "utf-8")


def _packaged_recordings_path() -> Path:
    return Path(str(resources.files("governance_mcp.evals").joinpath(RECORDINGS_FILE)))


def _print_rows(title: str, rows: list[sqlite3.Row]) -> None:
    print(f"\n{title}")
    if not rows:
        print("  (none)")
        return
    columns = rows[0].keys()
    cells = [[("" if row[c] is None else str(row[c])) for c in columns] for row in rows]
    widths = [max(len(c), *(len(r[i]) for r in cells)) for i, c in enumerate(columns)]
    print("  " + "  ".join(c.ljust(w) for c, w in zip(columns, widths, strict=True)))
    for row_cells in cells:
        print("  " + "  ".join(v.ljust(w) for v, w in zip(row_cells, widths, strict=True)))


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m governance_mcp.evals",
        description="Run the certiphy-ai evaluation cases through the orchestrator.",
    )
    parser.add_argument("--db", type=Path, default=Path("evals.db"), help="SQLite file to append the run to")
    parser.add_argument("--live", action="store_true", help="classify with Claude (costs money)")
    parser.add_argument("--record", action="store_true", help="with --live, save outputs as the recordings")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="model for --live")
    parser.add_argument("--concurrency", type=int, default=4, help="parallel live calls")
    parser.add_argument("--cases", type=Path, default=None, help="case file (default: packaged)")
    parser.add_argument("--recordings", type=Path, default=None, help="recordings file (default: packaged)")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.record and not args.live:
        print("--record needs --live: only live outputs can be recorded.", file=sys.stderr)
        return 2

    knowledge = load_knowledge()
    cases = load_cases(args.cases)
    recordings_path = args.recordings or _packaged_recordings_path()

    if args.live:
        from dotenv import load_dotenv

        load_dotenv()
        results = asyncio.run(
            run_live(cases, knowledge, model=args.model, concurrency=args.concurrency)
        )
    else:
        results = asyncio.run(run_offline(cases, load_recordings(recordings_path), knowledge))

    run_id = write_run(
        args.db,
        results,
        mode="live" if args.live else "offline",
        model=args.model if args.live else None,
        knowledge_version=knowledge.version,
        cases_version=cases.version,
    )
    if args.record:
        write_recordings(
            recordings_path,
            recordings_from(results, model=args.model, previous=load_recordings(recordings_path)),
        )
        print(f"Recorded {sum(r.classification is not None for r in results)} classifications to {recordings_path}")

    scored = sum(r.scored for r in results)
    print(
        f"Run {run_id}: {len(results)} cases ({scored} scored, {len(results) - scored} debatable and unscored), "
        f"{'live' if args.live else 'offline'}, stored in {args.db}"
    )
    mirrored = sum(r.source == "mirrors_expected" for r in results)
    if mirrored:
        print(
            f"Note: {mirrored} of {len(results)} recordings restate the expected label. "
            "Their accuracy checks the pipeline, not the model."
        )
    # Misses are reported, never turned into a failing exit status: the run
    # succeeded if every case went through the pipeline and was stored.
    _print_rows("Headline accuracy (settled cases only)", run_query(args.db, "accuracy_by_category"))
    _print_rows("Misclassifications (settled cases)", run_query(args.db, "misclassifications"))
    _print_rows("Route errors (settled cases)", run_query(args.db, "route_errors"))
    _print_rows("Debatable cases (unscored: model answer vs label)", run_query(args.db, "debatable_answers"))
    return 0
