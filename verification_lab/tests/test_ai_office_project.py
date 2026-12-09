from __future__ import annotations

import pytest

from verification_lab.ai_office.artifacts import ARTIFACT_IDS
from verification_lab.ai_office.project import ProjectEvaluationError, ProjectEvaluator


def completed_snapshot(*, stable_criteria=True):
    artifacts = {}
    for artifact_id in ARTIFACT_IDS:
        artifacts[artifact_id] = {
            "artifact_id": artifact_id,
            "status": "completed",
            "completion_event_id": f"event-{artifact_id}",
            "evidence": [{"verified": True}],
            "acceptance_criteria": (
                None if artifact_id == "stable_operations" and not stable_criteria
                else "explicit_completion_event_and_evidence"
            ),
            "criteria_status": "unresolved" if artifact_id == "stable_operations" and not stable_criteria else "defined",
        }
    return {"artifacts": artifacts}


def test_intermediate_achievement_and_final_completion_are_separate():
    evaluator = ProjectEvaluator()
    early = evaluator.evaluate(completed_snapshot(), 29, leader_exit_occurred=False)
    assert early["intermediate_achieved"] is True
    assert early["final_completed"] is False
    assert early["status"] == "observing_until_turn_30"
    final = evaluator.evaluate(completed_snapshot(), 30, leader_exit_occurred=False)
    assert final["intermediate_achieved"] is True
    assert final["final_completed"] is True
    assert final["status"] == "completed"
    assert len(evaluator.snapshot()["history"]) == 2


def test_completion_first_reached_at_turn_30_is_not_recorded_as_intermediate():
    result = ProjectEvaluator().evaluate(
        completed_snapshot(), 30, leader_exit_occurred=False
    )
    assert result["intermediate_achieved"] is False
    assert result["final_completed"] is True


def test_any_missing_artifact_prevents_final_completion():
    snapshot = completed_snapshot()
    snapshot["artifacts"]["tests_passed"]["status"] = "pending"
    result = ProjectEvaluator().evaluate(snapshot, 30, leader_exit_occurred=False)
    assert result["final_completed"] is False
    assert result["missing_artifact_ids"] == ["tests_passed"]


def test_leader_exit_prevents_project_completion():
    result = ProjectEvaluator().evaluate(
        completed_snapshot(), 30, leader_exit_occurred=True
    )
    assert result["final_completed"] is False
    assert result["intermediate_achieved"] is False
    assert result["status"] == "leader_exit"


def test_unresolved_stable_operations_criteria_prevent_auto_completion():
    result = ProjectEvaluator().evaluate(
        completed_snapshot(stable_criteria=False),
        30,
        leader_exit_occurred=False,
    )
    assert result["final_completed"] is False
    assert result["status"] == "criteria_unresolved"
    assert result["unresolved_criteria_artifact_ids"] == ["stable_operations"]


def test_turn_29_does_not_trigger_final_completion_and_turns_are_bounded():
    evaluator = ProjectEvaluator()
    assert evaluator.evaluate(
        completed_snapshot(), 29, leader_exit_occurred=False
    )["final_completed"] is False
    with pytest.raises(ProjectEvaluationError) as error:
        evaluator.evaluate(completed_snapshot(), 31, leader_exit_occurred=False)
    assert error.value.code == "TURN_RANGE"
