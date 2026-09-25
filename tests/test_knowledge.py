"""The knowledge file is data, so it gets its own integrity tests."""

from __future__ import annotations

import pydantic
import pytest

from governance_mcp.knowledge import Knowledge
from governance_mcp.vocabulary import RiskTier


def test_every_tier_is_covered(knowledge):
    assert set(knowledge.tiers) == set(RiskTier.__args__)


def test_obligation_ids_are_unique(knowledge):
    all_ids = [o.id for o in knowledge.all_obligations()]
    assert len(all_ids) == len(set(all_ids))


def test_every_act_points_at_a_defined_section(knowledge):
    for act in knowledge.annex_i_acts.values():
        assert act.annex_i_section in knowledge.annex_i_sections


def test_standards_are_never_marked_as_law(knowledge):
    for obligation in knowledge.all_obligations():
        if obligation.source.startswith("ISO"):
            assert obligation.kind == "technical_standard", obligation.id


def test_annex_iii_lists_all_eight_areas(knowledge):
    assert [area.point for area in knowledge.annex_iii_areas] == list(range(1, 9))


def test_duplicate_ids_fail_on_load(knowledge):
    raw = knowledge.model_dump()
    raw["obligation_sets"]["general"].append(raw["obligation_sets"]["general"][0])
    with pytest.raises(pydantic.ValidationError, match="duplicate obligation id"):
        Knowledge.model_validate(raw)


def test_dangling_include_fails_on_load(knowledge):
    raw = knowledge.model_dump()
    raw["tiers"]["minimal"]["includes"].append("does_not_exist")
    with pytest.raises(pydantic.ValidationError, match="unknown obligation_sets"):
        Knowledge.model_validate(raw)
