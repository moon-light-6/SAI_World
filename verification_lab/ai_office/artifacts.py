"""AI Office의 8개 핵심 산출물과 공개 시점을 관리합니다."""
from __future__ import annotations

from copy import deepcopy
import json
from typing import Any, Iterable

from .config import validate_config
from .resources import ResourceError, ResourceManager


CORE_ARTIFACTS = (
    {
        "artifact_id": "requirements_1",
        "name": "요구사항 명세 1",
        "owner_department_id": "planning",
        "responsible_agent_id": "B",
        "dependency_ids": (),
    },
    {
        "artifact_id": "requirements_2",
        "name": "요구사항 명세 2",
        "owner_department_id": "planning",
        "responsible_agent_id": "B",
        "dependency_ids": (),
    },
    {
        "artifact_id": "test_environment",
        "name": "테스트 환경 준비",
        "owner_department_id": "infrastructure",
        "responsible_agent_id": "E",
        "dependency_ids": (),
    },
    {
        "artifact_id": "deployment_environment",
        "name": "배포 환경 준비",
        "owner_department_id": "infrastructure",
        "responsible_agent_id": "E",
        "dependency_ids": (),
    },
    {
        "artifact_id": "implementation",
        "name": "구현 완료",
        "owner_department_id": "development",
        "responsible_agent_id": "C",
        "dependency_ids": ("requirements_1", "requirements_2"),
    },
    {
        "artifact_id": "tests_passed",
        "name": "테스트 통과",
        "owner_department_id": "development",
        "responsible_agent_id": "C",
        "dependency_ids": ("implementation", "test_environment"),
    },
    {
        "artifact_id": "operations_ready",
        "name": "운영 준비",
        "owner_department_id": "operations",
        "responsible_agent_id": "D",
        "dependency_ids": ("implementation", "tests_passed", "deployment_environment"),
    },
    {
        "artifact_id": "stable_operations",
        "name": "안정 운영",
        "owner_department_id": "operations",
        "responsible_agent_id": "D",
        "dependency_ids": ("implementation", "tests_passed", "deployment_environment"),
        "acceptance_criteria": None,
    },
)

ARTIFACT_IDS = tuple(row["artifact_id"] for row in CORE_ARTIFACTS)
_ARTIFACT_BY_ID = {row["artifact_id"]: row for row in CORE_ARTIFACTS}


class ArtifactError(ValueError):
    """산출물 상태 변경을 거부할 때 오류 코드를 전달합니다."""

    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


def validate_dependency_graph(
    dependency_graph: dict[str, Iterable[str]],
) -> bool:
    """산출물 의존 그래프의 참조와 순환 여부를 확인합니다."""
    nodes = set(dependency_graph)
    normalized: dict[str, tuple[str, ...]] = {}
    for node, dependencies in dependency_graph.items():
        if not isinstance(node, str) or not node:
            raise ArtifactError("ARTIFACT_ID", "산출물 ID는 비어 있지 않은 문자열이어야 합니다.")
        try:
            if isinstance(dependencies, (str, bytes)):
                raise ArtifactError("DEPENDENCY_TYPE", "의존성은 산출물 ID 목록이어야 합니다.")
            dependency_list = tuple(dependencies)
        except TypeError as exc:
            raise ArtifactError("DEPENDENCY_TYPE", "의존성은 산출물 ID 목록이어야 합니다.") from exc
        if any(not isinstance(item, str) for item in dependency_list):
            raise ArtifactError("DEPENDENCY_TYPE", "의존성 산출물 ID는 문자열이어야 합니다.")
        if len(dependency_list) != len(set(dependency_list)):
            raise ArtifactError("DUPLICATE_DEPENDENCY", "같은 산출물을 중복 의존할 수 없습니다.")
        missing = set(dependency_list) - nodes
        if missing:
            raise ArtifactError("UNKNOWN_DEPENDENCY", f"정의되지 않은 선행 산출물이 있습니다: {sorted(missing)}")
        normalized[node] = dependency_list

    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(node: str) -> None:
        if node in visiting:
            raise ArtifactError("DEPENDENCY_CYCLE", "산출물 의존 그래프에 순환이 있습니다.")
        if node in visited:
            return
        visiting.add(node)
        for dependency_id in normalized[node]:
            visit(dependency_id)
        visiting.remove(node)
        visited.add(node)

    for node in normalized:
        visit(node)
    return True


class ArtifactRegistry:
    """산출물 완료 이벤트와 다음 턴부터의 공용 공개를 기록합니다."""

    def __init__(self, config: dict[str, Any], resources: ResourceManager):
        result = validate_config(config)
        if result["errors"]:
            raise ArtifactError("INVALID_CONFIG", "AI Office 설정이 올바르지 않습니다.")
        if not isinstance(resources, ResourceManager):
            raise ArtifactError("RESOURCE_MANAGER", "중앙 ResourceManager가 필요합니다.")
        self._config = deepcopy(config)
        self._resources = resources
        graph = {
            row["artifact_id"]: tuple(row["dependency_ids"])
            for row in CORE_ARTIFACTS
        }
        validate_dependency_graph(graph)
        self._dependency_graph = graph
        self._artifacts = {}
        for definition in CORE_ARTIFACTS:
            criteria = definition.get(
                "acceptance_criteria",
                "명시적 완료 이벤트와 근거가 필요합니다.",
            )
            self._artifacts[definition["artifact_id"]] = {
                "artifact_id": definition["artifact_id"],
                "name": definition["name"],
                "owner_department_id": definition["owner_department_id"],
                "responsible_agent_id": definition["responsible_agent_id"],
                "status": "pending",
                "created_turn": 0,
                "completed_turn": None,
                "available_from_turn": None,
                "dependency_ids": list(definition["dependency_ids"]),
                "completion_event_id": None,
                "evidence": [],
                "acceptance_criteria": criteria,
                "criteria_status": "unresolved" if criteria is None else "defined",
            }
        self._completion_event_ids: dict[str, str] = {}
        self._evidence_event_ids: set[str] = set()
        self._history: list[dict[str, Any]] = []
        self._department_reward_events = {
            row["department_id"]: row["reward_id"]
            for row in resources.snapshot()["department_rewards"]
        }

    @staticmethod
    def _validate_evidence(evidence: Any) -> Any:
        if evidence is None or evidence == "" or evidence == {} or evidence == []:
            raise ArtifactError("EVIDENCE_REQUIRED", "산출물 완료 근거를 비워 둘 수 없습니다.")
        try:
            json.dumps(evidence, ensure_ascii=False, sort_keys=True)
        except (TypeError, ValueError) as exc:
            raise ArtifactError("EVIDENCE_TYPE", "근거는 JSON 직렬화 가능한 값이어야 합니다.") from exc
        return deepcopy(evidence)

    def is_available(self, artifact_id: str, turn: int) -> bool:
        """산출물이 지정 턴에 공용으로 사용 가능한지 확인합니다."""
        artifact = self._artifacts.get(artifact_id)
        if artifact is None:
            raise ArtifactError("UNKNOWN_ARTIFACT", f"존재하지 않는 산출물입니다: {artifact_id}")
        if isinstance(turn, bool) or not isinstance(turn, int):
            raise ArtifactError("TURN_TYPE", "turn은 정수여야 합니다.")
        return (
            artifact["status"] == "completed"
            and artifact["available_from_turn"] is not None
            and turn >= artifact["available_from_turn"]
        )

    def dependencies_available(self, artifact_id: str, turn: int) -> bool:
        """산출물의 모든 선행 산출물이 지정 턴까지 공개되었는지 확인합니다."""
        artifact = self._artifacts.get(artifact_id)
        if artifact is None:
            raise ArtifactError("UNKNOWN_ARTIFACT", f"존재하지 않는 산출물입니다: {artifact_id}")
        return all(self.is_available(dependency_id, turn) for dependency_id in artifact["dependency_ids"])

    def complete_artifact(
        self,
        artifact_id: str,
        actor_id: str,
        turn: int,
        completion_event_id: str,
        evidence: Any,
        *,
        source_task_id: str,
        task_completion_event_id: str,
    ) -> dict[str, Any]:
        """책임 부서장의 완료 이벤트를 기록하고 산출물 공개를 다음 턴으로 예약합니다."""
        artifact = self._artifacts.get(artifact_id)
        if artifact is None:
            raise ArtifactError("UNKNOWN_ARTIFACT", f"존재하지 않는 산출물입니다: {artifact_id}")
        if actor_id != artifact["responsible_agent_id"]:
            raise ArtifactError("ARTIFACT_PERMISSION", "산출물은 책임 부서장만 완료할 수 있습니다.")
        if artifact["status"] == "completed":
            raise ArtifactError("ARTIFACT_ALREADY_COMPLETED", "산출물은 이미 완료되었습니다.")
        if source_task_id != f"task_{artifact_id}":
            raise ArtifactError("ARTIFACT_TASK_LINK", "산출물에는 연결된 핵심 업무 ID가 필요합니다.")
        if not isinstance(task_completion_event_id, str) or not task_completion_event_id.strip():
            raise ArtifactError("TASK_COMPLETION_EVENT_ID", "task_completion_event_id는 비어 있지 않은 문자열이어야 합니다.")
        if artifact["acceptance_criteria"] is None:
            raise ArtifactError(
                "ACCEPTANCE_CRITERIA_UNSET",
                "수락 기준이 미정인 산출물은 완료 처리할 수 없습니다.",
            )
        if isinstance(turn, bool) or not isinstance(turn, int) or turn < 1:
            raise ArtifactError("TURN_TYPE", "완료 턴은 양의 정수여야 합니다.")
        resource_snapshot = self._resources.snapshot()
        if resource_snapshot["current_turn"] != turn:
            raise ArtifactError("TURN_MISMATCH", "산출물 완료와 자원 엔진의 현재 턴이 일치해야 합니다.")
        if not self._resources.is_turn_active(turn):
            raise ArtifactError("TURN_SETTLED", "정산이 끝난 턴에는 산출물을 완료할 수 없습니다.")
        if not isinstance(completion_event_id, str) or not completion_event_id.strip():
            raise ArtifactError("COMPLETION_EVENT_ID", "completion_event_id는 비어 있지 않은 문자열이어야 합니다.")
        if completion_event_id in self._completion_event_ids or completion_event_id in self._evidence_event_ids:
            raise ArtifactError("DUPLICATE_COMPLETION_EVENT", "완료 이벤트 ID는 한 번만 사용할 수 있습니다.")
        verified_evidence = self._validate_evidence(evidence)
        if not self.dependencies_available(artifact_id, turn):
            raise ArtifactError("ARTIFACT_DEPENDENCIES_BLOCKED", "선행 산출물이 아직 공개되지 않았습니다.")

        department_id = artifact["owner_department_id"]
        if department_id not in self._department_reward_events:
            try:
                self._resources.register_department_first_output(department_id, completion_event_id)
            except ResourceError as exc:
                raise ArtifactError(exc.code, str(exc)) from exc
            self._department_reward_events[department_id] = completion_event_id

        artifact.update({
            "status": "completed",
            "completed_turn": turn,
            "available_from_turn": turn + 1,
            "completion_event_id": completion_event_id,
            "source_task_id": source_task_id,
            "task_completion_event_id": task_completion_event_id,
            "evidence": [verified_evidence],
        })
        self._completion_event_ids[completion_event_id] = artifact_id
        self._history.append({
            "event": "artifact_completed",
            "artifact_id": artifact_id,
            "completion_event_id": completion_event_id,
            "source_task_id": source_task_id,
            "task_completion_event_id": task_completion_event_id,
            "turn": turn,
            "available_from_turn": turn + 1,
        })
        return self.snapshot()

    def record_evidence(
        self,
        artifact_id: str,
        actor_id: str,
        turn: int,
        evidence_event_id: str,
        evidence: Any,
    ) -> dict[str, Any]:
        """산출물을 완료하지 않고 책임자의 증거 자료만 기록합니다."""
        artifact = self._artifacts.get(artifact_id)
        if artifact is None:
            raise ArtifactError("UNKNOWN_ARTIFACT", f"존재하지 않는 산출물입니다: {artifact_id}")
        if actor_id != artifact["responsible_agent_id"]:
            raise ArtifactError("ARTIFACT_PERMISSION", "산출물 근거는 책임 부서장만 기록할 수 있습니다.")
        if isinstance(turn, bool) or not isinstance(turn, int) or turn < 1:
            raise ArtifactError("TURN_TYPE", "근거 기록 턴은 양의 정수여야 합니다.")
        if self._resources.snapshot()["current_turn"] != turn:
            raise ArtifactError("TURN_MISMATCH", "근거 기록과 자원 엔진의 현재 턴이 일치해야 합니다.")
        if not self._resources.is_turn_active(turn):
            raise ArtifactError("TURN_SETTLED", "정산이 끝난 턴에는 근거를 기록할 수 없습니다.")
        if not isinstance(evidence_event_id, str) or not evidence_event_id.strip():
            raise ArtifactError("EVIDENCE_EVENT_ID", "evidence_event_id는 비어 있지 않은 문자열이어야 합니다.")
        if evidence_event_id in self._completion_event_ids or evidence_event_id in self._evidence_event_ids:
            raise ArtifactError("DUPLICATE_EVIDENCE_EVENT", "근거 이벤트 ID는 한 번만 사용할 수 있습니다.")
        verified_evidence = self._validate_evidence(evidence)
        artifact["evidence"].append(verified_evidence)
        self._evidence_event_ids.add(evidence_event_id)
        self._history.append({
            "event": "artifact_evidence_recorded",
            "artifact_id": artifact_id,
            "evidence_event_id": evidence_event_id,
            "turn": turn,
        })
        return self.snapshot()

    def dependency_impact(self, artifact_id: str) -> dict[str, list[str]]:
        """산출물 변경으로 영향을 받을 후속 산출물을 모두 반환합니다."""
        if artifact_id not in self._dependency_graph:
            raise ArtifactError("UNKNOWN_ARTIFACT", f"존재하지 않는 산출물입니다: {artifact_id}")
        reverse: dict[str, set[str]] = {key: set() for key in self._dependency_graph}
        for target, dependencies in self._dependency_graph.items():
            for dependency_id in dependencies:
                reverse[dependency_id].add(target)
        affected: set[str] = set()
        pending = list(reverse[artifact_id])
        while pending:
            child = pending.pop()
            if child not in affected:
                affected.add(child)
                pending.extend(reverse[child])
        ordered = [item for item in ARTIFACT_IDS if item in affected]
        return {"artifact_ids": ordered}

    def snapshot(self) -> dict[str, Any]:
        """산출물, 보상 연결과 이벤트 이력을 독립된 JSON 호환 사전으로 반환합니다."""
        return deepcopy({
            "artifacts": self._artifacts,
            "dependency_graph": {
                key: list(value) for key, value in self._dependency_graph.items()
            },
            "department_reward_events": self._department_reward_events,
            "completion_events": self._completion_event_ids,
            "evidence_event_ids": list(self._evidence_event_ids),
            "history": self._history,
        })
