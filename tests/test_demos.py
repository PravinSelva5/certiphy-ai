"""The locked demo systems as regression fixtures.

The model call is replaced by a recorded response, so these tests pin the
deterministic half of the pipeline: given this classification, exactly these
obligations are routed. tests/test_live.py checks what Claude actually returns.

Both demos are Article 6(1) high-risk and, since Regulation (EU) 2026/1744
moved the Machinery Regulation to Annex I Section B, both sit in Section B.
Article 2(2) therefore applies none of the AI Act's high-risk requirements to
either directly; they arrive through different sectoral acts.
"""

from __future__ import annotations

AI_ACT_REQUIREMENTS = {
    "art9_risk_management",
    "art10_data_governance",
    "art11_technical_documentation",
    "art12_record_keeping",
    "art13_instructions_for_use",
    "art14_human_oversight",
    "art15_accuracy_robustness_cybersecurity",
}


def ids(result) -> set[str]:
    return {o.id for o in result.assessment.obligations}


async def test_l3_highway_pilot_routes_through_type_approval(run_pipeline, l3_highway_pilot):
    result = await run_pipeline(l3_highway_pilot.profile, l3_highway_pilot.recorded_classification)

    assert result.disposition == "obligations_routed"
    assert result.route == ["risk_classifier", "compliance_assessor"]
    assert result.requires_human_review is False
    assert result.classification.annex_i_act == "reg_2019_2144_vehicle_gsr"
    assert result.assessment.applicable_article == "Article 6(1)"
    assert result.assessment.applies_from == "2028-08-02"

    assert {
        "gsr_automated_vehicle_type_approval",
        "unece_r157_alks",
        "unece_r155_cybersecurity",
        "unece_r156_software_updates",
        "iso_26262",
        "iso_21448",
        "art2_2_sectoral_integration",
    } <= ids(result)


async def test_l3_highway_pilot_gets_no_direct_ai_act_requirements(run_pipeline, l3_highway_pilot):
    # Article 2(2) as amended by Reg. (EU) 2026/1744: for Section B products only
    # Art. 6(1), Art. 60a and Arts. 102-112 apply directly. Even Article 4 AI literacy arrives through type-approval instead.
    result = await run_pipeline(l3_highway_pilot.profile, l3_highway_pilot.recorded_classification)

    assert not (AI_ACT_REQUIREMENTS & ids(result))
    assert "art4_ai_literacy" not in ids(result)
    assert "Section B" in result.assessment.summary


async def test_humanoid_routes_through_machinery_regulation(run_pipeline, humanoid_logistics):
    result = await run_pipeline(humanoid_logistics.profile, humanoid_logistics.recorded_classification)

    assert result.disposition == "obligations_routed"
    assert result.route == ["risk_classifier", "compliance_assessor"]
    assert result.requires_human_review is False
    assert result.classification.annex_i_act == "reg_2023_1230_machinery"
    assert result.assessment.applicable_article == "Article 6(1)"
    assert result.assessment.applies_from == "2028-08-02"

    assert ids(result) == {
        "art2_2_sectoral_integration",
        "machinery_annex_i_part_a",
        "machinery_ehsr",
        "machinery_ai_ehsr",
        "iso_10218",
        "iso_ts_15066",
        "iso_13482",
    }


async def test_humanoid_gets_no_direct_ai_act_requirements(run_pipeline, humanoid_logistics) -> None:
    # Reg. (EU) 2026/1744 moved Reg. (EU) 2023/1230 to Annex I Section B. The AI
    # Act requirements now reach the robot through Machinery Regulation Art. 8
    # delegated acts, not directly, and its conformity procedure is no longer
    # the AI Act's Art. 43(3) Section A route.
    result = await run_pipeline(humanoid_logistics.profile, humanoid_logistics.recorded_classification)
    routed = ids(result)

    assert not (AI_ACT_REQUIREMENTS & routed)
    assert not {"art4_ai_literacy", "art17_quality_management", "art43_3_sectoral_conformity"} & routed
    assert "Section B" in result.assessment.summary


async def test_obligations_are_ordered_law_before_standards(run_pipeline, humanoid_logistics):
    result = await run_pipeline(humanoid_logistics.profile, humanoid_logistics.recorded_classification)
    kinds = [o.kind for o in result.assessment.obligations]

    assert kinds == sorted(kinds, key=["legal_requirement", "technical_standard", "voluntary"].index)


async def test_same_classification_same_obligations(run_pipeline, humanoid_logistics):
    first = await run_pipeline(humanoid_logistics.profile, humanoid_logistics.recorded_classification)
    second = await run_pipeline(humanoid_logistics.profile, humanoid_logistics.recorded_classification)

    assert first.assessment == second.assessment
