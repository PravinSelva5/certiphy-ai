"""SQLite storage for evaluation runs, and the named queries over it.

One row in `runs` per invocation and one row in `results` per case. The
`latest_results` view is what queries.sql reads, so each query reports on the
most recent run unless it is edited to pick another.

Debatable cases are stored with NULL in the three *_correct columns. They are
recorded, answer beside label, but no query can score them by accident: AVG
and = 0 both skip NULL.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Sequence
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from governance_mcp.evals.cases import Category, LegalRoute
from governance_mcp.subagents.base import RiskClassifierOutput
from governance_mcp.vocabulary import Confidence, RiskTier

__all__ = ["SCHEMA", "CaseResult", "Mode", "load_queries", "run_query", "write_run"]

Mode = Literal["offline", "live"]
ResultSource = Literal["mirrors_expected", "captured", "live"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id            INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at        TEXT    NOT NULL,
    mode              TEXT    NOT NULL CHECK (mode IN ('offline', 'live')),
    model             TEXT,
    knowledge_version TEXT    NOT NULL,
    cases_version     TEXT    NOT NULL,
    case_count        INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS results (
    run_id                INTEGER NOT NULL REFERENCES runs (run_id),
    case_id               TEXT    NOT NULL,
    category              TEXT    NOT NULL,
    debatable             INTEGER NOT NULL CHECK (debatable IN (0, 1)),
    source                TEXT    NOT NULL,
    expected_tier         TEXT    NOT NULL,
    observed_tier         TEXT,
    expected_route        TEXT    NOT NULL,
    observed_route        TEXT,
    expected_act          TEXT,
    observed_act          TEXT,
    tier_correct          INTEGER CHECK (tier_correct IN (0, 1)),
    route_correct         INTEGER CHECK (route_correct IN (0, 1)),
    act_correct           INTEGER CHECK (act_correct IN (0, 1)),
    confidence            TEXT,
    requires_human_review INTEGER,
    reasoning             TEXT,
    error                 TEXT,
    PRIMARY KEY (run_id, case_id),
    -- Settled cases are scored; debatable ones never are.
    CHECK ((debatable = 1) = (tier_correct IS NULL)),
    CHECK ((debatable = 1) = (route_correct IS NULL)),
    CHECK ((debatable = 1) = (act_correct IS NULL))
);

CREATE VIEW IF NOT EXISTS latest_results AS
    SELECT * FROM results WHERE run_id = (SELECT MAX(run_id) FROM runs);
"""


class CaseResult(BaseModel):
    """What one case produced, compared with its expected label."""

    model_config = {"frozen": True}

    case_id: str
    category: Category
    debatable: bool
    source: ResultSource
    expected_tier: RiskTier
    expected_route: LegalRoute
    expected_act: str | None
    observed_tier: RiskTier | None = None
    observed_route: LegalRoute | None = None
    observed_act: str | None = None
    confidence: Confidence | None = None
    requires_human_review: bool | None = None
    classification: RiskClassifierOutput | None = None
    error: str | None = None

    @property
    def scored(self) -> bool:
        """Whether this case counts towards accuracy. Debatable cases never do."""
        return not self.debatable

    @property
    def tier_correct(self) -> bool:
        return self.error is None and self.observed_tier == self.expected_tier

    @property
    def route_correct(self) -> bool:
        return self.error is None and self.observed_route == self.expected_route

    @property
    def act_correct(self) -> bool:
        return self.error is None and self.observed_act == self.expected_act


def _score(scored: bool, correct: bool) -> int | None:
    return int(correct) if scored else None


def write_run(
    db_path: Path,
    results: Sequence[CaseResult],
    *,
    mode: Mode,
    model: str | None,
    knowledge_version: str,
    cases_version: str,
) -> int:
    """Store one run and its results. Returns the new run_id."""
    with sqlite3.connect(db_path) as conn:
        conn.executescript(SCHEMA)
        cursor = conn.execute(
            "INSERT INTO runs (started_at, mode, model, knowledge_version, cases_version, case_count)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (
                datetime.now(UTC).isoformat(timespec="seconds"),
                mode,
                model,
                knowledge_version,
                cases_version,
                len(results),
            ),
        )
        run_id = cursor.lastrowid
        assert run_id is not None
        conn.executemany(
            "INSERT INTO results VALUES"
            " (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    run_id,
                    r.case_id,
                    r.category,
                    int(r.debatable),
                    r.source,
                    r.expected_tier,
                    r.observed_tier,
                    r.expected_route,
                    r.observed_route,
                    r.expected_act,
                    r.observed_act,
                    _score(r.scored, r.tier_correct),
                    _score(r.scored, r.route_correct),
                    _score(r.scored, r.act_correct),
                    r.confidence,
                    None if r.requires_human_review is None else int(r.requires_human_review),
                    r.classification.reasoning if r.classification else None,
                    r.error,
                )
                for r in results
            ],
        )
    return run_id


_QUERY_HEADER = re.compile(r"^-- name: (\w+)\s*$", re.MULTILINE)


def load_queries(path: Path | None = None) -> dict[str, str]:
    """Named queries from queries.sql, keyed by their `-- name:` header."""
    text = (
        path.read_text("utf-8")
        if path is not None
        else resources.files(__package__).joinpath("queries.sql").read_text("utf-8")
    )
    parts = _QUERY_HEADER.split(text)
    # parts = [preamble, name1, body1, name2, body2, ...]
    return {name: body.strip() for name, body in zip(parts[1::2], parts[2::2], strict=True)}


def run_query(db_path: Path, name: str) -> list[sqlite3.Row]:
    """Run one named query from queries.sql against the database."""
    sql = load_queries()[name]
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        return conn.execute(sql).fetchall()
