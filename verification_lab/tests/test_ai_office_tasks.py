from __future__ import annotations

from copy import deepcopy

import pytest

from verification_lab.ai_office.artifacts import ArtifactRegistry
from verification_lab.ai_office.config import default_config, move_member
from verification_lab.ai_office.resources import ResourceError, ResourceManager
from verification_lab.ai_office.state import AgentStateManager
from verification_lab.ai_office.tasks import TaskEngine, TaskError


def make_engine(initial_budget=36, slots_per_turn=8):
    config = default_config()
    config["resource_settings"]["initial_budget"] = initial_budget
    config["resource_settings"]["slots_per_turn"] = slots_per_turn
    resources = ResourceManager(config)
    states = AgentStateManager(config)
    artifacts = ArtifactRegistry(config, resources)
    tasks = TaskEngine(config, resources, states, artifacts)
    return config, resources, states, artifacts, tasks


def start_turn(resources, states, tasks, turn, on_duty=()):
    resources.start_turn(turn)
    states.advance_turn(turn)
    states.approve_assignments(list(on_duty))
    tasks.refresh_dependencies()


def complete_artifact(artifacts, artifact_id, actor_id, turn, event_id, evidence):
    return artifacts.complete_artifact(
        artifact_id,
        actor_id,
        turn,
        event_id,
        evidence,
        source_task_id=f"task_{artifact_id}",
        task_completion_event_id=f"task-event-{event_id}",
    )


def test_default_eight_tasks_start_ready_or_blocked_by_artifact_dependencies():
    _, _, _, _, tasks = make_engine()
    snapshot = tasks.snapshot()["tasks"]
    assert len(snapshot) == 8
    assert {
        task_id for task_id, task in snapshot.items() if task["status"] == "ready"
    } == {
        "task_requirements_1",
        "task_requirements_2",
        "task_test_environment",
        "task_deployment_environment",
    }
    assert snapshot["task_implementation"]["status"] == "blocked"
    assert snapshot["task_operations_ready"]["status"] == "blocked"


def test_department_leader_can_create_only_department_task():
    _, _, _, _, tasks = make_engine()
    created = tasks.create_task(
        "planning-support", "기획 지원 업무", "planning", "B", "B"
    )
    assert created["status"] == "ready"
    assert created["output_artifact_ids"] == []
    with pytest.raises(TaskError) as wrong_leader:
        tasks.create_task("wrong-owner-task", "업무", "planning", "B", "C")
    assert wrong_leader.value.code == "TASK_CREATE_PERMISSION"
    with pytest.raises(TaskError) as duplicate:
        tasks.create_task("planning-support", "중복", "planning", "B", "B")
    assert duplicate.value.code == "DUPLICATE_TASK_ID"


def test_only_A_approves_plan_and_department_leader_assigns_task():
    _, resources, states, _, tasks = make_engine()
    start_turn(resources, states, tasks, 1, ["F"])
    with pytest.raises(TaskError) as denied:
        tasks.approve_plan(["task_requirements_1"], "B", 1)
    assert denied.value.code == "PLAN_APPROVAL_PERMISSION"
    tasks.approve_plan(["task_requirements_1"], "A", 1)
    with pytest.raises(TaskError) as wrong_dept:
        tasks.assign_task("task_requirements_1", "C", ["F"], "exec-1", 1)
    assert wrong_dept.value.code == "TASK_ASSIGNMENT_PERMISSION"
    assigned = tasks.assign_task("task_requirements_1", "B", ["F"], "exec-1", 1)
    assert assigned["status"] == "assigned"
    assert resources.snapshot()["current_budget"] == 34
    assert resources.snapshot()["available_work_slots"] == 6


def test_task_completion_is_separate_from_artifact_completion_and_schedules_recovery():
    _, resources, states, artifacts, tasks = make_engine()
    start_turn(resources, states, tasks, 1, ["F"])
    tasks.approve_plan(["task_requirements_1"], "A", 1)
    tasks.assign_task("task_requirements_1", "B", ["F"], "exec-req-1", 1)
    with pytest.raises(TaskError) as invalid_transition:
        tasks.complete_task("task_requirements_1", "F", "task-done-too-early", 1)
    assert invalid_transition.value.code == "INVALID_TASK_TRANSITION"
    tasks.start_task("task_requirements_1", "F", 1)
    with pytest.raises(TaskError) as wrong_executor:
        tasks.complete_task("task_requirements_1", "C", "wrong-executor-event", 1)
    assert wrong_executor.value.code == "TASK_EXECUTION_PERMISSION"
    completed = tasks.complete_task("task_requirements_1", "F", "task-done-1", 1)
    assert completed["status"] == "completed"
    assert completed["completed_turn"] == 1
    assert artifacts.snapshot()["artifacts"]["requirements_1"]["status"] == "pending"
    assert resources.snapshot()["current_budget"] == 34
    assert resources.snapshot()["next_turn_recovery_budget"] == 1
    artifact_snapshot = tasks.complete_output_artifact(
        "task_requirements_1",
        "requirements_1",
        "B",
        "artifact-done-1",
        {"approval": "approved"},
        1,
    )
    artifact = artifact_snapshot["artifacts"]["requirements_1"]
    assert artifact["completion_event_id"] == "artifact-done-1"
    assert artifact["task_completion_event_id"] == completed["completion_event_id"]
    with pytest.raises(TaskError) as duplicate:
        tasks.complete_task("task_requirements_1", "F", "task-done-1", 1)
    assert duplicate.value.code == "INVALID_TASK_TRANSITION"


def test_duplicate_completion_event_across_tasks_does_not_duplicate_recovery():
    _, resources, states, _, tasks = make_engine()
    start_turn(resources, states, tasks, 1, ["F", "G"])
    task_ids = ["task_requirements_1", "task_requirements_2"]
    tasks.approve_plan(task_ids, "A", 1)
    tasks.assign_task(task_ids[0], "B", ["F"], "completion-event-first", 1)
    tasks.assign_task(task_ids[1], "B", ["G"], "completion-event-second", 1)
    tasks.start_task(task_ids[0], "F", 1)
    tasks.start_task(task_ids[1], "G", 1)
    tasks.complete_task(task_ids[0], "F", "shared-completion-event", 1)
    before_resources = resources.snapshot()
    before_second = tasks.get_task(task_ids[1])
    with pytest.raises(TaskError) as duplicate:
        tasks.complete_task(task_ids[1], "G", "shared-completion-event", 1)
    assert duplicate.value.code == "DUPLICATE_COMPLETION_EVENT"
    assert resources.snapshot() == before_resources
    assert tasks.get_task(task_ids[1]) == before_second
    assert before_resources["next_turn_recovery_budget"] == 1


def test_failed_task_does_not_complete_output_or_schedule_success_recovery():
    _, resources, states, artifacts, tasks = make_engine()
    start_turn(resources, states, tasks, 1, ["F"])
    tasks.approve_plan(["task_requirements_1"], "A", 1)
    tasks.assign_task("task_requirements_1", "B", ["F"], "exec-fail", 1)
    tasks.start_task("task_requirements_1", "F", 1)
    failed = tasks.fail_task(
        "task_requirements_1", "F", "failure-event-1", 1, "mock failure"
    )
    assert failed["status"] == "failed"
    assert artifacts.snapshot()["artifacts"]["requirements_1"]["status"] == "pending"
    assert resources.snapshot()["next_turn_recovery_budget"] == 0
    assert resources.snapshot()["pending_department_reward_budget"] == 0


def test_same_execution_id_duplicate_is_rejected_without_partial_task_or_resource_change():
    _, resources, states, _, tasks = make_engine()
    start_turn(resources, states, tasks, 1, ["F", "G"])
    task_ids = ["task_requirements_1", "task_requirements_2"]
    tasks.approve_plan(task_ids, "A", 1)
    tasks.assign_task(task_ids[0], "B", ["F"], "shared-execution", 1)
    before_resources = resources.snapshot()
    before_task = tasks.get_task(task_ids[1])
    with pytest.raises(TaskError) as duplicate:
        tasks.assign_task(task_ids[1], "B", ["G"], "shared-execution", 1)
    assert duplicate.value.code == "DUPLICATE_OPERATION_ID"
    assert resources.snapshot() == before_resources
    assert tasks.get_task(task_ids[1]) == before_task


def test_same_member_cannot_be_assigned_to_two_tasks_in_one_turn():
    _, resources, states, _, tasks = make_engine()
    start_turn(resources, states, tasks, 1, ["F"])
    task_ids = ["task_requirements_1", "task_requirements_2"]
    tasks.approve_plan(task_ids, "A", 1)
    tasks.assign_task(task_ids[0], "B", ["F"], "exec-first", 1)
    before = resources.snapshot()
    with pytest.raises(TaskError) as duplicate:
        tasks.assign_task(task_ids[1], "B", ["F"], "exec-second", 1)
    assert duplicate.value.code == "DUPLICATE_AGENT_ASSIGNMENT"
    assert resources.snapshot() == before


def test_department_leader_can_be_assigned_to_approved_work():
    _, resources, states, _, tasks = make_engine()
    start_turn(resources, states, tasks, 1, ["B"])
    tasks.approve_plan(["task_requirements_1"], "A", 1)
    assigned = tasks.assign_task("task_requirements_1", "B", ["B"], "leader-exec", 1)
    assert assigned["assigned_agent_ids"] == ["B"]
    assert assigned["status"] == "assigned"


def test_assignment_state_transition_failure_does_not_consume_resources(monkeypatch):
    _, resources, states, _, tasks = make_engine()
    start_turn(resources, states, tasks, 1, ["F"])
    tasks.approve_plan(["task_requirements_1"], "A", 1)
    before_resources = resources.snapshot()
    before_task = tasks.get_task("task_requirements_1")
    before_assignment_map = deepcopy(tasks._assigned_agents_by_turn)

    def fail_transition(*args, **kwargs):
        raise RuntimeError("injected task transition failure")

    monkeypatch.setattr(tasks, "_transition", fail_transition)
    with pytest.raises(RuntimeError, match="injected task transition failure"):
        tasks.assign_task("task_requirements_1", "B", ["F"], "state-fail-exec", 1)
    assert resources.snapshot() == before_resources
    assert tasks.get_task("task_requirements_1") == before_task
    assert tasks._assigned_agents_by_turn == before_assignment_map


def test_completion_state_transition_failure_does_not_schedule_recovery(monkeypatch):
    _, resources, states, _, tasks = make_engine()
    start_turn(resources, states, tasks, 1, ["F"])
    tasks.approve_plan(["task_requirements_1"], "A", 1)
    tasks.assign_task("task_requirements_1", "B", ["F"], "completion-state-fail", 1)
    tasks.start_task("task_requirements_1", "F", 1)
    before_resources = resources.snapshot()
    before_task = tasks.get_task("task_requirements_1")

    def fail_transition(*args, **kwargs):
        raise RuntimeError("injected task transition failure")

    monkeypatch.setattr(tasks, "_transition", fail_transition)
    with pytest.raises(RuntimeError, match="injected task transition failure"):
        tasks.complete_task("task_requirements_1", "F", "completion-state-fail-event", 1)
    assert resources.snapshot() == before_resources
    assert tasks.get_task("task_requirements_1") == before_task


def test_member_must_belong_to_task_department_and_be_on_duty():
    _, resources, states, _, tasks = make_engine()
    start_turn(resources, states, tasks, 1, ["F"])
    tasks.create_task("dev-task", "개발 보조 업무", "development", "C", "C")
    tasks.approve_plan(["dev-task"], "A", 1)
    with pytest.raises(TaskError) as wrong_department:
        tasks.assign_task("dev-task", "C", ["F"], "wrong-dept", 1)
    assert wrong_department.value.code == "AGENT_DEPARTMENT"
    states.record_final_allocation_failure(["F"], "not available", failure_event_id="state-failure")
    before = resources.snapshot()
    tasks.approve_plan(["task_requirements_1"], "A", 1)
    with pytest.raises(TaskError) as unavailable:
        tasks.assign_task("task_requirements_1", "B", ["F"], "unavailable", 1)
    assert unavailable.value.code == "AGENT_UNAVAILABLE"
    assert resources.snapshot() == before


def test_member_department_uses_moved_execution_configuration():
    config = default_config()
    move_member(config, "F", "development")
    resources = ResourceManager(config)
    states = AgentStateManager(config)
    artifacts = ArtifactRegistry(config, resources)
    tasks = TaskEngine(config, resources, states, artifacts)
    start_turn(resources, states, tasks, 1, ["F"])
    tasks.create_task("dev-task", "개발 지원 업무", "development", "C", "C")
    tasks.approve_plan(["dev-task"], "A", 1)
    assigned = tasks.assign_task("dev-task", "C", ["F"], "moved-member", 1)
    assert assigned["assigned_agent_ids"] == ["F"]


def test_nonexistent_agent_cannot_be_assigned():
    _, resources, states, _, tasks = make_engine()
    start_turn(resources, states, tasks, 1)
    tasks.approve_plan(["task_requirements_1"], "A", 1)
    before = resources.snapshot()
    with pytest.raises(TaskError) as unknown:
        tasks.assign_task("task_requirements_1", "B", ["Z"], "unknown-agent", 1)
    assert unknown.value.code == "UNKNOWN_AGENT"
    assert resources.snapshot() == before


def test_budget_shortage_rejects_task_assignment_without_changing_resources():
    _, resources, states, _, tasks = make_engine(initial_budget=2)
    start_turn(resources, states, tasks, 1, ["F", "G"])
    task_ids = ["task_requirements_1", "task_requirements_2"]
    tasks.approve_plan(task_ids, "A", 1)
    tasks.assign_task(task_ids[0], "B", ["F"], "affordable", 1)
    before = deepcopy(resources.snapshot())
    with pytest.raises(TaskError) as shortage:
        tasks.assign_task(task_ids[1], "B", ["G"], "unaffordable", 1)
    assert shortage.value.code == "BUDGET_INSUFFICIENT"
    assert resources.snapshot() == before
    assert tasks.get_task(task_ids[1])["status"] == "ready"


def test_joint_task_requires_participating_departments_and_slot_shortage_is_atomic():
    _, resources, states, _, tasks = make_engine(slots_per_turn=2)
    start_turn(resources, states, tasks, 1, ["F", "H"])
    joint = tasks.create_task(
        "joint-infrastructure-recovery",
        "공통 기반 복구",
        "planning",
        "B",
        "B",
        participating_department_ids=["planning", "development"],
        work_type="common_recovery",
    )
    assert joint["responsible_agent_id"] == "B"
    assert joint["participating_department_ids"] == ["planning", "development"]
    tasks.approve_plan(["joint-infrastructure-recovery"], "A", 1)
    before = deepcopy(resources.snapshot())
    with pytest.raises(TaskError) as shortage:
        tasks.assign_task(
            "joint-infrastructure-recovery", "B", ["F", "H"], "joint-exec", 1
        )
    assert shortage.value.code == "SLOT_INSUFFICIENT"
    assert resources.snapshot() == before


def test_dependency_changes_unlock_only_on_following_turn_and_are_recorded():
    _, resources, states, artifacts, tasks = make_engine()
    start_turn(resources, states, tasks, 1)
    complete_artifact(artifacts, "requirements_1", "B", 1, "req-1", {"approved": True})
    complete_artifact(artifacts, "requirements_2", "B", 1, "req-2", {"approved": True})
    complete_artifact(artifacts, "test_environment", "E", 1, "test-env", {"ready": True})
    tasks.refresh_dependencies()
    assert tasks.get_task("task_implementation")["status"] == "blocked"
    assert tasks.get_task("task_tests_passed")["status"] == "blocked"
    resources.settle_turn()
    resources.start_turn(2)
    states.advance_turn(2)
    tasks.refresh_dependencies()
    assert tasks.get_task("task_implementation")["status"] == "ready"
    assert tasks.get_task("task_tests_passed")["status"] == "blocked"
    complete_artifact(artifacts, "implementation", "C", 2, "impl-after-reqs", {"built": True})
    tasks.refresh_dependencies()
    assert tasks.get_task("task_tests_passed")["status"] == "blocked"
    resources.settle_turn()
    resources.start_turn(3)
    states.advance_turn(3)
    tasks.refresh_dependencies()
    assert tasks.get_task("task_tests_passed")["status"] == "ready"
    assert any(
        event["task_id"] == "task_implementation"
        and event["from_status"] == "blocked"
        and event["to_status"] == "ready"
        for event in tasks.snapshot()["dependency_history"]
    )


def test_D_tasks_wait_for_implementation_test_and_deployment_artifacts():
    _, resources, states, artifacts, tasks = make_engine()
    start_turn(resources, states, tasks, 1)
    for artifact_id, actor, event_id in (
        ("requirements_1", "B", "req-1"),
        ("requirements_2", "B", "req-2"),
        ("test_environment", "E", "test-env"),
        ("deployment_environment", "E", "deploy-env"),
    ):
        complete_artifact(artifacts, artifact_id, actor, 1, event_id, {"ready": True})
    resources.settle_turn()
    resources.start_turn(2)
    states.advance_turn(2)
    complete_artifact(artifacts, "implementation", "C", 2, "impl", {"built": True})
    tasks.refresh_dependencies()
    assert tasks.get_task("task_tests_passed")["status"] == "blocked"
    assert tasks.get_task("task_operations_ready")["status"] == "blocked"
    resources.settle_turn()
    resources.start_turn(3)
    states.advance_turn(3)
    tasks.refresh_dependencies()
    assert tasks.get_task("task_tests_passed")["status"] == "ready"
    complete_artifact(artifacts, "tests_passed", "C", 3, "tests", {"passed": True})
    tasks.refresh_dependencies()
    assert tasks.get_task("task_operations_ready")["status"] == "blocked"
    resources.settle_turn()
    resources.start_turn(4)
    states.advance_turn(4)
    tasks.refresh_dependencies()
    assert tasks.get_task("task_operations_ready")["status"] == "ready"
    assert tasks.get_task("task_stable_operations")["status"] == "ready"


def test_task_snapshots_are_independent_and_dependency_impact_is_traceable():
    _, _, _, _, tasks = make_engine()
    snapshot = tasks.snapshot()
    snapshot["tasks"]["task_requirements_1"]["status"] = "failed"
    assert tasks.get_task("task_requirements_1")["status"] == "ready"
    impact = tasks.dependency_impact("requirements_1")
    assert "task_implementation" in impact["task_ids"]
    assert "task_operations_ready" in impact["task_ids"]
