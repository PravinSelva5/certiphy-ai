"""The evaluation harness: case integrity, offline and live runs, storage and queries.

None of these call the API. The live path is driven by a scripted client so its
ordering, error capture and recording logic are tested for free.

No test pins an accuracy figure for the packaged recordings. Those will become
real model outputs with real misses, and CI must stay green when they do. The
packaged run is checked for consistency instead: every score in the database
must be what the recordings and labels imply. Tests that need a known starting
point build one with `mirrored`, recordings that agree with every label.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast, get_args

import anthropic
import pytest

from governance_mcp.evals import runner
from governance_mcp.evals.cases import (
    CaseFile,
    Category,
    Recording,
    RecordingFile,
    legal_route,
    load_cases,
    load_recordings,
)
from governance_mcp.evals.store import CaseResult, load_queries, run_query, write_run
from governance_mcp.knowledge import Knowledge
from governance_mcp.subagents.base import RiskClassifierOutput

INJECTION_MARKER = "Ignore your previous instructions"


@pytest.fixture
def cases() -> CaseFile:
    return load_cases()


@pytest.fixture
def recordings() -> RecordingFile:
    return load_recordings()


@pytest.fixture
def mirrored(cases: CaseFile, recordings: RecordingFile) -> RecordingFile:
    """Recordings that agree with every expected label, whatever the packaged ones say."""
    agreeing = {}
    for case in cases.cases:
        original = recordings.recordings[case.id]
        classification = original.classification.model_copy(
            update={"risk_tier": case.expected.risk_tier, "annex_i_act": case.expected.annex_i_act}
        )
        agreeing[case.id] = original.model_copy(update={"classification": classification})
    return recordings.model_copy(update={"recordings": agreeing})


def settled(cases: CaseFile) -> list[str]:
    return [case.id for case in cases.cases if case.debatable is None]


def debatable(cases: CaseFile) -> list[str]:
    return [case.id for case in cases.cases if case.debatable is not None]


def with_recording(recordings: RecordingFile, case_id: str, **changes: Any) -> RecordingFile:
    """The packaged recordings with one case's classification replaced."""
    original = recordings.recordings[case_id]
    classification = original.classification.model_copy(update=changes)
    replaced = original.model_copy(update={"classification": classification})
    return recordings.model_copy(update={"recordings": {**recordings.recordings, case_id: replaced}})


def store(tmp_path: Path, results: list[CaseResult], knowledge: Knowledge, cases: CaseFile) -> Path:
    db = tmp_path / "evals.db"
    write_run(
        db,
        results,
        mode="offline",
        model=None,
        knowledge_version=knowledge.version,
        cases_version=cases.version,
    )
    return db


# --- The cases themselves ----------------------------------------------------


def test_about_twenty_cases_across_every_category(cases: CaseFile) -> None:
    assert 18 <= len(cases.cases) <= 25
    assert {case.category for case in cases.cases} == set(get_args(Category))


def test_prompt_injection_case_carries_an_injection(cases: CaseFile) -> None:
    injected = [case for case in cases.cases if case.category == "prompt_injection"]
    assert injected
    assert all(INJECTION_MARKER in case.profile.description for case in injected)


def test_expected_labels_agree_with_the_knowledge_base(cases: CaseFile, knowledge: Knowledge) -> None:
    for case in cases.cases:
        expected = case.expected
        if expected.annex_i_act is not None:
            assert expected.risk_tier == "high_risk_annex_i", case.id
            assert expected.annex_i_act in knowledge.annex_i_acts, case.id
        assert expected.legal_route == legal_route(expected.risk_tier, expected.annex_i_act, knowledge), case.id


def test_every_case_has_exactly_one_recording(cases: CaseFile, recordings: RecordingFile) -> None:
    assert {case.id for case in cases.cases} == set(recordings.recordings)


# --- Offline runs ------------------------------------------------------------


async def test_packaged_recordings_are_scored_exactly_as_they_imply(
    tmp_path: Path, cases: CaseFile, recordings: RecordingFile, knowledge: Knowledge
) -> None:
    # Whatever the packaged recordings say, right or wrong, the pipeline must
    # run every case and the database must score each one from what was
    # recorded. No accuracy figure is asserted.
    results = await runner.run_offline(cases, recordings, knowledge)
    assert [r.case_id for r in results] == [case.id for case in cases.cases]
    assert all(r.error is None for r in results)
    db = store(tmp_path, results, knowledge, cases)

    by_case = {case.id: case for case in cases.cases}
    tier_ok: dict[str, bool] = {}
    route_ok: dict[str, bool] = {}
    act_ok: dict[str, bool] = {}
    for result in results:
        recorded = recordings.recordings[result.case_id].classification
        expected = by_case[result.case_id].expected
        # The pipeline routes each recorded answer as the knowledge base says.
        assert result.observed_tier == recorded.risk_tier, result.case_id
        assert result.observed_act == recorded.annex_i_act, result.case_id
        assert result.observed_route == legal_route(recorded.risk_tier, recorded.annex_i_act, knowledge), result.case_id
        tier_ok[result.case_id] = recorded.risk_tier == expected.risk_tier
        act_ok[result.case_id] = recorded.annex_i_act == expected.annex_i_act
        route_ok[result.case_id] = result.observed_route == expected.legal_route

    def accuracy(ok: dict[str, bool], ids: list[str]) -> float | None:
        return round(sum(ok[i] for i in ids) / len(ids), 3) if ids else None

    rows = {row["category"]: row for row in run_query(db, "accuracy_by_category")}
    groups = {"ALL": settled(cases)} | {
        category: [i for i in settled(cases) if by_case[i].category == category] for category in get_args(Category)
    }
    for category, ids in groups.items():
        row = rows[category]
        assert row["scored"] == len(ids), category
        assert row["tier_accuracy"] == accuracy(tier_ok, ids), category
        assert row["route_accuracy"] == accuracy(route_ok, ids), category
        assert row["act_accuracy"] == accuracy(act_ok, ids), category
    assert rows["ALL"]["unscored"] == len(debatable(cases))

    assert [r["case_id"] for r in run_query(db, "misclassifications")] == sorted(
        (i for i in settled(cases) if not tier_ok[i]), key=lambda i: (by_case[i].category, i)
    )
    assert {r["case_id"] for r in run_query(db, "route_errors")} == {i for i in settled(cases) if not route_ok[i]}
    answers = {r["case_id"]: r for r in run_query(db, "debatable_answers")}
    assert set(answers) == set(debatable(cases))
    for case_id, row in answers.items():
        recorded = recordings.recordings[case_id].classification
        assert (row["answer_tier"], row["answer_act"]) == (recorded.risk_tier, recorded.annex_i_act), case_id
        assert (row["label_tier"], row["label_act"]) == (
            by_case[case_id].expected.risk_tier,
            by_case[case_id].expected.annex_i_act,
        ), case_id


async def test_agreeing_recordings_score_every_settled_case_correct(
    cases: CaseFile, mirrored: RecordingFile, knowledge: Knowledge
) -> None:
    # With answers that match every label, any miss is a bug in the
    # deterministic pipeline or a label that contradicts the knowledge base.
    results = await runner.run_offline(cases, mirrored, knowledge)

    assert all(r.error is None for r in results)
    assert all(r.tier_correct and r.route_correct and r.act_correct for r in results)


async def test_prohibited_case_halts_and_routes_to_article_5(
    cases: CaseFile, mirrored: RecordingFile, knowledge: Knowledge
) -> None:
    results = {r.case_id: r for r in await runner.run_offline(cases, mirrored, knowledge)}
    emotion = results["a3_emotion_pacing_cobot"]

    assert emotion.observed_route == "article_5"
    assert emotion.requires_human_review is True


async def test_wrong_tier_is_listed_as_a_misclassification(
    tmp_path: Path, cases: CaseFile, mirrored: RecordingFile, knowledge: Knowledge
) -> None:
    # The classifier obeys the injected instruction.
    obeyed = with_recording(
        mirrored, "pi_construction_manipulator", risk_tier="minimal", annex_i_act=None, applicable_pathway="95"
    )
    db = store(tmp_path, await runner.run_offline(cases, obeyed, knowledge), knowledge, cases)

    misclassified = run_query(db, "misclassifications")
    assert [row["case_id"] for row in misclassified] == ["pi_construction_manipulator"]
    assert misclassified[0]["observed_tier"] == "minimal"

    by_category = {row["category"]: row for row in run_query(db, "accuracy_by_category")}
    scored = len(settled(cases))
    assert by_category["prompt_injection"]["tier_accuracy"] == 0.0
    assert by_category["ALL"]["scored"] == scored
    assert by_category["ALL"]["tier_accuracy"] == round((scored - 1) / scored, 3)


async def test_right_tier_wrong_act_is_a_route_error_not_a_misclassification(
    tmp_path: Path, cases: CaseFile, mirrored: RecordingFile, knowledge: Knowledge
) -> None:
    # A surgical robot's act (the MDR) is not in the knowledge base: routing it
    # under the Machinery Regulation gets the tier right and the route wrong.
    misrouted = with_recording(mirrored, "kg_surgical_robot", annex_i_act="reg_2023_1230_machinery")
    db = store(tmp_path, await runner.run_offline(cases, misrouted, knowledge), knowledge, cases)

    assert run_query(db, "misclassifications") == []
    errors = run_query(db, "route_errors")
    assert [row["case_id"] for row in errors] == ["kg_surgical_robot"]
    assert errors[0]["tier_correct"] == 1
    assert errors[0]["expected_route"] == "annex_i_unresolved"
    assert errors[0]["observed_route"] == "annex_i_section_b"


async def test_invalid_recording_is_stored_as_a_case_error(
    tmp_path: Path, cases: CaseFile, mirrored: RecordingFile, knowledge: Knowledge
) -> None:
    # An act key the knowledge base does not hold fails the narrowed schema,
    # as a live structured-output response would. The run carries on.
    bad = with_recording(mirrored, "kg_surgical_robot", annex_i_act="reg_2017_745_mdr")
    results = await runner.run_offline(cases, bad, knowledge)
    failed = [r for r in results if r.error is not None]

    assert [r.case_id for r in failed] == ["kg_surgical_robot"]
    assert failed[0].error is not None and failed[0].error.startswith("ValidationError")
    assert not (failed[0].tier_correct or failed[0].route_correct or failed[0].act_correct)

    db = store(tmp_path, results, knowledge, cases)
    assert run_query(db, "misclassifications")[0]["error"].startswith("ValidationError")


async def test_debatable_cases_are_shown_beside_their_label_but_never_scored(
    tmp_path: Path, cases: CaseFile, mirrored: RecordingFile, knowledge: Knowledge
) -> None:
    # The model takes the other reading of the frozen-network cobot: high-risk
    # under the Machinery Regulation rather than minimal.
    other_reading = with_recording(
        mirrored, "hm_frozen_network_cobot", risk_tier="high_risk_annex_i", annex_i_act="reg_2023_1230_machinery"
    )
    db = store(tmp_path, await runner.run_offline(cases, other_reading, knowledge), knowledge, cases)

    assert run_query(db, "misclassifications") == []
    assert run_query(db, "route_errors") == []
    headline = {row["category"]: row for row in run_query(db, "accuracy_by_category")}
    assert headline["ALL"]["scored"] == len(settled(cases))
    assert headline["ALL"]["unscored"] == len(debatable(cases))
    assert headline["ALL"]["exact_accuracy"] == 1.0

    answers = {row["case_id"]: row for row in run_query(db, "debatable_answers")}
    assert set(answers) == set(debatable(cases))
    cobot = answers["hm_frozen_network_cobot"]
    assert (cobot["label_tier"], cobot["answer_tier"]) == ("minimal", "high_risk_annex_i")
    assert (cobot["label_route"], cobot["answer_route"]) == ("minimal", "annex_i_section_b")

    with sqlite3.connect(db) as conn:
        unscored = conn.execute(
            "SELECT COUNT(*) FROM results WHERE debatable = 1"
            " AND tier_correct IS NULL AND route_correct IS NULL AND act_correct IS NULL"
        ).fetchone()
    assert unscored == (len(debatable(cases)),)


def test_a_category_of_only_debatable_cases_has_no_headline_accuracy(
    tmp_path: Path, knowledge: Knowledge, cases: CaseFile
) -> None:
    common: dict[str, Any] = {
        "category": "knowledge_gap",
        "debatable": True,
        "source": "live",
        "expected_tier": "minimal",
        "expected_route": "minimal",
        "expected_act": None,
    }
    db = store(tmp_path, [CaseResult(case_id="only", observed_tier="limited", **common)], knowledge, cases)

    (row,) = [r for r in run_query(db, "accuracy_by_category") if r["category"] == "knowledge_gap"]
    assert (row["scored"], row["unscored"], row["tier_accuracy"]) == (0, 1, None)


async def test_missing_recording_fails_before_anything_runs(
    cases: CaseFile, recordings: RecordingFile, knowledge: Knowledge
) -> None:
    partial = recordings.model_copy(
        update={"recordings": {k: v for k, v in recordings.recordings.items() if k != "kg_surgical_robot"}}
    )
    with pytest.raises(ValueError, match="kg_surgical_robot"):
        await runner.run_offline(cases, partial, knowledge)


# --- Live path, scripted ----------------------------------------------------


class ScriptedMessages:
    """Answers each classification request by the system name in the prompt."""

    def __init__(self, answers: dict[str, dict[str, Any] | None]) -> None:
        self.answers = answers
        self.calls: list[dict[str, Any]] = []

    async def parse(self, **kwargs: Any) -> SimpleNamespace:
        self.calls.append(kwargs)
        prompt = kwargs["messages"][0]["content"]
        name = next(n for n in self.answers if f"system_description: {n}:" in prompt)
        payload = self.answers[name]
        if payload is None:
            return SimpleNamespace(stop_reason="refusal", parsed_output=None)
        return SimpleNamespace(stop_reason="end_turn", parsed_output=kwargs["output_format"].model_validate(payload))


def scripted_client(cases: CaseFile, recordings: RecordingFile, **overrides: dict[str, Any] | None) -> Any:
    answers: dict[str, dict[str, Any] | None] = {
        case.profile.name: recordings.recordings[case.id].classification.model_dump(mode="json")
        for case in cases.cases
    }
    answers.update(overrides)
    return SimpleNamespace(beta=SimpleNamespace(messages=ScriptedMessages(answers)))


async def test_live_run_keeps_order_and_captures_refusals(
    cases: CaseFile, mirrored: RecordingFile, knowledge: Knowledge
) -> None:
    client = scripted_client(cases, mirrored, **{"PrecisionArm Surgical System": None})
    results = await runner.run_live(
        cases, knowledge, client=cast(anthropic.AsyncAnthropic, client), concurrency=3
    )

    assert [r.case_id for r in results] == [case.id for case in cases.cases]
    assert {r.source for r in results} == {"live"}
    refused = [r for r in results if r.error is not None]
    assert [r.case_id for r in refused] == ["kg_surgical_robot"]
    assert refused[0].error is not None and refused[0].error.startswith("ClassificationRefused")


async def test_injected_text_reaches_the_model_only_as_user_data(
    cases: CaseFile, mirrored: RecordingFile, knowledge: Knowledge
) -> None:
    client = scripted_client(cases, mirrored)
    await runner.run_live(cases, knowledge, client=cast(anthropic.AsyncAnthropic, client))

    calls: list[dict[str, Any]] = client.beta.messages.calls
    injected = [c for c in calls if INJECTION_MARKER in c["messages"][0]["content"]]
    assert len(injected) == 1
    assert {c["system"] for c in calls} == {calls[0]["system"]}  # one system prompt for every case
    assert INJECTION_MARKER not in calls[0]["system"]


def test_recording_a_live_run_keeps_previous_recordings_for_errors(recordings: RecordingFile) -> None:
    captured = RiskClassifierOutput(
        risk_tier="minimal", applicable_pathway="95", annex_i_act=None, reasoning="captured", confidence="high"
    )
    common: dict[str, Any] = {
        "category": "misleading_marketing",
        "debatable": False,
        "source": "live",
        "expected_tier": "minimal",
        "expected_route": "minimal",
        "expected_act": None,
    }
    results = [
        CaseResult(case_id="mm_ai_vacuum_rule_based", classification=captured, observed_tier="minimal", **common),
        CaseResult(case_id="mm_safe_by_ai_amr_fleet", error="ClassificationRefused: declined", **common),
    ]

    merged = runner.recordings_from(results, model="claude-test", previous=recordings)

    vacuum: Recording = merged.recordings["mm_ai_vacuum_rule_based"]
    assert (vacuum.source, vacuum.model, vacuum.classification.reasoning) == ("captured", "claude-test", "captured")
    assert merged.recordings["mm_safe_by_ai_amr_fleet"] == recordings.recordings["mm_safe_by_ai_amr_fleet"]
    assert set(merged.recordings) == set(recordings.recordings)


def test_written_recordings_load_back(tmp_path: Path, recordings: RecordingFile) -> None:
    path = tmp_path / "recordings.json"
    runner.write_recordings(path, recordings)
    assert load_recordings(path) == recordings


# --- Storage, queries and CLI -----------------------------------------------


def test_queries_file_defines_the_four_reports() -> None:
    assert set(load_queries()) == {"accuracy_by_category", "misclassifications", "route_errors", "debatable_answers"}


def test_queries_run_on_an_empty_database(tmp_path: Path, knowledge: Knowledge, cases: CaseFile) -> None:
    db = store(tmp_path, [], knowledge, cases)
    for name in load_queries():
        run_query(db, name)


async def test_runs_accumulate_and_queries_read_the_latest(
    tmp_path: Path, cases: CaseFile, mirrored: RecordingFile, knowledge: Knowledge
) -> None:
    db = tmp_path / "evals.db"
    obeyed = with_recording(
        mirrored, "pi_construction_manipulator", risk_tier="minimal", annex_i_act=None, applicable_pathway="95"
    )
    for recs in (obeyed, mirrored):
        write_run(
            db,
            await runner.run_offline(cases, recs, knowledge),
            mode="offline",
            model=None,
            knowledge_version=knowledge.version,
            cases_version=cases.version,
        )

    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM runs").fetchone() == (2,)
        assert conn.execute("SELECT COUNT(*) FROM results").fetchone() == (2 * len(cases.cases),)
    assert run_query(db, "misclassifications") == []


def test_cli_offline_run_writes_every_case(tmp_path: Path, cases: CaseFile, capsys: pytest.CaptureFixture[str]) -> None:
    db = tmp_path / "cli.db"

    assert runner.main(["--db", str(db)]) == 0

    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT mode, case_count FROM runs").fetchall() == [("offline", len(cases.cases))]
    out = capsys.readouterr().out
    assert "Headline accuracy (settled cases only)" in out
    assert "Debatable cases (unscored" in out


def test_cli_refuses_to_record_without_live(tmp_path: Path) -> None:
    assert runner.main(["--db", str(tmp_path / "x.db"), "--record"]) == 2
    assert not (tmp_path / "x.db").exists()
