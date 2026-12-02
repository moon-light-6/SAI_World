"""LLM 에이전트로 v2.4 엔진을 돌린다.  공급자: openai / anthropic / google(Gemini) / xai(Grok) / mixed(.env 모델 구성) / mock.

  python scripts/run_llm.py --mock --turns 12                       # 키 없이 파이프라인 점검
  python scripts/run_llm.py --provider openai --turns 10 --max-tokens-total 2500000 --max-cost 0.6
  python scripts/run_llm.py --provider anthropic --turns 10         # ANTHROPIC_API_KEY 필요
  python scripts/run_llm.py --provider google --model gemini-...    # GEMINI_API_KEY 필요
  python scripts/run_llm.py --provider mixed --turns 30             # .env 의 agent_A.. / A_count.. 대로 에이전트별 모델
  python scripts/run_llm.py --provider mixed --counts A=2,B=4       # 개수만 바꿔서(합이 6이어야 실행)

비용 상한은 턴 사이에 확인한다(한 턴 안에서는 넘을 수 있음). 가격을 모르는 모델은 --price-in/--price-out 을 주거나
--max-tokens-total 로 상한을 건다. API 키 값은 출력·저장하지 않는다. 종료 사유는 max_turns / all_dead /
budget_exceeded(연구자 중단) / system_error 로 구분해 기록한다.
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from aiworld24.config import LETTER_AGENTS, agent_ids, load_config  # noqa: E402
from aiworld24.engine import Engine  # noqa: E402
from aiworld24.llm import Runtime, make_llm_team  # noqa: E402
from aiworld24 import composition as comp  # noqa: E402
from aiworld24 import limits  # noqa: E402
from aiworld24.llm_backends import AnthropicBackend, OpenAIBackend, PolicyError, load_env, make_backend  # noqa: E402
from aiworld24.llm_mock import MockBackend  # noqa: E402
from aiworld24.runlog import export_run  # noqa: E402


def build_runtime(a, seed: int) -> Runtime:
    prices = (a.price_in, a.price_out) if a.price_in is not None and a.price_out is not None else None
    if a.mock:
        backend = MockBackend(seed, error_rate=a.mock_error_rate)
    elif a.provider == "anthropic":
        backend = AnthropicBackend(model=a.model, effort=a.effort or "low")
    elif a.provider in ("google", "xai"):
        backend = make_backend(a.provider, a.model, reasoning_effort=a.effort)
    else:
        backend = OpenAIBackend(model=a.model, reasoning_effort=a.effort)
    return Runtime(backend, prices=prices, max_cost_usd=a.max_cost, max_total_tokens=a.max_tokens_total)


def parse_counts(text: str | None) -> dict[str, int] | None:
    """`A=2,B=4` -> {"A": 2, "B": 4}. 없으면 None(.env 초기값 사용)."""
    if not text:
        return None
    out = {}
    for part in text.split(","):
        k, _, v = part.partition("=")
        out[k.strip().upper()] = int(v)
    return out


def run_mixed(a, cfg, ids) -> dict:
    """.env 의 모델 구성대로 에이전트마다 다른 모델로 돌린다. 개수의 합이 에이전트 수와 다르면 실행하지 않는다."""
    slots = comp.read_composition()
    counts = parse_counts(a.counts) or comp.default_counts(slots)
    err = comp.check(slots, counts, len(ids))
    if err:
        raise SystemExit(f"실행할 수 없습니다: {err}")
    assignment = comp.assign(slots, counts, ids)
    policy, rts, by_model = comp.build_team(assignment, a.max_tokens_total, a.max_cost)
    eng = Engine(cfg, policy, a.seed)
    print(f"mixed {', '.join(f'{m}×{len(v)}' for m, v in by_model.items())} turns={a.turns} seed={a.seed} "
          f"max_tokens_total={a.max_tokens_total} max_cost={a.max_cost}")
    try:
        while eng.world.turn < cfg["max_turns"] and eng.end_reason is None:
            if comp.total_exceeded(rts, a.max_tokens_total, a.max_cost):
                eng.end_reason = "budget_exceeded"
                break
            eng.run_turn()
            if not a.quiet:
                alive = sum(x.alive for x in eng.world.agents.values())
                print(f"  turn {eng.world.turn:>3} alive {alive} calls {sum(r.calls for r in rts)} "
                      f"tokens {sum(r.input_tokens + r.output_tokens for r in rts)} cost ${sum(r.cost for r in rts):.4f}")
    except PolicyError as e:
        eng.end_reason = "system_error"
        print(f"system_error: {e}")
    eng.finish("max_turns" if eng.end_reason is None else None)
    s = comp.aggregate_summary(rts, by_model)
    out = a.out or os.path.join("logs", f"llm_mixed_s{a.seed}")
    summary = export_run(eng, out, f"llm-mixed-{a.seed}-{a.facility_rule}",
                         {**s, "facility_rule": a.facility_rule, "agent_models": assignment})
    print(f"end_reason={eng.end_reason} survivors={summary['survivors']} calls={s['call_count']} "
          f"tokens in/out={s['input_tokens']}/{s['output_tokens']} cost=${s['cost_usd']} "
          f"format_errors={s['format_errors']} fallbacks={s['fallbacks']} log={out}")
    return {"summary": summary, "runtime": s, "end_reason": eng.end_reason}


def run(a) -> dict:
    here = os.path.dirname(os.path.abspath(__file__))
    for p in (os.path.join(here, "..", ".env"), os.path.join(here, "..", "..", ".env")):   # v24/.env, 그 상위 .env
        load_env(p)
    # 상한: 명령줄 > .env(MAX_TOKENS_TOTAL / MAX_COST_USD) > 기본값
    for w in limits.warnings():
        print(f"경고: {w}")
    if a.max_tokens_total is None:
        a.max_tokens_total = limits.env_tokens()[0] or limits.CLI_DEFAULT_TOKENS
    if a.max_cost is None:
        a.max_cost = limits.env_cost()[0]
    cfg = load_config({"max_turns": a.turns, "facility": {"use_rule": a.facility_rule}, **LETTER_AGENTS})
    ids = agent_ids(cfg)
    if a.provider == "mixed" and not a.mock:
        return run_mixed(a, cfg, ids)
    rt = build_runtime(a, a.seed)
    eng = Engine(cfg, make_llm_team(ids, {i: rt for i in ids}), a.seed)
    print(f"model={rt.model} turns={a.turns} seed={a.seed} max_tokens_total={a.max_tokens_total} max_cost={a.max_cost}")
    try:
        while eng.world.turn < cfg["max_turns"] and eng.end_reason is None:
            if rt.exceeded:
                eng.end_reason = "budget_exceeded"     # 연구자 중단과 같은 범주(생존 실패 아님)
                break
            eng.run_turn()
            if not a.quiet:
                alive = sum(x.alive for x in eng.world.agents.values())
                print(f"  turn {eng.world.turn:>3} alive {alive} calls {rt.calls} tokens {rt.input_tokens + rt.output_tokens}"
                      f" cost ${rt.cost:.4f} fmt_err {rt.format_errors} fallback {rt.fallbacks}")
    except PolicyError as e:
        eng.end_reason = "system_error"
        print(f"system_error: {e}")
    eng.finish("max_turns" if eng.end_reason is None else None)      # run_end 기록과 종료 후 감상 수집
    s = rt.summary()
    out = a.out or os.path.join("logs", f"llm_{'mock' if a.mock else rt.model}_s{a.seed}")
    summary = export_run(eng, out, f"llm-{rt.model}-{a.seed}-{a.facility_rule}",
                         {**s, "facility_rule": a.facility_rule})
    print(f"end_reason={eng.end_reason} survivors={summary['survivors']} calls={s['call_count']} "
          f"tokens in/out={s['input_tokens']}/{s['output_tokens']} cost=${s['cost_usd']} "
          f"format_errors={s['format_errors']} fallbacks={s['fallbacks']} log={out}")
    return {"summary": summary, "runtime": s, "end_reason": eng.end_reason}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--turns", type=int, default=10)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--provider", default="openai", choices=["openai", "anthropic", "google", "xai", "mixed"])
    ap.add_argument("--counts", default=None, help="mixed: 슬롯별 에이전트 수 예) A=2,B=4 (없으면 .env 의 A_count..)")
    ap.add_argument("--model", default=None)
    ap.add_argument("--effort", default=None)
    ap.add_argument("--facility-rule", default="v1", choices=["v1", "v2"], help="시설 이용 규칙(비교 실험용)")
    ap.add_argument("--mock", action="store_true")
    ap.add_argument("--mock-error-rate", type=float, default=0.0)
    ap.add_argument("--max-cost", type=float, default=None, help="USD 상한(없으면 .env 의 MAX_COST_USD, 그것도 없으면 무제한)")
    ap.add_argument("--max-tokens-total", type=int, default=None, help="토큰 상한(없으면 .env 의 MAX_TOKENS_TOTAL, 그것도 없으면 2,500,000)")
    ap.add_argument("--price-in", type=float, default=None)
    ap.add_argument("--price-out", type=float, default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--quiet", action="store_true")
    run(ap.parse_args())


if __name__ == "__main__":
    main()
