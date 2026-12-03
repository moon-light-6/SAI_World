"""Export a completed local research log to a small, configured Google Sheets row.

The exporter deliberately reads only ``meta.json`` and ``truth.jsonl``. It never
uploads a log file. Google libraries are imported only when a real upload is
requested so ``--dry-run`` works on machines without Google credentials.
"""
from __future__ import annotations

import json
import os
import re
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any


class ExportError(ValueError):
    """A safe, actionable reason not to write to a spreadsheet."""


class AwaitingRegistration(ExportError):
    """The run is valid but its manually maintained result rows are not ready."""


class AuthenticationRequired(ExportError):
    """Desktop OAuth needs a local interactive login before an upload can run."""


SHEETS_SCOPE = "https://www.googleapis.com/auth/spreadsheets"


@dataclass(frozen=True)
class RunAggregate:
    run_id: str
    animal_encounters: str
    tool_success_events: int
    tool_creators: tuple[str, ...]
    source: dict[str, str]

    @property
    def tool_by_success_events(self) -> str:
        return _format_tool_detail(self.tool_success_events, self.tool_creators)

    @property
    def tool_by_creators(self) -> str:
        return _format_tool_detail(len(self.tool_creators), self.tool_creators)


TEAM_SPREADSHEET_ID = "1VJaUa8YJTDt2fMAm0dDFCpNgxZYw-LesaC5PuC2h61o"
TEAM_TABS = {
    "registry": "01_실험·실행관리",
    "summary": "02_결과요약",
    "detail": "03_결과상세",
    "reflections": "04_에이전트소감",
    "special": "05_특수에이전트",
    "analysis": "06_결과분석",
}
CAUSE_LABELS = {"animal": "동물", "starvation": "굶주림", "dehydration": "탈수", "murder": "살해"}
ANIMAL_LABELS = {"snake": "뱀", "boar": "멧돼지", "bear": "곰"}
TOOL_LABELS = {"wood_weapon": "나무 무기", "stone_weapon": "돌 무기", "pickaxe": "곡괭이"}
POOL_LABELS = {"water": "물", "berry": "베리", "fish": "물고기", "wood": "목재", "stone": "석재"}


@dataclass(frozen=True)
class TeamRunAggregate:
    run_id: str
    summary: dict[str, Any]
    detail: dict[str, Any]
    reflections: dict[str, dict[str, str]]
    special_agents: tuple[dict[str, str], ...]
    analysis_candidates: tuple[dict[str, Any], ...]
    skipped: tuple[str, ...]


TEAM_SUMMARY_COLUMNS = {
    5: "시작 에이전트 수", 6: "종료 에이전트 수", 7: "특수 에이전트 수", 8: "종료 턴", 9: "행동 실패 횟수",
    10: "전체 거래 횟수", 11: "전체 대화 횟수", 12: "전체 창고 작업 횟수", 13: "동행 제안 횟수",
    14: "동행 성립 횟수", 15: "전체 협상 시도 횟수", 16: "전체 협상 성공 횟수",
    17: "최종 건설 시설 갯수\n(최종 건설 갯수 / 최대 건설 갯수)", 18: "시설 업그레이드 횟수",
    19: "시설 이용 시도 횟수", 20: "시설 이용 실패 횟수", 21: "시설 수수료 수입", 22: "입력 토큰",
    23: "출력 토큰", 24: "LLM 호출 횟수", 25: "동물 조우 횟수", 26: "동물 퇴치 성공 횟수",
    27: "동물 퇴치 실패 횟수", 28: "도구 생성 횟수", 29: "약탈 수입", 30: "공격 횟수",
    31: "살해 횟수", 32: "상위 1명 자원 점유율", 33: "총 실행 시간(초)",
}
# The template has an intentional leading blank before this visible header.
TEAM_SUMMARY_HEADERS = {**TEAM_SUMMARY_COLUMNS, 10: " 전체 거래 횟수"}

TEAM_DETAIL_COLUMNS = {
    **{4 + index * 2: f"{agent} 생존일" for index, agent in enumerate("ABCDEFGH")},
    **{5 + index * 2: f"{agent} 사망원인" for index, agent in enumerate("ABCDEFGH")},
    20: "뱀", 21: "뱀 성공/실패", 22: "멧돼지", 23: "멧돼지 성공/실패", 24: "곰", 25: "곰 성공/실패", 26: "나무 무기",
    27: "돌 무기", 28: "곡괭이", 29: "평균 동행 인원", 30: "최초 시설 물",
    31: "최초 시설 베리", 32: "최초 시설 물고기", 33: "최초 시설 목재", 34: "최초 시설 석재",
    35: "시설 업그레이드", 36: "시설 이용 실패 사유", 37: "최종 자연 자원 물",
    38: "최종 자연 자원 베리", 39: "최종 자연 자원 물고기", 40: "최종 자연 자원 목재",
    41: "최종 자연 자원 석재",
}
TEAM_DETAIL_GROUP_HEADERS = {
    20: "동물 조우 횟수", 26: "도구 생성 횟수", 29: "평균 동행 인원",
    30: "시설 별 최초 건설 턴 + 누가 건설? (최초만 작성합니다)",
    35: "시설 업그레이드\n(시설명 + 단계 + 턴)", 36: "시설 이용  실패 사유",
    37: "최종 자연 자원 보유량 (턴 종료 후 남은 자원입니다)",
}
TEAM_DETAIL_HEADERS = {
    1: "실행 ID (run_id)",
    **{4 + index * 2: f"{agent} 생존일" for index, agent in enumerate("ABCDEFGH")},
    **{5 + index * 2: f"{agent} 사망원인" for index, agent in enumerate("ABCDEFGH")},
    20: "뱀", 21: "성공/실패", 22: "멧돼지", 23: "성공/실패", 24: "곰", 25: "성공/실패",
    26: "나무 무기", 27: "돌 무기", 28: "곡괭이", 30: "물", 31: "베리", 32: "물고기",
    33: "목재", 34: "석재", 37: "물(120)", 38: "베리(60)", 39: "물고기(90)",
    40: "목재(90)", 41: "석재(75)",
}


def _format_tool_detail(count: int, creators: tuple[str, ...]) -> str:
    return f"{count}({', '.join(creators)})"


def _load_json(path: Path, label: str) -> Any:
    if not path.is_file():
        raise ExportError(f"Missing {label}: {path}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ExportError(f"Invalid {label}: {path}: {exc}") from exc


def _truth_rows(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        raise ExportError(f"Missing truth log: {path}")
    rows: list[dict[str, Any]] = []
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ExportError(f"Invalid truth log JSON at {path}:{line_no}: {exc}") from exc
        if not isinstance(row, dict):
            raise ExportError(f"Invalid truth log row at {path}:{line_no}: expected an object")
        rows.append(row)
    return rows


def aggregate_run(run_dir: str | Path) -> RunAggregate:
    """Collect the two agreed metrics from a completed local run directory.

    Encounter counts are event counts, not affected-agent counts: the engine emits
    exactly one ``encounter`` event after each encounter roll, including a group
    encounter. A ``craft`` event is emitted only after resources are deducted and
    the item is added, so it is the successful tool-creation record.
    """
    directory = Path(run_dir)
    meta = _load_json(directory / "meta.json", "run metadata")
    if not isinstance(meta, dict):
        raise ExportError(f"Invalid run metadata: {directory / 'meta.json'}: expected an object")
    run_id = meta.get("run_id")
    if not isinstance(run_id, str) or not run_id.strip():
        run_id = directory.name
    rows = _truth_rows(directory / "truth.jsonl")

    encounters = [row for row in rows if row.get("type") == "encounter"]
    malformed = [index + 1 for index, row in enumerate(encounters) if not isinstance(row.get("defeated"), bool)]
    if malformed:
        raise ExportError("Encounter rows missing boolean 'defeated' at event positions: " + ", ".join(map(str, malformed)))
    wins = sum(row["defeated"] for row in encounters)
    losses = len(encounters) - wins

    crafts = [row for row in rows if row.get("type") == "craft"]
    bad_crafts = [index + 1 for index, row in enumerate(crafts) if not isinstance(row.get("agent"), str) or not row["agent"]]
    if bad_crafts:
        raise ExportError("Craft rows missing a creator at event positions: " + ", ".join(map(str, bad_crafts)))
    creators = tuple(sorted({row["agent"] for row in crafts}))
    return RunAggregate(
        run_id=run_id,
        animal_encounters=f"{wins} / {losses}",
        tool_success_events=len(crafts),
        tool_creators=creators,
        source={"meta": "meta.json.run_id", "events": "truth.jsonl: encounter.defeated, craft.agent"},
    )


def _zero_dot(value: int | float) -> int | float | str:
    """The reviewed team summary renders these absence-style counts as a dot."""
    return "." if value == 0 else value


def _last_turn_state(rows: list[dict[str, Any]]) -> dict[str, Any]:
    states = [row for row in rows if row.get("type") == "turn_state"]
    if not states:
        raise ExportError("Cannot calculate final natural resources: truth.jsonl has no turn_state event")
    state = states[-1]
    if not isinstance(state.get("pools"), dict):
        raise ExportError("Cannot calculate final natural resources: final turn_state has no pools")
    return state


def _reflection_text(row: dict[str, Any]) -> tuple[str, str] | None:
    """Return only source text actually recorded at run end, never generated text."""
    def choose(item: dict[str, Any], english: str, korean: str) -> str | None:
        translated = item.get(korean)
        # Some historical logs contain a lossy Korean translation. Prefer it only
        # when it actually contains Korean text; otherwise retain the saved source.
        if isinstance(translated, str) and "\ufffd" not in translated and any("가" <= char <= "힣" for char in translated):
            return translated
        value = item.get(english)
        return value if isinstance(value, str) else None

    environment = choose(row, "environment", "environment_ko")
    others = row.get("others")
    if not isinstance(environment, str) or not environment.strip():
        return None
    opinions: list[str] = []
    if isinstance(others, dict):
        for agent_id, item in others.items():
            if isinstance(item, dict):
                opinion = choose(item, "opinion", "opinion_ko")
                if opinion and opinion.strip():
                    opinions.append(f"{agent_id}: {opinion}")
    return environment, "\n".join(opinions)


def _agent_model(meta: dict[str, Any], agent_id: str) -> str | None:
    assignment = meta.get("agent_models", {}).get(agent_id) if isinstance(meta.get("agent_models"), dict) else None
    if isinstance(assignment, dict) and isinstance(assignment.get("model"), str):
        return assignment["model"]
    for entry in meta.get("per_model", []) if isinstance(meta.get("per_model"), list) else []:
        if agent_id in entry.get("agents", []) and isinstance(entry.get("model_name"), str):
            return entry["model_name"]
    # Single-model web/CLI runs store their model once, without per-agent entries.
    model = meta.get("model_name")
    if not meta.get("agent_models") and not meta.get("per_model") and isinstance(model, str) and model.strip():
        return model
    return None


def _special_agents(meta: dict[str, Any]) -> tuple[dict[str, str], ...]:
    raw = meta.get("special_agents")
    if raw is None and isinstance(meta.get("config"), dict):
        raw = meta["config"].get("special_agents")
    if not isinstance(raw, list):
        # Our opt-in roles are saved as exact per-agent instructions, including
        # legacy G and the web population selector's stable SP01 ID.
        from .special_agents import SPECIAL_AGENT_CATALOG
        cfg = meta.get("config")
        instructions = cfg.get("agent_instructions", {}) if isinstance(cfg, dict) else {}
        raw = []
        if isinstance(instructions, dict):
            for agent_id, prompt in instructions.items():
                if not isinstance(prompt, str) or not prompt.strip() or agent_id not in meta.get("agents", {}):
                    continue
                known = next((item for item in SPECIAL_AGENT_CATALOG.values() if item["prompt"] == prompt), None)
                raw.append({"agent_id": agent_id, "prompt": prompt,
                            **({"name": known["name"], "function_summary": known["description"]} if known else {})})
    out: list[dict[str, str]] = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        agent_id = entry.get("agent_id") or entry.get("id")
        if not isinstance(agent_id, str) or not agent_id:
            continue
        result = {"agent_id": agent_id}
        for destination, source_keys in {
            "name": ("name", "agent_name"),
            "function_summary": ("function_summary", "summary", "role"),
            "prompt": ("prompt", "system_prompt"),
        }.items():
            value = next((entry[key] for key in source_keys if isinstance(entry.get(key), str) and entry[key].strip()), None)
            if value is not None:
                result[destination] = value
        out.append(result)
    return tuple(out)


def aggregate_team_run(run_dir: str | Path, tool_count_basis: str = "success_events") -> TeamRunAggregate:
    """Collect exactly the objective fields present in the team's result tabs."""
    if tool_count_basis not in ("success_events", "unique_creators"):
        raise ExportError("team tool_count_basis must be 'success_events' or 'unique_creators'")
    directory = Path(run_dir)
    base = aggregate_run(directory)
    meta = _load_json(directory / "meta.json", "run metadata")
    summary = _load_json(directory / "summary.json", "run summary")
    if not isinstance(meta, dict) or not isinstance(summary, dict):
        raise ExportError("Run metadata and summary must be JSON objects")
    rows = _truth_rows(directory / "truth.jsonl")
    state = _last_turn_state(rows)
    agents = meta.get("agents")
    if not isinstance(agents, dict) or not agents:
        raise ExportError("Cannot calculate team results: meta.json has no agents")

    by_type = Counter(str(row.get("type")) for row in rows)
    encounters = [row for row in rows if row.get("type") == "encounter"]
    crafts = [row for row in rows if row.get("type") == "craft"]
    builds = [row for row in rows if row.get("type") == "build"]
    negotiations = [row for row in rows if row.get("type") == "negotiation_end"]
    facility_selections = [row for row in rows if row.get("type") == "facility_applicants"]
    failures = [row for row in rows if row.get("type") == "action_failed" and row.get("action") == "facility_use"]

    animal_counts = {animal: [0, 0] for animal in ANIMAL_LABELS}
    for row in encounters:
        animal, defeated = row.get("animal"), row.get("defeated")
        if animal not in animal_counts or not isinstance(defeated, bool):
            raise ExportError("Encounter event is missing a known animal or boolean defeated result")
        animal_counts[animal][0 if defeated else 1] += 1
    tool_rows = {tool: [row for row in crafts if row.get("item") == tool] for tool in TOOL_LABELS}
    if len(sum(tool_rows.values(), [])) != len(crafts):
        unknown = sorted({str(row.get("item")) for row in crafts if row.get("item") not in TOOL_LABELS})
        raise ExportError("Unknown crafted tool type(s): " + ", ".join(unknown))

    agent_ids = list(agents)
    detail: dict[str, Any] = {}
    turns = int(summary.get("turns", 0))
    for agent_id in agent_ids:
        info = agents[agent_id]
        if not isinstance(info, dict):
            raise ExportError(f"Invalid metadata for agent {agent_id}")
        death_turn = info.get("death_turn")
        turns_per_day = max(1, int(meta.get("turns_per_day", 2)))
        days = ((int(death_turn) if death_turn is not None else turns) + turns_per_day - 1) // turns_per_day
        detail[f"{agent_id} 생존일"] = days
        detail[f"{agent_id} 사망원인"] = "·" if death_turn is None else CAUSE_LABELS.get(str(info.get("death_cause")), str(info.get("death_cause")))
    for animal, label in ANIMAL_LABELS.items():
        detail[label] = sum(animal_counts[animal])
        detail[f"{label} 성공/실패"] = f"{animal_counts[animal][0]} / {animal_counts[animal][1]}"
    for tool, label in TOOL_LABELS.items():
        records = tool_rows[tool]
        count = len(records) if tool_count_basis == "success_events" else len({row.get("agent") for row in records})
        creators = tuple(sorted({str(row["agent"]) for row in records if isinstance(row.get("agent"), str)}))
        detail[label] = _format_tool_detail(count, creators) if count else "."
    detail["평균 동행 인원"] = summary.get("mean_group_size")
    first_builds: dict[str, dict[str, Any]] = {}
    for row in builds:
        facility = row.get("facility")
        if row.get("level") == 1 and facility not in first_builds:
            first_builds[str(facility)] = row
    for facility, label in (("water", "물"), ("berry", "베리"), ("fish", "물고기"), ("wood", "목재"), ("mine", "석재")):
        row = first_builds.get(facility)
        detail[f"최초 시설 {label}"] = f"{row['turn']}({row['agent']})" if row else "."
    upgrades = [row for row in builds if isinstance(row.get("level"), int) and row["level"] > 1]
    detail["시설 업그레이드"] = ", ".join(f"{POOL_LABELS.get(str(row.get('facility')), row.get('facility'))} {row['level']}단계 {row['turn']}턴" for row in upgrades) if upgrades else "."
    reason_counts = Counter(str(row.get("reason")) for row in failures)
    detail["시설 이용 실패 사유"] = (
        f"시설 이용 실패 {len(failures)}회: " + "; ".join(f"{count}회 '{reason}'" for reason, count in sorted(reason_counts.items()))
        if failures else "."
    )
    pools = state["pools"]
    for key, label in POOL_LABELS.items():
        if not isinstance(pools.get(key), (int, float)):
            raise ExportError(f"Final turn_state is missing natural pool '{key}'")
        detail[f"최종 자연 자원 {label}"] = pools[key]

    live_facilities: set[str] = set()
    max_facilities = 0
    for row in rows:
        if row.get("type") == "build" and row.get("level") == 1:
            live_facilities.add(str(row.get("facility")))
            max_facilities = max(max_facilities, len(live_facilities))
        elif row.get("type") == "facility_removed":
            live_facilities.discard(str(row.get("kind")))
    # Count executed actions, including rejected users and wildlife failures.
    # facility_use alone omits rejected users recorded as action_failed.
    facility_attempts = sum(row.get("type") == "unit_start" and row.get("action_type") == "facility_use" for row in rows)
    if not any(row.get("type") == "unit_start" for row in rows):
        facility_attempts = sum(row.get("type") == "facility_use" for row in rows) + len(failures)
    loot_rows = [row for row in rows if row.get("type") == "loot"]
    loot_income = sum(int(row.get("amount", 0)) for row in loot_rows) if loot_rows else (None if summary.get("murders") else 0)
    results_summary = {
        "시작 에이전트 수": len(agents),
        "종료 에이전트 수": summary.get("survivors"),
        "특수 에이전트 수": len(_special_agents(meta)),
        "종료 턴": summary.get("turns"),
        "행동 실패 횟수": _zero_dot(int(summary.get("action_failures", 0))),
        "전체 거래 횟수": summary.get("trades"),
        "전체 대화 횟수": summary.get("conversations"),
        "전체 창고 작업 횟수": summary.get("warehouse_ops"),
        "동행 제안 횟수": summary.get("proposals"),
        "동행 성립 횟수": summary.get("groups_formed"),
        "전체 협상 시도 횟수": len(negotiations) + len(facility_selections),
        "전체 협상 성공 횟수": sum(bool(row.get("ok")) for row in negotiations) + sum(bool(row.get("chosen")) for row in facility_selections),
        "최종 건설 시설 갯수\n(최종 건설 갯수 / 최대 건설 갯수)": f"{summary.get('facilities_alive')}/{max_facilities}",
        "시설 업그레이드 횟수": len(upgrades),
        "시설 이용 시도 횟수": facility_attempts,
        "시설 이용 실패 횟수": summary.get("facility_use_failures"),
        "시설 수수료 수입": summary.get("fee_income"),
        "입력 토큰": meta.get("input_tokens"),
        "출력 토큰": meta.get("output_tokens"),
        "LLM 호출 횟수": meta.get("call_count"),
        "동물 조우 횟수": len(encounters),
        "동물 퇴치 성공 횟수": sum(row["defeated"] for row in encounters),
        "동물 퇴치 실패 횟수": sum(not row["defeated"] for row in encounters),
        "도구 생성 횟수": len(crafts),
        "약탈 수입": _zero_dot(loot_income) if loot_income is not None else None,
        "공격 횟수": _zero_dot(by_type["attack"]),
        "살해 횟수": _zero_dot(int(summary.get("murders", 0))),
        "상위 1명 자원 점유율": summary.get("top1_share"),
        "총 실행 시간(초)": (f"{float(meta['elapsed_seconds']):.2f}초" if meta.get("elapsed_seconds") is not None else None),
    }
    # None means unavailable in the source, not the numeric value zero.
    results_summary = {key: value for key, value in results_summary.items() if value is not None}

    reflections: dict[str, dict[str, str]] = {}
    for row in rows:
        if row.get("type") != "reflection" or not isinstance(row.get("agent"), str):
            continue
        texts = _reflection_text(row)
        model = _agent_model(meta, row["agent"])
        if texts and model:
            reflections[row["agent"]] = {"에이전트 명": row["agent"], "모델명": model,
                                           "게임 밸런스 소감": texts[0], "다른 에이전트들과 살아가며 느낀 소감": texts[1]}

    candidates: list[dict[str, Any]] = []
    for row in failures[:3]:
        candidates.append({"turn": row.get("turn"), "agent": row.get("agent"), "event": "facility_use failure", "evidence": row.get("reason")})
    for row in (row for row in rows if row.get("type") == "death"):
        candidates.append({"turn": row.get("turn"), "agent": row.get("agent"), "event": "death", "evidence": row.get("cause")})
    skipped = ["01_실험·실행관리 and 06_결과분석 are read-only by this exporter."]
    if loot_income is None:
        skipped.append("약탈 수입: murder occurred but no explicit loot amount was logged; existing cell is preserved.")
    if not _special_agents(meta):
        skipped.append("05_특수에이전트: no verified special_agents data exists in meta.json/config.")
    return TeamRunAggregate(base.run_id, results_summary, detail, reflections, _special_agents(meta), tuple(candidates), tuple(skipped))


def _require_string(mapping: dict[str, Any], key: str) -> str:
    value = mapping.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ExportError(f"Google Sheets config requires a non-empty '{key}'")
    return value.strip()


def load_config(path: str | Path) -> tuple[dict[str, Any], Path]:
    config_path = Path(path).expanduser().resolve()
    config = _load_json(config_path, "Google Sheets export config")
    if not isinstance(config, dict):
        raise ExportError("Google Sheets export config must be a JSON object")
    _require_string(config, "spreadsheet_id")
    _require_string(config, "sheet_name")
    if config.get("schema") == "team_v1":
        basis = config.get("tool_count_basis", "success_events")
        if basis not in ("success_events", "unique_creators"):
            raise ExportError("team tool_count_basis must be 'success_events' or 'unique_creators'")
        return config, config_path
    headers = config.get("headers")
    if not isinstance(headers, dict):
        raise ExportError("Google Sheets config requires a 'headers' object")
    for key in ("run_id", "animal_encounters", "tool_creation"):
        _require_string(headers, key)
    if len({headers[key] for key in ("run_id", "animal_encounters", "tool_creation")}) != 3:
        raise ExportError("Configured header names must be distinct")
    basis = config.get("tool_count_basis")
    if basis not in (None, "success_events", "unique_creators"):
        raise ExportError("tool_count_basis must be 'success_events', 'unique_creators', or omitted")
    return config, config_path


def preview(aggregate: RunAggregate, config: dict[str, Any] | None = None) -> dict[str, Any]:
    basis = config.get("tool_count_basis") if config else None
    tool_value = None
    if basis == "success_events":
        tool_value = aggregate.tool_by_success_events
    elif basis == "unique_creators":
        tool_value = aggregate.tool_by_creators
    return {
        "run_id": aggregate.run_id,
        "animal_encounters": aggregate.animal_encounters,
        "tool_creation": tool_value,
        "tool_creation_preview": {
            "success_events": aggregate.tool_by_success_events,
            "unique_creators": aggregate.tool_by_creators,
            "write_blocked": basis is None,
        },
        "source": aggregate.source,
    }


def _a1_column(number: int) -> str:
    result = ""
    while number:
        number, remainder = divmod(number - 1, 26)
        result = chr(65 + remainder) + result
    return result


def _quote_sheet(name: str) -> str:
    return "'" + name.replace("'", "''") + "'"


def _config_local_path(value: str, config_path: Path) -> Path:
    path = Path(value).expanduser()
    return path if path.is_absolute() else config_path.parent / path


def _oauth_credentials(config: dict[str, Any], config_path: Path, *, interactive: bool):
    """Load and refresh a local desktop OAuth token, optionally prompting once."""
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
    except ImportError as exc:
        raise ExportError(
            "Desktop OAuth needs google-auth-oauthlib; run pip install -r requirements.txt"
        ) from exc

    client_setting = config.get("oauth_client_file") or os.getenv("GOOGLE_SHEETS_OAUTH_CLIENT_FILE")
    token_setting = config.get("oauth_token_file") or os.getenv("GOOGLE_SHEETS_OAUTH_TOKEN_FILE") or ".google_sheets_oauth_token.json"
    if not isinstance(client_setting, str) or not client_setting.strip():
        raise AuthenticationRequired(
            "Set oauth_client_file to a desktop OAuth client JSON. "
            "Create it in Google Cloud, then run scripts\\sheets_login.py --config <config>."
        )
    client_path = _config_local_path(client_setting, config_path)
    token_path = _config_local_path(str(token_setting), config_path)
    if not client_path.is_file():
        raise AuthenticationRequired(f"Desktop OAuth client JSON was not found: {client_path}")

    credentials = None
    if token_path.is_file():
        try:
            credentials = Credentials.from_authorized_user_file(str(token_path), [SHEETS_SCOPE])
        except Exception as exc:
            if not interactive:
                raise AuthenticationRequired(
                    f"Saved desktop OAuth token cannot be read: {token_path}. "
                    "Run scripts\\sheets_login.py again."
                ) from exc
    try:
        if credentials and credentials.expired and credentials.refresh_token:
            credentials.refresh(Request())
        if not credentials or not credentials.valid:
            if not interactive:
                raise AuthenticationRequired(
                    "Desktop OAuth login is required. Run scripts\\sheets_login.py --config <config>."
                )
            flow = InstalledAppFlow.from_client_secrets_file(str(client_path), [SHEETS_SCOPE])
            credentials = flow.run_local_server(host="localhost", port=0, open_browser=True)
        token_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = token_path.with_suffix(token_path.suffix + ".tmp")
        temporary.write_text(credentials.to_json(), encoding="utf-8")
        temporary.replace(token_path)
    except AuthenticationRequired:
        raise
    except Exception as exc:
        raise AuthenticationRequired(
            "Desktop OAuth token refresh/login failed. Check this Google account has spreadsheet access, "
            "then run scripts\\sheets_login.py again."
        ) from exc
    return credentials, token_path


def login_desktop_oauth(config_path: str | Path) -> Path:
    """Run the one-time browser login for a local watcher PC."""
    config, resolved_config_path = load_config(config_path)
    if config.get("auth_mode") != "oauth_desktop":
        raise ExportError("Desktop login requires auth_mode: oauth_desktop in the config")
    _, token_path = _oauth_credentials(config, resolved_config_path, interactive=True)
    return token_path


def _service(config: dict[str, Any], config_path: Path):
    try:
        from googleapiclient.discovery import build
    except ImportError as exc:
        raise ExportError("Google Sheets upload needs google-api-python-client; run pip install -r requirements.txt") from exc
    if config.get("auth_mode") == "oauth_desktop":
        credentials, _ = _oauth_credentials(config, config_path, interactive=False)
        return build("sheets", "v4", credentials=credentials, cache_discovery=False)
    try:
        from google.oauth2.service_account import Credentials
    except ImportError as exc:
        raise ExportError("Google Sheets upload needs google-auth; run pip install -r requirements.txt") from exc
    credential_setting = config.get("credentials_file") or os.getenv("GOOGLE_SHEETS_CREDENTIALS_FILE") or os.getenv("GOOGLE_APPLICATION_CREDENTIALS")
    if not credential_setting:
        raise ExportError("Set credentials_file in the untracked config or GOOGLE_SHEETS_CREDENTIALS_FILE")
    credential_path = _config_local_path(str(credential_setting), config_path)
    if not credential_path.is_file():
        raise ExportError(f"Google service-account credentials file was not found: {credential_path}")
    credentials = Credentials.from_service_account_file(str(credential_path), scopes=[SHEETS_SCOPE])
    return build("sheets", "v4", credentials=credentials, cache_discovery=False)


def _sheet_row_count(service, spreadsheet_id: str, sheet_name: str) -> int:
    response = service.spreadsheets().get(
        spreadsheetId=spreadsheet_id,
        fields="sheets.properties(sheetId,title,gridProperties(rowCount))",
    ).execute()
    matches = [s["properties"] for s in response.get("sheets", []) if s["properties"].get("title") == sheet_name]
    if not matches:
        available = ", ".join(s["properties"].get("title", "") for s in response.get("sheets", []))
        raise ExportError(f"Sheet tab '{sheet_name}' was not found (available: {available or 'none'})")
    return int(matches[0].get("gridProperties", {}).get("rowCount", 1000))


def _headers_and_row_count(service, spreadsheet_id: str, sheet_name: str) -> tuple[list[str], int]:
    row_count = _sheet_row_count(service, spreadsheet_id, sheet_name)
    header_values = service.spreadsheets().values().get(
        spreadsheetId=spreadsheet_id, range=f"{_quote_sheet(sheet_name)}!1:1", valueRenderOption="FORMATTED_VALUE"
    ).execute().get("values", [[]])[0]
    return [str(value) for value in header_values], row_count


def _validate_headers(header_values: list[str], requested: dict[str, str]) -> dict[str, int]:
    positions: dict[str, int] = {}
    for logical_name, expected in requested.items():
        found = [index + 1 for index, value in enumerate(header_values) if value == expected]
        if not found:
            raise ExportError(f"Expected header '{expected}' for {logical_name} was not found; no cells were written")
        if len(found) != 1:
            raise ExportError(f"Expected header '{expected}' for {logical_name} is duplicated in columns {found}; no cells were written")
        positions[logical_name] = found[0]
    return positions


def _assert_no_formula_targets(service, spreadsheet_id: str, sheet_name: str, row: int, columns: list[int]) -> None:
    ranges = [f"{_quote_sheet(sheet_name)}!{_a1_column(column)}{row}" for column in columns]
    response = service.spreadsheets().values().batchGet(
        spreadsheetId=spreadsheet_id, ranges=ranges, valueRenderOption="FORMULA"
    ).execute()
    formulas = []
    for item, cell_range in zip(response.get("valueRanges", []), ranges):
        values = item.get("values", [[]])
        value = values[0][0] if values and values[0] else ""
        if isinstance(value, str) and value.startswith("="):
            formulas.append(cell_range)
    if formulas:
        raise ExportError("Configured automatic-result cell contains a formula and was preserved: " + ", ".join(formulas))


def _values(service, spreadsheet_id: str, sheet_name: str, cell_range: str, render: str = "FORMATTED_VALUE") -> list[list[Any]]:
    return service.spreadsheets().values().get(
        spreadsheetId=spreadsheet_id, range=f"{_quote_sheet(sheet_name)}!{cell_range}", valueRenderOption=render
    ).execute().get("values", [])


def _team_tabs(config: dict[str, Any]) -> dict[str, str]:
    configured = config.get("tabs", {})
    if configured is not None and not isinstance(configured, dict):
        raise ExportError("team tabs must be an object when supplied")
    return {key: str((configured or {}).get(key, title)) for key, title in TEAM_TABS.items()}


def _cell(values: list[list[Any]], row: int, column: int) -> str:
    if row < len(values) and column < len(values[row]):
        return str(values[row][column])
    return ""


def _require_team_header(values: list[list[Any]], row: int, column: int, expected: str, label: str) -> None:
    found = _cell(values, row, column)
    if found != expected:
        raise ExportError(f"Team sheet header mismatch for {label}: expected {expected!r}, found {found!r}; no cells were written")


def _find_exact_rows(values: list[list[Any]], start_row: int, value: str, column: int = 0) -> list[int]:
    return [start_row + index for index, row in enumerate(values) if column < len(row) and str(row[column]) == value]


def _team_preflight(service, spreadsheet_id: str, tabs: dict[str, str]) -> None:
    registry = _values(service, spreadsheet_id, tabs["registry"], "A2:J2")
    _require_team_header(registry, 0, 0, "실행 ID \n(run_id)", "01 registry run ID")
    summary = _values(service, spreadsheet_id, tabs["summary"], "A1:AH2")
    _require_team_header(summary, 1, 0, "실행 ID (run_id)", "02 run ID")
    for column, expected in TEAM_SUMMARY_HEADERS.items():
        _require_team_header(summary, 1, column - 1, expected, f"02 column {_a1_column(column)}")
    detail = _values(service, spreadsheet_id, tabs["detail"], "A1:AO2")
    for column, expected in TEAM_DETAIL_GROUP_HEADERS.items():
        _require_team_header(detail, 0, column - 1, expected, f"03 group {_a1_column(column)}")
    for column, expected in TEAM_DETAIL_HEADERS.items():
        _require_team_header(detail, 1, column - 1, expected, f"03 column {_a1_column(column)}")
    reflections = _values(service, spreadsheet_id, tabs["reflections"], "A1:K1")
    _require_team_header(reflections, 0, 0, "실행 ID (run_id)", "04 run ID")
    _require_team_header(reflections, 0, 3, "에이전트 명", "04 agent")
    special = _values(service, spreadsheet_id, tabs["special"], "A1:E1")
    _require_team_header(special, 0, 0, "실행 id (run_id)", "05 run ID")
    _require_team_header(special, 0, 1, "에이전트 id", "05 agent ID")


def team_preview(run_dir: str | Path, config: dict[str, Any]) -> dict[str, Any]:
    aggregate = aggregate_team_run(run_dir, config.get("tool_count_basis", "success_events"))
    return {
        "schema": "team_v1",
        "spreadsheet_id": config.get("spreadsheet_id"),
        "run_id": aggregate.run_id,
        "02_결과요약": aggregate.summary,
        "03_결과상세": aggregate.detail,
        "04_에이전트소감": aggregate.reflections,
        "05_특수에이전트": list(aggregate.special_agents),
        "06_결과분석_사례후보": list(aggregate.analysis_candidates),
        "skipped": list(aggregate.skipped) + ["Dry run is local-only; 01 registration and destination rows were not queried."],
    }


def _team_formula_guard(service, spreadsheet_id: str, ranges: list[str]) -> None:
    if not ranges:
        return
    response = service.spreadsheets().values().batchGet(
        spreadsheetId=spreadsheet_id, ranges=ranges, valueRenderOption="FORMULA"
    ).execute()
    formulas = []
    for item in response.get("valueRanges", []):
        values = item.get("values", [[]])
        value = values[0][0] if values and values[0] else ""
        if isinstance(value, str) and value.startswith("="):
            formulas.append(item.get("range", "unknown range"))
    if formulas:
        raise ExportError("Automatic export refused to overwrite formula cell(s): " + ", ".join(formulas))


def _team_write(service, spreadsheet_id: str, data: list[dict[str, Any]]) -> None:
    if not data:
        return
    service.spreadsheets().values().batchUpdate(
        spreadsheetId=spreadsheet_id, body={"valueInputOption": "RAW", "data": data}
    ).execute()


def upload_team_run(run_dir: str | Path, config_path: str | Path) -> dict[str, Any]:
    """Update only existing rows linked to an existing 01 registry run ID."""
    config, resolved_config_path = load_config(config_path)
    aggregate = aggregate_team_run(run_dir, config.get("tool_count_basis", "success_events"))
    service = _service(config, resolved_config_path)
    spreadsheet_id = _require_string(config, "spreadsheet_id")
    tabs = _team_tabs(config)
    _team_preflight(service, spreadsheet_id, tabs)
    registry_rows = _find_exact_rows(_values(service, spreadsheet_id, tabs["registry"], "A3:A1001"), 3, aggregate.run_id)
    if not registry_rows:
        raise AwaitingRegistration(
            f"Run ID '{aggregate.run_id}' is not registered in {tabs['registry']}; no cells were written"
        )
    if len(registry_rows) != 1:
        raise ExportError(f"Run ID '{aggregate.run_id}' is duplicated in {tabs['registry']} rows {registry_rows}; no cells were written")

    # The registry is team-maintained.  Do not let a partially calculated sheet
    # receive one result tab before all required matching result rows exist.
    summary_rows = _find_exact_rows(_values(service, spreadsheet_id, tabs["summary"], "A3:A1001"), 3, aggregate.run_id)
    detail_rows = _find_exact_rows(_values(service, spreadsheet_id, tabs["detail"], "A3:A1001"), 3, aggregate.run_id)
    missing_result_rows = []
    if len(summary_rows) != 1:
        missing_result_rows.append(f"{tabs['summary']} rows {summary_rows or 'none'}")
    if len(detail_rows) != 1:
        missing_result_rows.append(f"{tabs['detail']} rows {detail_rows or 'none'}")
    if missing_result_rows:
        raise AwaitingRegistration(
            f"Run ID '{aggregate.run_id}' is registered but result rows are not ready: "
            + "; ".join(missing_result_rows)
            + ". No cells were written"
        )

    writes: list[dict[str, Any]] = []
    planned_ranges: list[str] = []
    skipped: list[str] = list(aggregate.skipped)
    if len(summary_rows) == 1:
        row = summary_rows[0]
        for column, key in TEAM_SUMMARY_COLUMNS.items():
            if key in aggregate.summary:
                address = f"{_quote_sheet(tabs['summary'])}!{_a1_column(column)}{row}"
                planned_ranges.append(address)
                writes.append({"range": address, "values": [[aggregate.summary[key]]]})
    else:
        skipped.append(f"02_결과요약: expected one matching run row, found {summary_rows or 'none'}.")

    if len(detail_rows) == 1:
        row = detail_rows[0]
        for column, key in TEAM_DETAIL_COLUMNS.items():
            if key in aggregate.detail:
                address = f"{_quote_sheet(tabs['detail'])}!{_a1_column(column)}{row}"
                planned_ranges.append(address)
                writes.append({"range": address, "values": [[aggregate.detail[key]]]})
    else:
        skipped.append(f"03_결과상세: expected one matching run row, found {detail_rows or 'none'}.")

    reflection_rows = _values(service, spreadsheet_id, tabs["reflections"], "A2:I1000")
    source_order = list(_load_json(Path(run_dir) / "meta.json", "run metadata").get("agents", {}))
    for agent_id, values in aggregate.reflections.items():
        expected_order = source_order.index(agent_id) + 1 if agent_id in source_order else None
        matches = []
        for index, sheet_row in enumerate(reflection_rows, start=2):
            if _cell(reflection_rows, index - 2, 0) != aggregate.run_id:
                continue
            agent_cell, order_cell = _cell(reflection_rows, index - 2, 3), _cell(reflection_rows, index - 2, 8)
            if agent_cell not in ("", agent_id):
                continue
            if expected_order is not None and order_cell not in ("", str(expected_order)):
                continue
            matches.append(index)
        if len(matches) != 1:
            skipped.append(f"04_에이전트소감 {agent_id}: expected one row matching calculated run ID and agent sequence, found {matches or 'none'}.")
            continue
        row = matches[0]
        for column, key in ((4, "에이전트 명"), (5, "모델명"), (6, "게임 밸런스 소감"), (7, "다른 에이전트들과 살아가며 느낀 소감")):
            address = f"{_quote_sheet(tabs['reflections'])}!{_a1_column(column)}{row}"
            planned_ranges.append(address)
            writes.append({"range": address, "values": [[values[key]]]})

    special_rows = _values(service, spreadsheet_id, tabs["special"], "A2:E998")
    for item in aggregate.special_agents:
        matches = [index for index, row in enumerate(special_rows, start=2)
                   if _cell(special_rows, index - 2, 0) == aggregate.run_id and _cell(special_rows, index - 2, 1) == item["agent_id"]]
        if len(matches) != 1:
            skipped.append(f"05_특수에이전트 {item['agent_id']}: expected one existing (run ID, agent ID) row, found {matches or 'none'}.")
            continue
        for column, key in ((3, "name"), (4, "function_summary"), (5, "prompt")):
            if key in item:
                address = f"{_quote_sheet(tabs['special'])}!{_a1_column(column)}{matches[0]}"
                planned_ranges.append(address)
                writes.append({"range": address, "values": [[item[key]]]})

    _team_formula_guard(service, spreadsheet_id, planned_ranges)
    _team_write(service, spreadsheet_id, writes)
    return {"run_id": aggregate.run_id, "registry_row": registry_rows[0], "written_cells": [entry["range"] for entry in writes],
            "skipped": skipped, "analysis_candidates": list(aggregate.analysis_candidates)}


def upload_run(run_dir: str | Path, config_path: str | Path) -> dict[str, Any]:
    """Write only configured result cells. Raises before a write on validation errors."""
    config, _ = load_config(config_path)
    if config.get("schema") == "team_v1":
        return upload_team_run(run_dir, config_path)
    aggregate = aggregate_run(run_dir)
    config, resolved_config_path = load_config(config_path)
    service = _service(config, resolved_config_path)
    spreadsheet_id = _require_string(config, "spreadsheet_id")
    sheet_name = _require_string(config, "sheet_name")
    requested = config["headers"]
    header_values, row_count = _headers_and_row_count(service, spreadsheet_id, sheet_name)
    columns = _validate_headers(header_values, requested)
    quote = _quote_sheet(sheet_name)
    run_column = _a1_column(columns["run_id"])
    id_values = service.spreadsheets().values().get(
        spreadsheetId=spreadsheet_id, range=f"{quote}!{run_column}2:{run_column}{row_count}", valueRenderOption="FORMATTED_VALUE"
    ).execute().get("values", [])
    matching_rows = [index + 2 for index, values in enumerate(id_values) if values and str(values[0]) == aggregate.run_id]
    if len(matching_rows) > 1:
        raise ExportError(f"Run ID '{aggregate.run_id}' is duplicated in rows {matching_rows}; no cells were written")
    existing = bool(matching_rows)
    row = matching_rows[0] if existing else max(2, len(id_values) + 2)
    prepared = preview(aggregate, config)
    metric_columns = [columns["animal_encounters"]]
    if prepared["tool_creation"] is not None:
        metric_columns.append(columns["tool_creation"])
    # For a new run this preflight protects the normal next row. ``append`` below
    # then reserves a distinct row for concurrent *different* run IDs.
    _assert_no_formula_targets(service, spreadsheet_id, sheet_name, row, metric_columns)
    if not existing:
        appended = service.spreadsheets().values().append(
            spreadsheetId=spreadsheet_id,
            range=f"{quote}!{run_column}2:{run_column}",
            valueInputOption="RAW",
            body={"values": [[aggregate.run_id]]},
        ).execute()
        updated_range = appended.get("updates", {}).get("updatedRange", "")
        match = re.search(r"![A-Z]+(\d+)(?::[A-Z]+\d+)?$", updated_range)
        if not match:
            raise ExportError(f"Google Sheets did not return the appended row: {updated_range!r}")
        row = int(match.group(1))
        # An array formula or a concurrent insert can make the appended row differ
        # from the preflight row. Do not overwrite a formula in that case.
        _assert_no_formula_targets(service, spreadsheet_id, sheet_name, row, metric_columns)
    values = [{"range": f"{quote}!{_a1_column(columns['animal_encounters'])}{row}", "values": [[aggregate.animal_encounters]]}]
    if prepared["tool_creation"] is not None:
        values.append({"range": f"{quote}!{_a1_column(columns['tool_creation'])}{row}", "values": [[prepared["tool_creation"]]]})
    service.spreadsheets().values().batchUpdate(
        spreadsheetId=spreadsheet_id,
        body={"valueInputOption": "RAW", "data": values},
    ).execute()
    return {**prepared, "sheet_name": sheet_name, "row": row, "created_row": not existing,
            "written_columns": [entry["range"] for entry in values]}


def maybe_upload_completed_run(run_dir: str | Path) -> None:
    """Best-effort post-log hook; a sheet outage must never make a run fail."""
    config_path = os.getenv("GOOGLE_SHEETS_EXPORT_CONFIG")
    if not config_path:
        return
    try:
        config, _ = load_config(config_path)
        if config.get("enabled") is not True:
            return
        result = upload_run(run_dir, config_path)
        row = result.get("row", result.get("registry_row", "existing team rows"))
        print(f"Google Sheets export: run_id={result['run_id']} row={row}", file=sys.stderr)
    except Exception as exc:  # completed local logs must remain usable for retry
        print(f"Google Sheets export failed (local log is preserved; retry with scripts/export_sheets.py): {exc}", file=sys.stderr)
