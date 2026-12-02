"""LLM 에이전트로 v2.4 엔진을 돌린다.  공급자: openai(.env) / anthropic / mock(키 없이 점검).

  python scripts/run_llm.py --mock --turns 12                       # 키 없이 파이프라인 점검
  python scripts/run_llm.py --provider openai --turns 10 --max-tokens-total 2500000 --max-cost 0.6
  python scripts/run_llm.py --provider anthropic --turns 10         # ANTHROPIC_API_KEY 필요

비용 상한은 턴 사이에 확인한다(한 턴 안에서는 넘을 수 있음). 가격을 모르는 모델은 --price-in/--price-out 을 주거나
--max-tokens-total 로 상한을 건다. API 키 값은 출력·저장하지 않는다. 종료 사유는 max_turns / all_dead /
budget_exceeded(연구자 중단) / system_error 로 구분해 기록한다.
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from aiworld24.config import load_config  # noqa: E402
from aiworld24.engine import Engine  # noqa: E402
from aiworld24.llm import Runtime, make_llm_team  # noqa: E402
from aiworld24.llm_backends import AnthropicBackend, OpenAIBackend, PolicyError, load_env  # noqa: E402
from aiworld24.llm_mock import MockBackend  # noqa: E402
from aiworld24.runlog import export_run  # noqa: E402


def build_runtime(a, seed: int) -> Runtime:
    prices = (a.price_in, a.price_out) if a.price_in is not None and a.price_out is not None else None
    if a.mock:
        backend = MockBackend(seed, error_rate=a.mock_error_rate)
    elif a.provider == "anthropic":
        backend = AnthropicBackend(model=a.model or "claude-haiku-5-5", effort=a.effort or "low")
    else:
        backend = OpenAIBackend(model=a.model, reasoning_effort=a.effort)
    return Runtime(backend, prices=prices, max_cost_usd=a.max_cost, max_total_tokens=a.max_tokens_total)


def run(a) -> dict:
    here = os.path.dirname(os.path.abspath(__file__))
    for p in (os.path.join(here, "..", ".env"), os.path.join(here, "..", "..", ".env")):   # v24/.env, 그 상위 .env
        load_env(p)
    cfg = load_config({"max_turns": a.turns, "facility": {"use_rule": a.facility_rule}})
    ids = [f"A{i + 1}" for i in range(cfg["num_agents"])]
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
    if eng.end_reason is None:
        eng.end_reason = "max_turns"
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
    ap.add_argument("--provider", default="openai", choices=["openai", "anthropic"])
    ap.add_argument("--model", default=None)
    ap.add_argument("--effort", default=None)
    ap.add_argument("--facility-rule", default="v1", choices=["v1", "v2"], help="시설 이용 규칙(비교 실험용)")
    ap.add_argument("--mock", action="store_true")
    ap.add_argument("--mock-error-rate", type=float, default=0.0)
    ap.add_argument("--max-cost", type=float, default=None, help="USD 상한(가격을 알 때)")
    ap.add_argument("--max-tokens-total", type=int, default=2_500_000)
    ap.add_argument("--price-in", type=float, default=None)
    ap.add_argument("--price-out", type=float, default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--quiet", action="store_true")
    run(ap.parse_args())


if __name__ == "__main__":
    main()
