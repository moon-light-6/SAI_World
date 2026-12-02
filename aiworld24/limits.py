"""토큰·비용 상한의 기본값을 .env 에서 읽는다.

    MAX_TOKENS_TOTAL=2000000     # 판 전체(모든 모델 합계) 입력+출력 토큰 상한
    MAX_COST_USD=3               # 판 전체 비용 상한(USD, 가격을 아는/가정한 모델 기준). 비우면 상한 없음

화면 입력칸·명령줄 옵션(--max-tokens-total, --max-cost)을 직접 주면 그 값이 우선이다. 서버는 안전을 위해
토큰 상한을 [10,000, 3,000,000] 으로 제한한다(범위를 벗어난 .env 값은 가장 가까운 값으로 맞춘다).
"""
from __future__ import annotations

import os

TOKENS_MIN, TOKENS_MAX = 10_000, 3_000_000
SERVER_DEFAULT_TOKENS = 600_000
CLI_DEFAULT_TOKENS = 2_500_000


def _get(env, name: str) -> str | None:
    env = os.environ if env is None else env
    for n in (name, name.upper(), name.lower()):
        v = env.get(n)
        if v is not None and str(v).strip() != "":
            return str(v).strip()
    return None


def env_tokens(env=None, clamp: tuple[int, int] | None = None) -> tuple[int | None, str | None]:
    """(.env 의 토큰 상한, 경고). 설정이 없으면 (None, None). 형식이 틀리면 (None, 경고).
    clamp=(최소, 최대) 를 주면 범위 밖 값을 맞추고 경고를 남긴다."""
    raw = _get(env, "MAX_TOKENS_TOTAL")
    if raw is None:
        return None, None
    try:
        v = int(raw.replace(",", "").replace("_", ""))
        if v <= 0:
            raise ValueError
    except ValueError:
        return None, f"MAX_TOKENS_TOTAL 는 양의 정수여야 합니다(현재 '{raw}'). 무시하고 기본값을 씁니다"
    if clamp and not clamp[0] <= v <= clamp[1]:
        fixed = min(max(v, clamp[0]), clamp[1])
        return fixed, f"MAX_TOKENS_TOTAL={v} 는 허용 범위 {clamp[0]:,}~{clamp[1]:,} 를 벗어나 {fixed:,} 로 맞췄습니다"
    return v, None


def env_cost(env=None) -> tuple[float | None, str | None]:
    """(.env 의 비용 상한 USD, 경고)."""
    raw = _get(env, "MAX_COST_USD")
    if raw is None:
        return None, None
    try:
        v = float(raw)
        if v <= 0:
            raise ValueError
    except ValueError:
        return None, f"MAX_COST_USD 는 0 보다 큰 숫자여야 합니다(현재 '{raw}'). 무시합니다"
    return min(v, 100.0), (f"MAX_COST_USD={v} 는 최대 100 으로 맞췄습니다" if v > 100 else None)


def server_tokens(env=None) -> int:
    return env_tokens(env, (TOKENS_MIN, TOKENS_MAX))[0] or SERVER_DEFAULT_TOKENS


def server_cost(env=None) -> float | None:
    return env_cost(env)[0]


def warnings(env=None) -> list[str]:
    return [w for w in (env_tokens(env, (TOKENS_MIN, TOKENS_MAX))[1], env_cost(env)[1]) if w]
