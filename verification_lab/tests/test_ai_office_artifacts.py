from __future__ import annotations

import json

import pytest

from verification_lab.ai_office.artifacts import (
    ARTIFACT_IDS,
    ArtifactError,
    ArtifactRegistry,
    validate_dependency_graph,
)
from verification_lab.ai_office.config import default_config
from verification_lab.ai_office.resources import ResourceManager


def make_registry():
    config = default_config()
    resources = ResourceManager(config)
    registry = ArtifactRegistry(config, resources)
    return resources, registry


def complete(registry, artifact_id, actor_id, turn, event_id, evidence):
    return registry.complete_artifact(
        artifact_id,
        actor_id,
        turn,
        event_id,
        evidence,
        source_task_id=f"task_{artifact_id}",
        task_completion_event_id=f"task-event-{event_id}",
    )


def test_eight_core_artifacts_and_two_requirements_are_separate():
    resources, registry = make_registry()
    artifacts = registry.snapshot()["artifacts"]
    assert tuple(artifacts) == ARTIFACT_IDS
    assert artifacts["requirements_1"]["responsible_agent_id"] == "B"
    assert artifacts["requirements_2"]["responsible_agent_id"] == "B"
    assert artifacts["requirements_1"]["artifact_id"] != artifacts["requirements_2"]["artifact_id"]
    assert len(artifacts) == 8
    assert resources.snapshot()["current_budget"] == 36


def test_artifact_completed_in_turn_is_public_only_from_next_turn():
    resources, registry = make_registry()
    resources.start_turn(1)
    snapshot = complete(registry, "requirements_1", "B", 1, "event-req-1", {"approval": "approved"})
    artifact = snapshot["artifacts"]["requirements_1"]
    assert artifact["status"] == "completed"
    assert artifact["created_turn"] == 0
    assert artifact["completed_turn"] == 1
    assert artifact["available_from_turn"] == 2
    assert artifact["source_task_id"] == "task_requirements_1"
    assert artifact["task_completion_event_id"] == "task-event-event-req-1"
    assert not registry.is_available("requirements_1", 1)
    assert registry.is_available("requirements_1", 2)


def test_artifact_completion_requires_owner_and_explicit_evidence():
    resources, registry = make_registry()
    resources.start_turn(1)
    with pytest.raises(ArtifactError) as wrong_owner:
        complete(registry, "requirements_1", "C", 1, "wrong-owner", {"ok": True})
    assert wrong_owner.value.code == "ARTIFACT_PERMISSION"
    with pytest.raises(ArtifactError) as missing_evidence:
        complete(registry, "requirements_1", "B", 1, "no-evidence", {})
    assert missing_evidence.value.code == "EVIDENCE_REQUIRED"
    assert registry.snapshot()["artifacts"]["requirements_1"]["status"] == "pending"


def test_same_turn_completed_prerequisites_do_not_unlock_implementation():
    resources, registry = make_registry()
    resources.start_turn(1)
    complete(registry, "requirements_1", "B", 1, "req-1", {"approved": True})
    complete(registry, "requirements_2", "B", 1, "req-2", {"approved": True})
    with pytest.raises(ArtifactError) as blocked:
        complete(registry, "implementation", "C", 1, "impl-too-early", {"done": True})
    assert blocked.value.code == "ARTIFACT_DEPENDENCIES_BLOCKED"
    resources.settle_turn()
    resources.start_turn(2)
    completed = complete(registry, "implementation", "C", 2, "impl-event", {"commit": "mock-evidence"})
    assert completed["artifacts"]["implementation"]["completed_turn"] == 2


def test_completion_event_and_first_department_reward_are_not_duplicated():
    resources, registry = make_registry()
    start = resources.start_turn(1)
    before = start["current_budget"]
    complete(registry, "requirements_1", "B", 1, "first-planning-output", {"approved": True})
    pending = resources.snapshot()
    assert pending["current_budget"] == before
    assert pending["pending_department_reward_budget"] == 4
    assert pending["department_rewards"][0]["completion_event_id"] == "first-planning-output"
    with pytest.raises(ArtifactError) as event_duplicate:
        complete(registry, "requirements_2", "B", 1, "first-planning-output", {"approved": True})
    assert event_duplicate.value.code == "DUPLICATE_COMPLETION_EVENT"
    complete(registry, "requirements_2", "B", 1, "second-planning-output", {"approved": True})
    assert resources.snapshot()["pending_department_reward_budget"] == 4
    resources.settle_turn()
    next_turn = resources.start_turn(2)
    assert next_turn["cumulative_department_rewards_paid"] == 4
    assert next_turn["pending_department_reward_budget"] == 0
    assert next_turn["department_rewards"][0]["status"] == "paid"


def test_stable_operations_criteria_remain_unresolved_and_cannot_complete():
    resources, registry = make_registry()
    resources.start_turn(1)
    artifact = registry.snapshot()["artifacts"]["stable_operations"]
    assert artifact["status"] == "pending"
    assert artifact["acceptance_criteria"] is None
    assert artifact["criteria_status"] == "unresolved"
    registry.record_evidence("stable_operations", "D", 1, "stability-evidence", {"observation": "recorded"})
    before = registry.snapshot()
    with pytest.raises(ArtifactError) as unresolved:
        complete(registry, "stable_operations", "D", 1, "stable-completion", {"observation": "success"})
    assert unresolved.value.code == "ACCEPTANCE_CRITERIA_UNSET"
    assert registry.snapshot()["artifacts"]["stable_operations"] == before["artifacts"]["stable_operations"]
    assert len(before["artifacts"]["stable_operations"]["evidence"]) == 1
    json.dumps(before)


def test_artifact_dependency_graph_rejects_cycles_and_traces_downstream_impact():
    with pytest.raises(ArtifactError) as cycle:
        validate_dependency_graph({"alpha": ["beta"], "beta": ["alpha"]})
    assert cycle.value.code == "DEPENDENCY_CYCLE"
    _, registry = make_registry()
    assert registry.dependency_impact("requirements_1")["artifact_ids"] == [
        "implementation", "tests_passed", "operations_ready", "stable_operations",
    ]
