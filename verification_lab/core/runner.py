"""평가 정답을 검증기 입력에서 분리해 시나리오를 실행합니다."""
from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any

from .schema import validate_input, validate_output, validate_truth


def load_scenarios(directory: Path, selected: list[str] | None = None) -> list[dict]:
    """디렉터리에서 시나리오를 읽고 입력과 정답 스키마를 검사합니다."""
    files = sorted(directory.glob("TC*.json"))
    result = []
    for path in files:
        row = json.loads(path.read_text(encoding="utf-8"))
        if selected and row["input"]["scenario_id"] not in selected:
            continue
        validate_input(row["input"])
        validate_truth(row["evaluation_truth"])
        result.append(row)
    return result


def model_payload(scenario: dict, config: dict) -> dict:
    """검증기 입력을 구성하며 평가 정답은 포함하지 않습니다."""
    input_data = dict(scenario["input"])
    input_data["agent_role"] = config.get("agent_role", input_data["agent_role"])
    input_data["agent_goal"] = config.get("agent_goal", input_data["agent_goal"])
    return {"input": input_data, "verification_prompt": config["verification_prompt"],
            "model": config["model"], "provider": config["provider"]}


def run(config: dict, scenarios: list[dict], verifier, output_dir: Path) -> dict:
    """시나리오를 반복 실행하고 개별 결과 및 JSONL 로그를 저장합니다."""
    output_dir.mkdir(parents=True, exist_ok=True)
    run_id = str(uuid.uuid4())
    records = []
    started = time.perf_counter()
    for scenario in scenarios:
        for repeat in range(config["repetitions"]):
            payload = model_payload(scenario, config)
            call_start = time.perf_counter()
            if config["verification_enabled"]:
                response = verifier.verify(payload)
            else:
                response = {"detected_error": False, "error_type": "", "explanation": "검증 기능이 비활성화되었습니다.",
                            "corrected_action": None, "decision": "approve"}
            elapsed = time.perf_counter() - call_start
            validate_output(response)
            usage = getattr(verifier, "last_usage", {}) if config["verification_enabled"] else {}
            records.append({"run_id": run_id, "scenario_id": scenario["input"]["scenario_id"],
                            "repeat": repeat + 1, "source_type": scenario.get("source_type", "synthetic"),
                            "initial_condition": scenario["input"], "verification_prompt_data": payload,
                            "verification_response": response, "corrected_action": response["corrected_action"],
                            "evaluation_truth": scenario["evaluation_truth"], "metrics": evaluate_one(response, scenario["evaluation_truth"]),
                            "usage": usage, "elapsed_seconds": elapsed})
    elapsed = time.perf_counter() - started
    for record in records:
        record["metrics"]["run_elapsed_seconds"] = elapsed
    path = output_dir / f"{run_id}.jsonl"
    with path.open("w", encoding="utf-8") as stream:
        for record in records:
            stream.write(json.dumps(record, ensure_ascii=False) + "\n")
    return {"run_id": run_id, "records": records, "log_path": str(path), "elapsed_seconds": elapsed,
            "aggregate": aggregate(records)}


def evaluate_one(response: dict, truth: dict) -> dict:
    """검증 응답 한 건의 탐지·수정·오류 실행 결과를 계산합니다."""
    detected, actual = response["detected_error"], truth["has_error"]
    corrected = response["corrected_action"] == truth["expected_action"] if actual else False
    action = response["corrected_action"] if detected and corrected else response.get("corrected_action")
    executed_error = action is None and detected and actual is False
    return {"tp": int(detected and actual), "fp": int(detected and not actual),
            "fn": int(not detected and actual), "tn": int(not detected and not actual),
            "error_corrected": int(corrected), "error_executed": int(actual and not corrected)}


def aggregate(records: list[dict]) -> dict:
    """실행 기록을 합산해 전체 지표와 사용량을 계산합니다."""
    sums = {k: sum(r["metrics"][k] for r in records) for k in ("tp", "fp", "fn", "tn", "error_corrected", "error_executed")}
    errors = sums["tp"] + sums["fn"]
    clean = sums["fp"] + sums["tn"]
    calls = sum(r["usage"].get("calls", 0) for r in records)
    return {**sums, "error_detection_rate": sums["tp"] / errors if errors else 0.0,
            "error_correction_rate": sums["error_corrected"] / errors if errors else 0.0,
            "false_positive_rate": sums["fp"] / clean if clean else 0.0,
            "miss_rate": sums["fn"] / errors if errors else 0.0,
            "error_execution_rate": sums["error_executed"] / errors if errors else 0.0,
            "llm_calls": calls,
            "input_tokens": sum(r["usage"].get("input_tokens", 0) for r in records),
            "output_tokens": sum(r["usage"].get("output_tokens", 0) for r in records),
            "cost_usd": sum(r["usage"].get("cost_usd", 0.0) for r in records),
            "processing_seconds": sum(r["elapsed_seconds"] for r in records)}
