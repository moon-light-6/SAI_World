"""업무 권한, 상태 전이, 선행 산출물과 자원 배정을 연결합니다."""
from __future__ import annotations

from copy import deepcopy
import json
from typing import Any, Iterable

from .artifacts import CORE_ARTIFACTS, ArtifactRegistry, validate_dependency_graph
from .config import validate_config
from .resources import ResourceError, ResourceManager, WORK_COST_KEYS
from .state import AgentStateError, AgentStateManager


_DEFAULT_TASK_NAMES = {
    "requirements_1": "요구사항 명세 1 승인",
    "requirements_2": "요구사항 명세 2 승인",
    "test_environment": "테스트 환경 준비",
    "deployment_environment": "배포 환경 준비",
    "implementation": "구현 완료",
    "tests_passed": "테스트 통과",
    "operations_ready": "운영 준비",
    "stable_operations": "안정 운영",
}


class TaskError(ValueError):
    """업무 생성·배정·상태 변경을 거부할 때 오류 코드를 전달합니다."""

    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


class TaskEngine:
    """업무 DAG와 권한을 검증하고 STEP 2 자원 엔진을 통해 배정합니다."""

    def __init__(
        self,
        config: dict[str, Any],
        resources: ResourceManager,
        agent_states: AgentStateManager,
        artifacts: ArtifactRegistry,
    ):
        result = validate_config(config)
        if result["errors"]:
            raise TaskError("INVALID_CONFIG", "AI Office 설정이 올바르지 않습니다.")
        if not isinstance(resources, ResourceManager):
            raise TaskError("RESOURCE_MANAGER", "중앙 ResourceManager가 필요합니다.")
        if not isinstance(agent_states, AgentStateManager):
            raise TaskError("AGENT_STATE_MANAGER", "AgentStateManager가 필요합니다.")
        if not isinstance(artifacts, ArtifactRegistry):
            raise TaskError("ARTIFACT_REGISTRY", "ArtifactRegistry가 필요합니다.")
        self._config = deepcopy(config)
        self._resources = resources
        self._agent_states = agent_states
        self._artifacts = artifacts
        self._agents = {
            row["agent_id"]: deepcopy(row)
            for row in config["organization"]["agents"]
        }
        self._departments = {
            row["department_id"]: {
                "leader_id": row["leader_id"],
                "member_ids": list(row["member_ids"]),
            }
            for row in config["organization"]["departments"]
        }
        self._tasks: dict[str, dict[str, Any]] = {}
        self._artifact_task: dict[str, str] = {}
        self._assigned_agents_by_turn: dict[int, set[str]] = {}
        self._task_completion_event_ids: set[str] = set()
        self._task_failure_event_ids: set[str] = set()
        self._dependency_history: list[dict[str, Any]] = []
        for definition in CORE_ARTIFACTS:
            artifact_id = definition["artifact_id"]
            self._create_task_record(
                task_id=f"task_{artifact_id}",
                task_name=_DEFAULT_TASK_NAMES[artifact_id],
                department_id=definition["owner_department_id"],
                responsible_agent_id=definition["responsible_agent_id"],
                assigned_agent_ids=[],
                required_artifact_ids=list(definition["dependency_ids"]),
                output_artifact_ids=[artifact_id],
                participating_department_ids=[definition["owner_department_id"]],
                priority=None,
                work_type="normal",
            )
        self.refresh_dependencies(turn=0)

    def _create_task_record(
        self,
        *,
        task_id: str,
        task_name: str,
        department_id: str,
        responsible_agent_id: str,
        assigned_agent_ids: list[str],
        required_artifact_ids: list[str],
        output_artifact_ids: list[str],
        participating_department_ids: list[str],
        priority: Any,
        work_type: str,
    ) -> None:
        self._tasks[task_id] = {
            "task_id": task_id,
            "task_name": task_name,
            "department_id": department_id,
            "responsible_agent_id": responsible_agent_id,
            "assigned_agent_ids": assigned_agent_ids,
            "required_artifact_ids": required_artifact_ids,
            "output_artifact_ids": output_artifact_ids,
            "participating_department_ids": participating_department_ids,
            "status": "pending",
            "priority": deepcopy(priority),
            "plan_approved": False,
            "approved_by": None,
            "approved_turn": None,
            "assigned_turn": None,
            "started_turn": None,
            "completed_turn": None,
            "failed_turn": None,
            "execution_id": None,
            "completion_event_id": None,
            "failure_event_id": None,
            "work_type": work_type,
            "status_history": [],
        }
        for artifact_id in output_artifact_ids:
            self._artifact_task[artifact_id] = task_id

    @staticmethod
    def _as_id_list(values: Iterable[str], field: str, *, allow_empty: bool) -> list[str]:
        if isinstance(values, (str, bytes)):
            raise TaskError("ID_LIST_TYPE", f"{field}는 ID 목록이어야 합니다.")
        try:
            result = list(values)
        except TypeError as exc:
            raise TaskError("ID_LIST_TYPE", f"{field}는 ID 목록이어야 합니다.") from exc
        if any(not isinstance(value, str) or not value.strip() for value in result):
            raise TaskError("ID_VALUE", f"{field}에는 비어 있지 않은 문자열 ID만 사용할 수 있습니다.")
        if not allow_empty and not result:
            raise TaskError("ID_LIST_EMPTY", f"{field}는 한 개 이상 필요합니다.")
        if len(result) != len(set(result)):
            raise TaskError("DUPLICATE_ID", f"{field}에 중복 ID가 있습니다.")
        return result

    def _validate_turn(self, turn: int) -> None:
        if isinstance(turn, bool) or not isinstance(turn, int):
            raise TaskError("TURN_TYPE", "turn은 정수여야 합니다.")
        if not self._resources.is_turn_active(turn):
            raise TaskError("TURN_NOT_ACTIVE", "업무 이벤트는 현재 활성 턴에서만 처리할 수 있습니다.")
        if self._agent_states.current_turn != turn:
            raise TaskError("TURN_MISMATCH", "자원 엔진과 구성원 상태 엔진의 현재 턴이 일치해야 합니다.")

    def _transition(self, task: dict[str, Any], status: str, turn: int, reason: str) -> None:
        previous = task["status"]
        if previous == status:
            return
        task["status"] = status
        event = {
            "task_id": task["task_id"],
            "from_status": previous,
            "to_status": status,
            "turn": turn,
            "reason": reason,
        }
        task["status_history"].append(event)
        if reason == "dependency_evaluation":
            self._dependency_history.append(deepcopy(event))

    def create_task(
        self,
        task_id: str,
        task_name: str,
        department_id: str,
        responsible_agent_id: str,
        actor_id: str,
        *,
        required_artifact_ids: Iterable[str] = (),
        output_artifact_ids: Iterable[str] = (),
        participating_department_ids: Iterable[str] | None = None,
        priority: Any = None,
        work_type: str = "normal",
        turn: int | None = None,
    ) -> dict[str, Any]:
        """부서 책임자가 기존 산출물 체계 안에서 업무를 생성합니다."""
        if not isinstance(task_id, str) or not task_id.strip():
            raise TaskError("TASK_ID", "task_id는 비어 있지 않은 문자열이어야 합니다.")
        if task_id in self._tasks:
            raise TaskError("DUPLICATE_TASK_ID", "task_id가 이미 사용되었습니다.")
        if not isinstance(task_name, str) or not task_name.strip():
            raise TaskError("TASK_NAME", "task_name은 비어 있지 않은 문자열이어야 합니다.")
        if not isinstance(department_id, str):
            raise TaskError("DEPARTMENT_ID", "department_id는 문자열이어야 합니다.")
        department = self._departments.get(department_id)
        if department is None:
            raise TaskError("DEPARTMENT_ID", "존재하지 않는 부서입니다.")
        if responsible_agent_id != department["leader_id"] or actor_id != responsible_agent_id:
            raise TaskError("TASK_CREATE_PERMISSION", "업무는 담당 부서 책임자만 생성할 수 있습니다.")
        required = self._as_id_list(required_artifact_ids, "required_artifact_ids", allow_empty=True)
        outputs = self._as_id_list(output_artifact_ids, "output_artifact_ids", allow_empty=True)
        participants = self._as_id_list(
            participating_department_ids if participating_department_ids is not None else [department_id],
            "participating_department_ids",
            allow_empty=False,
        )
        unknown_departments = set(participants) - set(self._departments)
        if unknown_departments:
            raise TaskError("DEPARTMENT_ID", "참여 부서 목록에 존재하지 않는 부서가 있습니다.")
        if department_id not in participants:
            raise TaskError("RESPONSIBLE_DEPARTMENT", "담당 부서는 참여 부서에 포함되어야 합니다.")
        if not isinstance(work_type, str) or work_type not in WORK_COST_KEYS:
            raise TaskError("WORK_TYPE", "지원하지 않는 업무 유형입니다.")
        try:
            json.dumps(priority, ensure_ascii=False)
        except (TypeError, ValueError) as exc:
            raise TaskError("PRIORITY_TYPE", "priority는 JSON 직렬화 가능한 값이어야 합니다.") from exc
        artifact_ids = set(self._artifacts.snapshot()["artifacts"])
        if set(required) - artifact_ids or set(outputs) - artifact_ids:
            raise TaskError("UNKNOWN_ARTIFACT", "업무가 존재하지 않는 산출물을 참조합니다.")
        duplicate_outputs = set(outputs) & set(self._artifact_task)
        if duplicate_outputs:
            raise TaskError("DUPLICATE_ARTIFACT_TASK", "산출물에는 기본 업무 외에 중복 업무를 연결할 수 없습니다.")
        graph = {
            key: set(value)
            for key, value in self._artifacts.snapshot()["dependency_graph"].items()
        }
        for output_id in outputs:
            fixed_dependencies = set(graph[output_id])
            if not fixed_dependencies.issubset(required):
                raise TaskError("TASK_DEPENDENCY_MISSING", "업무는 산출물의 모든 기획 선행조건을 포함해야 합니다.")
            graph[output_id].update(required)
        try:
            validate_dependency_graph(graph)
        except ValueError as exc:
            raise TaskError(getattr(exc, "code", "DEPENDENCY_GRAPH"), str(exc)) from exc

        current_turn = self._resources.current_turn if turn is None else turn
        if isinstance(current_turn, bool) or not isinstance(current_turn, int) or current_turn < 0:
            raise TaskError("TURN_TYPE", "업무 생성 턴은 0 이상의 정수여야 합니다.")
        if current_turn != self._resources.current_turn:
            raise TaskError("TURN_MISMATCH", "업무 생성과 자원 엔진의 현재 턴이 일치해야 합니다.")
        self._create_task_record(
            task_id=task_id,
            task_name=task_name.strip(),
            department_id=department_id,
            responsible_agent_id=responsible_agent_id,
            assigned_agent_ids=[],
            required_artifact_ids=required,
            output_artifact_ids=outputs,
            participating_department_ids=participants,
            priority=priority,
            work_type=work_type,
        )
        self.refresh_dependencies(current_turn)
        return self.get_task(task_id)

    def refresh_dependencies(self, turn: int | None = None) -> dict[str, Any]:
        """공개된 선행 산출물을 기준으로 pending·blocked·ready 업무를 재평가합니다."""
        current_turn = self._resources.current_turn if turn is None else turn
        if (isinstance(current_turn, bool) or not isinstance(current_turn, int)
                or current_turn < 0 or current_turn > self._config["experiment"]["max_turns"]):
            raise TaskError("TURN_TYPE", "turn은 0~30 사이의 정수여야 합니다.")
        if current_turn != self._resources.current_turn:
            raise TaskError("TURN_MISMATCH", "의존성은 자원 엔진의 현재 턴에서만 재평가할 수 있습니다.")
        for task in self._tasks.values():
            if task["status"] not in {"pending", "blocked", "ready"}:
                continue
            unavailable = [
                artifact_id for artifact_id in task["required_artifact_ids"]
                if not self._artifacts.is_available(artifact_id, current_turn)
            ]
            if unavailable:
                self._transition(task, "blocked", current_turn, "dependency_evaluation")
                task["blocked_by_artifact_ids"] = unavailable
            else:
                self._transition(task, "ready", current_turn, "dependency_evaluation")
                task["blocked_by_artifact_ids"] = []
        return self.snapshot()

    def approve_plan(self, task_ids: Iterable[str], actor_id: str, turn: int) -> dict[str, Any]:
        """총괄 A만 선택한 업무 계획을 승인합니다."""
        self._validate_turn(turn)
        if actor_id != "A":
            raise TaskError("PLAN_APPROVAL_PERMISSION", "조직 전체 업무 계획은 총괄 A만 승인할 수 있습니다.")
        selected = self._as_id_list(task_ids, "task_ids", allow_empty=False)
        unknown = set(selected) - set(self._tasks)
        if unknown:
            raise TaskError("UNKNOWN_TASK", "존재하지 않는 업무가 포함되어 있습니다.")
        for task_id in selected:
            task = self._tasks[task_id]
            if task["status"] in {"completed", "failed"}:
                raise TaskError("TASK_TERMINAL", "완료 또는 실패 업무는 계획 승인 대상으로 사용할 수 없습니다.")
        for task_id in selected:
            task = self._tasks[task_id]
            task.update({
                "plan_approved": True,
                "approved_by": actor_id,
                "approved_turn": turn,
            })
        return self.snapshot()

    def assign_task(
        self,
        task_id: str,
        actor_id: str,
        assigned_agent_ids: Iterable[str],
        execution_id: str,
        turn: int,
    ) -> dict[str, Any]:
        """담당 부서장이 승인된 업무에 구성원을 배정하고 자원을 원자적으로 확보합니다."""
        self._validate_turn(turn)
        task = self._tasks.get(task_id)
        if task is None:
            raise TaskError("UNKNOWN_TASK", "존재하지 않는 업무입니다.")
        if actor_id != task["responsible_agent_id"]:
            raise TaskError("TASK_ASSIGNMENT_PERMISSION", "업무는 담당 부서 책임자만 배정할 수 있습니다.")
        if not task["plan_approved"]:
            raise TaskError("PLAN_NOT_APPROVED", "총괄이 승인하지 않은 업무는 배정할 수 없습니다.")
        if task["status"] != "ready":
            raise TaskError("TASK_NOT_READY", "선행 산출물이 공개된 ready 업무만 배정할 수 있습니다.")
        if any(
            not self._artifacts.is_available(artifact_id, turn)
            for artifact_id in task["required_artifact_ids"]
        ):
            raise TaskError("TASK_DEPENDENCIES_BLOCKED", "필수 선행 산출물이 아직 공개되지 않았습니다.")
        agents = self._as_id_list(assigned_agent_ids, "assigned_agent_ids", allow_empty=False)
        if not isinstance(execution_id, str) or not execution_id.strip():
            raise TaskError("EXECUTION_ID", "execution_id는 비어 있지 않은 문자열이어야 합니다.")
        already_assigned = self._assigned_agents_by_turn.get(turn, set())
        if set(agents) & already_assigned:
            raise TaskError("DUPLICATE_AGENT_ASSIGNMENT", "같은 구성원을 한 턴의 여러 업무에 배정할 수 없습니다.")
        participants = set(task["participating_department_ids"])
        for agent_id in agents:
            agent = self._agents.get(agent_id)
            if agent is None:
                raise TaskError("UNKNOWN_AGENT", "존재하지 않는 구성원입니다.")
            if agent["role"] not in {"member", "department_leader"} or agent["department_id"] not in participants:
                raise TaskError("AGENT_DEPARTMENT", "실행 구성원과 부서장은 참여 부서에 소속되어야 합니다.")
            try:
                self._agent_states.assert_can_execute(agent_id, turn)
            except AgentStateError as exc:
                raise TaskError(exc.code, str(exc)) from exc

        previous_task = deepcopy(task)
        had_turn_bucket = turn in self._assigned_agents_by_turn
        previous_turn_agents = set(already_assigned)
        try:
            task.update({
                "assigned_agent_ids": agents,
                "assigned_turn": turn,
                "execution_id": execution_id,
            })
            already_assigned.update(agents)
            self._assigned_agents_by_turn[turn] = already_assigned
            self._transition(task, "assigned", turn, "resources_allocated")
            self._resources.allocate_work(execution_id, task["work_type"])
        except ResourceError as exc:
            task.clear()
            task.update(previous_task)
            if had_turn_bucket:
                self._assigned_agents_by_turn[turn] = previous_turn_agents
            else:
                self._assigned_agents_by_turn.pop(turn, None)
            raise TaskError(exc.code, str(exc)) from exc
        except Exception:
            task.clear()
            task.update(previous_task)
            if had_turn_bucket:
                self._assigned_agents_by_turn[turn] = previous_turn_agents
            else:
                self._assigned_agents_by_turn.pop(turn, None)
            raise
        return self.get_task(task_id)

    def start_task(self, task_id: str, actor_id: str, turn: int) -> dict[str, Any]:
        """배정된 구성원이 해당 턴에 업무를 시작합니다."""
        self._validate_turn(turn)
        task = self._tasks.get(task_id)
        if task is None:
            raise TaskError("UNKNOWN_TASK", "존재하지 않는 업무입니다.")
        if task["status"] != "assigned":
            raise TaskError("INVALID_TASK_TRANSITION", "assigned 상태의 업무만 시작할 수 있습니다.")
        if turn != task["assigned_turn"]:
            raise TaskError("TURN_MISMATCH", "업무는 배정된 턴에 시작해야 합니다.")
        if actor_id not in task["assigned_agent_ids"]:
            raise TaskError("TASK_EXECUTION_PERMISSION", "배정된 구성원만 업무를 시작할 수 있습니다.")
        try:
            self._agent_states.assert_can_execute(actor_id, turn)
        except AgentStateError as exc:
            raise TaskError(exc.code, str(exc)) from exc
        task["started_turn"] = turn
        self._transition(task, "in_progress", turn, "work_started")
        return self.get_task(task_id)

    def complete_task(
        self,
        task_id: str,
        actor_id: str,
        completion_event_id: str,
        turn: int,
    ) -> dict[str, Any]:
        """업무 완료 이벤트를 기록하되 연결된 산출물은 별도 완료 처리하도록 둡니다."""
        self._validate_turn(turn)
        task = self._tasks.get(task_id)
        if task is None:
            raise TaskError("UNKNOWN_TASK", "존재하지 않는 업무입니다.")
        if task["status"] != "in_progress":
            raise TaskError("INVALID_TASK_TRANSITION", "in_progress 상태의 업무만 완료할 수 있습니다.")
        if actor_id not in task["assigned_agent_ids"]:
            raise TaskError("TASK_EXECUTION_PERMISSION", "배정된 구성원만 업무를 완료할 수 있습니다.")
        if not isinstance(completion_event_id, str) or not completion_event_id.strip():
            raise TaskError("COMPLETION_EVENT_ID", "completion_event_id는 비어 있지 않은 문자열이어야 합니다.")
        if completion_event_id in self._task_completion_event_ids:
            raise TaskError("DUPLICATE_COMPLETION_EVENT", "업무 완료 이벤트는 한 번만 기록할 수 있습니다.")
        previous_task = deepcopy(task)
        try:
            self._agent_states.assert_can_execute(actor_id, turn)
            task["completion_event_id"] = completion_event_id
            task["completed_turn"] = turn
            self._transition(task, "completed", turn, "completion_event")
            self._resources.record_work_result(task["execution_id"], True)
        except (AgentStateError, ResourceError) as exc:
            task.clear()
            task.update(previous_task)
            raise TaskError(exc.code, str(exc)) from exc
        except Exception:
            task.clear()
            task.update(previous_task)
            raise
        self._task_completion_event_ids.add(completion_event_id)
        return self.get_task(task_id)

    def fail_task(
        self,
        task_id: str,
        actor_id: str,
        failure_event_id: str,
        turn: int,
        failure_reason: str,
    ) -> dict[str, Any]:
        """업무 실패만 기록하고 산출물 완료 상태로 전환하지 않습니다."""
        self._validate_turn(turn)
        task = self._tasks.get(task_id)
        if task is None:
            raise TaskError("UNKNOWN_TASK", "존재하지 않는 업무입니다.")
        if task["status"] != "in_progress":
            raise TaskError("INVALID_TASK_TRANSITION", "in_progress 상태의 업무만 실패 처리할 수 있습니다.")
        if actor_id not in task["assigned_agent_ids"]:
            raise TaskError("TASK_EXECUTION_PERMISSION", "배정된 구성원만 업무 결과를 보고할 수 있습니다.")
        if not isinstance(failure_event_id, str) or not failure_event_id.strip():
            raise TaskError("FAILURE_EVENT_ID", "failure_event_id는 비어 있지 않은 문자열이어야 합니다.")
        if not isinstance(failure_reason, str) or not failure_reason.strip():
            raise TaskError("FAILURE_REASON", "failure_reason은 비어 있지 않은 문자열이어야 합니다.")
        if failure_event_id in self._task_failure_event_ids:
            raise TaskError("DUPLICATE_FAILURE_EVENT", "업무 실패 이벤트는 한 번만 기록할 수 있습니다.")
        previous_task = deepcopy(task)
        try:
            self._agent_states.assert_can_execute(actor_id, turn)
            task["failure_event_id"] = failure_event_id
            task["failure_reason"] = failure_reason
            task["failed_turn"] = turn
            self._transition(task, "failed", turn, "failure_event")
            self._resources.record_work_result(task["execution_id"], False)
        except (AgentStateError, ResourceError) as exc:
            task.clear()
            task.update(previous_task)
            raise TaskError(exc.code, str(exc)) from exc
        except Exception:
            task.clear()
            task.update(previous_task)
            raise
        self._task_failure_event_ids.add(failure_event_id)
        return self.get_task(task_id)

    def complete_output_artifact(
        self,
        task_id: str,
        artifact_id: str,
        actor_id: str,
        completion_event_id: str,
        evidence: Any,
        turn: int,
    ) -> dict[str, Any]:
        """완료된 업무 이벤트를 연결해 담당 산출물을 별도로 완료 처리합니다."""
        self._validate_turn(turn)
        task = self._tasks.get(task_id)
        if task is None:
            raise TaskError("UNKNOWN_TASK", "존재하지 않는 업무입니다.")
        if task["status"] != "completed":
            raise TaskError("TASK_NOT_COMPLETED", "완료된 업무 이벤트가 있어야 산출물을 완료할 수 있습니다.")
        if artifact_id not in task["output_artifact_ids"]:
            raise TaskError("ARTIFACT_TASK_LINK", "업무에 연결되지 않은 산출물입니다.")
        try:
            return self._artifacts.complete_artifact(
                artifact_id,
                actor_id,
                turn,
                completion_event_id,
                evidence,
                source_task_id=task_id,
                task_completion_event_id=task["completion_event_id"],
            )
        except ValueError as exc:
            raise TaskError(getattr(exc, "code", "ARTIFACT_COMPLETION"), str(exc)) from exc

    def get_task(self, task_id: str) -> dict[str, Any]:
        """업무 사전의 독립된 복사본을 반환합니다."""
        task = self._tasks.get(task_id)
        if task is None:
            raise TaskError("UNKNOWN_TASK", "존재하지 않는 업무입니다.")
        return deepcopy(task)

    def dependency_impact(self, artifact_id: str) -> dict[str, list[str]]:
        """선행 산출물의 직접·간접 영향을 받는 산출물과 업무를 조회합니다."""
        impact = self._artifacts.dependency_impact(artifact_id)
        affected_artifacts = set(impact["artifact_ids"])
        affected_tasks = [
            task_id for task_id, task in self._tasks.items()
            if artifact_id in task["required_artifact_ids"]
            or affected_artifacts.intersection(task["required_artifact_ids"])
            or affected_artifacts.intersection(task["output_artifact_ids"])
        ]
        return {
            "artifact_ids": impact["artifact_ids"],
            "task_ids": affected_tasks,
        }

    def snapshot(self) -> dict[str, Any]:
        """업무 상태와 의존성 변경 기록의 독립된 복사본을 반환합니다."""
        return deepcopy({
            "current_turn": self._resources.current_turn,
            "tasks": self._tasks,
            "dependency_history": self._dependency_history,
            "assigned_agents_by_turn": {
                str(turn): sorted(agent_ids)
                for turn, agent_ids in self._assigned_agents_by_turn.items()
            },
        })
