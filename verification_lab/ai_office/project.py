"""30턴 운영 결과에서 중간 달성과 최종 완료를 분리해 평가합니다."""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from .artifacts import ARTIFACT_IDS
from .config import V1_MAX_TURNS


class ProjectEvaluationError(ValueError):
    """프로젝트 완료 평가 입력을 거부할 때 오류 코드를 전달합니다."""

    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


class ProjectEvaluator:
    """완료된 산출물과 리더 이탈 입력으로 중간·최종 결과를 계산합니다."""

    def __init__(self, max_turns: int = V1_MAX_TURNS):
        if isinstance(max_turns, bool) or not isinstance(max_turns, int) or max_turns != V1_MAX_TURNS:
            raise ProjectEvaluationError("MAX_TURNS_FIXED", "v1 프로젝트 운영은 30턴으로 고정합니다.")
        self._max_turns = max_turns
        self._intermediate_achieved = False
        self._history: list[dict[str, Any]] = []

    def evaluate(
        self,
        artifact_snapshot: dict[str, Any],
        current_turn: int,
        leader_exit_occurred: bool,
    ) -> dict[str, Any]:
        """현재 산출물 상태를 평가하고 30턴 전후 결과를 구분합니다."""
        if isinstance(current_turn, bool) or not isinstance(current_turn, int):
            raise ProjectEvaluationError("TURN_TYPE", "current_turn은 정수여야 합니다.")
        if current_turn < 0 or current_turn > self._max_turns:
            raise ProjectEvaluationError("TURN_RANGE", "current_turn은 0~30 사이여야 합니다.")
        if not isinstance(leader_exit_occurred, bool):
            raise ProjectEvaluationError("LEADER_EXIT_TYPE", "leader_exit_occurred는 불리언이어야 합니다.")
        if not isinstance(artifact_snapshot, dict) or not isinstance(artifact_snapshot.get("artifacts"), dict):
            raise ProjectEvaluationError("ARTIFACT_SNAPSHOT_TYPE", "artifacts 객체가 포함된 스냅샷이 필요합니다.")

        artifacts = artifact_snapshot["artifacts"]
        missing = [
            artifact_id for artifact_id in ARTIFACT_IDS
            if artifact_id not in artifacts
            or not isinstance(artifacts[artifact_id], dict)
            or artifacts[artifact_id].get("status") != "completed"
            or not artifacts[artifact_id].get("completion_event_id")
            or not artifacts[artifact_id].get("evidence")
        ]
        unresolved_criteria = [
            artifact_id for artifact_id in ARTIFACT_IDS
            if artifact_id in artifacts
            and isinstance(artifacts[artifact_id], dict)
            and (
                artifacts[artifact_id].get("criteria_status") == "unresolved"
                or artifacts[artifact_id].get("acceptance_criteria") is None
            )
        ]
        requirements_satisfied = not missing and not unresolved_criteria and not leader_exit_occurred
        if requirements_satisfied and current_turn < self._max_turns:
            self._intermediate_achieved = True
        intermediate_achieved = self._intermediate_achieved
        final_completed = requirements_satisfied and current_turn == self._max_turns
        if leader_exit_occurred:
            status = "leader_exit"
        elif unresolved_criteria:
            status = "criteria_unresolved"
        elif missing:
            status = "in_progress"
        elif current_turn < self._max_turns:
            status = "observing_until_turn_30"
        else:
            status = "completed"

        result = {
            "evaluated_turn": current_turn,
            "status": status,
            "missing_artifact_ids": missing,
            "unresolved_criteria_artifact_ids": unresolved_criteria,
            "leader_exit_occurred": leader_exit_occurred,
            "intermediate_achieved": intermediate_achieved,
            "final_completed": final_completed,
        }
        self._history.append(deepcopy(result))
        return deepcopy(result)

    def snapshot(self) -> dict[str, Any]:
        """프로젝트 평가 이력의 독립된 복사본을 반환합니다."""
        return deepcopy({
            "max_turns": self._max_turns,
            "history": self._history,
        })
