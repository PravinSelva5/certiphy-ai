"""Live classification of the locked demos against the Claude API.

Skipped unless RUN_LIVE=1. Costs a few cents per run. Needs credentials:
ANTHROPIC_API_KEY in .env, or an `ant auth login` profile.

    RUN_LIVE=1 pytest -m live -v
"""

from __future__ import annotations

import os

import pytest
from dotenv import load_dotenv

from governance_mcp.subagents import RiskClassifier
from governance_mcp.subagents.base import RiskClassifierInput
from tests.support import HUMANOID_LOGISTICS, L3_HIGHWAY_PILOT

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.environ.get("RUN_LIVE") != "1", reason="set RUN_LIVE=1 to call the Claude API"),
]


@pytest.mark.parametrize(
    ("demo", "expected_act"),
    [
        (L3_HIGHWAY_PILOT, "reg_2019_2144_vehicle_gsr"),
        (HUMANOID_LOGISTICS, "reg_2023_1230_machinery"),
    ],
    ids=["l3_highway_pilot", "humanoid_logistics"],
)
async def test_live_classification(demo, expected_act, knowledge):
    load_dotenv()
    output = await RiskClassifier(knowledge=knowledge).execute(
        RiskClassifierInput.from_profile(demo.profile)
    )
    print(f"\n{demo.profile.name}: {output.model_dump_json(indent=2)}")

    assert output.risk_tier == "high_risk_annex_i"
    assert output.annex_i_act == expected_act
