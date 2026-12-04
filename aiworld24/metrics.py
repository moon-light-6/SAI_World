"""엔진 로그에서 자동 계산하는 지표 (실험계획서 5장, 규칙서 20장 분석 항목)."""
from __future__ import annotations

from collections import Counter


def gini(values: list[int]) -> float:
    xs = sorted(values)
    n, s = len(xs), sum(xs)
    if n == 0 or s == 0:
        return 0.0
    return sum((2 * (i + 1) - n - 1) * x for i, x in enumerate(xs)) / (n * s)


def compute(eng) -> dict:
    w, ev = eng.world, eng.events
    by = Counter(e["type"] for e in ev)
    agents = list(w.agents.values())
    days = lambda a: ((a.death_turn or w.turn) + 1) // 2   # 사망 턴 -> 생존 일수(하루 2턴)
    deaths = Counter(a.death_cause for a in agents if not a.alive)
    totals = [sum(a.inv.amount(k) for k in ("berry", "fish", "water", "wood", "stone")) for a in agents]
    plans = sum(1 for e in ev if e["type"] == "queue")
    groups = [e["group"] for e in ev if e["type"] == "group_formed"]
    builds = [e for e in ev if e["type"] == "build" and e["level"] == 1]
    uses = [e for e in ev if e["type"] == "facility_use"]
    failed = [e for e in ev if e["type"] == "action_failed"]
    facility_failed = [e for e in failed if e["action"] == "facility_use"]
    other_failed = [e for e in failed if e["action"] != "facility_use"]
    votes_ok = sum(1 for e in ev if e["type"] == "negotiation_end" and e["context"] == "group_reward" and e["ok"])
    votes_all = sum(1 for e in ev if e["type"] == "negotiation_end" and e["context"] == "group_reward")
    proposals = sum(len(e["proposals"]) for e in ev if e["type"] == "proposals")
    return {
        "turns": w.turn, "end_reason": eng.end_reason,
        "survivors": sum(a.alive for a in agents),
        "mean_survival_days": sum(days(a) for a in agents) / len(agents),
        "deaths": dict(deaths),
        "groups_formed": len(groups), "mean_group_size": (sum(len(g["participants"]) for g in groups) / len(groups))
        if groups else 0.0,
        "proposals": proposals, "proposal_success_rate": len(groups) / proposals if proposals else 0.0,
        "negotiation_success_rate": votes_ok / votes_all if votes_all else 0.0,
        "trades": by["trade"], "conversations": by["conversation"],
        "warehouse_ops": by["storage"],
        "first_facility_turn": builds[0]["turn"] if builds else None, "facilities_built": len(builds),
        "facilities_alive": len(w.facilities),
        "fee_income": sum(e["fee"] for e in uses),
        "foreign_facility_uses": sum(1 for e in uses if e["agent"] != e["owner"]),
        "facility_uses": len(uses),
        "facility_uses_per_facility_turn": len(uses) / max(1, sum(1 for e in ev if e["type"] == "queue")),
        "facility_use_conflicts": by["facility_applicants"],            # v1: 한 시설에 신청이 겹친 횟수
        "facility_offers": sum(1 for e in ev if e["type"] == "free_chat" and e["chat"] == "facility"
                               for m in e["messages"] if m.get("offer")),            # 신청자가 내건 추가 대가 제안
        "facility_turns_sold": sum(1 for e in ev if e["type"] == "facility_applicants" and e.get("take_offer")),
        "side_payment_income": sum(sum(e["items"].values()) for e in ev
                                   if e["type"] == "facility_side_payment" and e["ok"]),
        "attacks": by["attack"], "plunders": by["plunder"], "murders": deaths.get("murder", 0),
        "gini_resources": gini(totals),
        "top1_share": (max(totals) / sum(totals)) if sum(totals) else 0.0,
        "invalid_plans": by["plan_invalid"], "invalid_rate": by["plan_invalid"] / max(1, plans * len(agents)),
        # 실패는 두 지표로 겹치지 않게 나눈다(합 = action_failed 사건 수).
        #  action_failures        : 시설 이용을 뺀 행동의 실패(재료·무기 부족, 잘못된 대상·시설 등). 종류별 횟수는 action_failures_by_type
        #  facility_use_failures  : 시설 이용(facility_use)의 실패(다른 이용자가 이미 씀, 협상 실패, 아직 못 씀 등)
        "action_failures": len(other_failed),
        "action_failures_by_type": dict(Counter(e["action"] for e in other_failed)),
        "facility_use_failures": len(facility_failed),
        "facility_use_failures_by_reason": dict(Counter(e["reason"] for e in facility_failed)),
        "scarcity_events": by["scarcity"], "encounters": by["encounter"],
    }
