"""LLM 공급자 백엔드. 어댑터(llm.py)는 complete() 하나만 쓴다.

장애 분류: 연결/429/5xx -> PolicyError(제한 재시도 후 system_error), 그 외 4xx 는 그대로 올려 에이전트 오류로 기록.
API 키 값은 어디에도 출력·저장하지 않는다.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


class PolicyError(Exception):
    """API 장애 등 시스템 오류. 에이전트 행동 실패와 구분한다(규칙서 21장)."""


@dataclass
class Result:
    text: str
    input_tokens: int
    output_tokens: int
    stop: str          # "end", "length", "refusal"
    request_id: str | None = None
    reasoning_tokens: int = 0
    cached_tokens: int = 0


class AnthropicBackend:
    name = "anthropic"

    DEFAULT_MODEL = "claude-haiku-5-5"

    def __init__(self, client=None, model: str | None = None, effort: str = "low",
                 max_tokens: int = 3000) -> None:
        if client is None:
            import anthropic
            client = anthropic.Anthropic()
        # 우선순위: 인자 > 환경변수 ANTHROPIC_MODEL(.env) > 기본값
        model = model or os.environ.get("ANTHROPIC_MODEL") or self.DEFAULT_MODEL
        self.client, self.model, self.effort, self.max_tokens = client, model, effort, max_tokens

    def complete(self, system: str, user: str, schema: dict) -> Result:
        import anthropic
        try:
            r = self.client.messages.create(
                model=self.model, max_tokens=self.max_tokens, system=system,
                messages=[{"role": "user", "content": user}],
                output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": schema}},
            )
        except (anthropic.APIConnectionError, anthropic.RateLimitError) as e:
            raise PolicyError(f"{type(e).__name__}: {e}") from e
        except anthropic.APIStatusError as e:
            if e.status_code >= 500:
                raise PolicyError(f"server {e.status_code}") from e
            raise
        stop = {"refusal": "refusal", "max_tokens": "length"}.get(r.stop_reason, "end")
        text = next((b.text for b in r.content if b.type == "text"), "")
        cached = getattr(r.usage, "cache_read_input_tokens", 0) or 0
        return Result(text, r.usage.input_tokens, r.usage.output_tokens, stop, getattr(r, "_request_id", None),
                      cached_tokens=cached)


class OpenAIBackend:
    """OpenAI Chat Completions + 엄격한 JSON 스키마(structured outputs)."""
    name = "openai"
    DEFAULT_MODEL = "gpt-6-luna"

    def __init__(self, client=None, model: str | None = None, max_tokens: int = 4000,
                 reasoning_effort: str | None = None) -> None:
        if client is None:
            import openai
            client = openai.OpenAI()
        self.client = client
        # 우선순위: 인자 > 환경변수 OPENAI_MODEL(.env) > 기본값
        self.model = model or os.environ.get("OPENAI_MODEL") or self.DEFAULT_MODEL
        self.max_tokens = max_tokens
        self.reasoning_effort = reasoning_effort or os.environ.get("OPENAI_REASONING_EFFORT") or None

    def complete(self, system: str, user: str, schema: dict) -> Result:
        import openai
        kw = dict(
            model=self.model,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            response_format={"type": "json_schema", "json_schema": {"name": "reply", "strict": True, "schema": schema}},
            max_completion_tokens=self.max_tokens,
        )
        if self.reasoning_effort:
            kw["reasoning_effort"] = self.reasoning_effort
        try:
            r = self.client.chat.completions.create(**kw)
        except (openai.APIConnectionError, openai.RateLimitError) as e:
            raise PolicyError(f"{type(e).__name__}: {e}") from e
        except openai.APIStatusError as e:
            if e.status_code >= 500:
                raise PolicyError(f"server {e.status_code}") from e
            raise
        ch = r.choices[0]
        if getattr(ch.message, "refusal", None):
            stop = "refusal"
        else:
            stop = {"length": "length", "content_filter": "refusal"}.get(ch.finish_reason, "end")
        det = getattr(r.usage, "completion_tokens_details", None)
        pdet = getattr(r.usage, "prompt_tokens_details", None)
        return Result(ch.message.content or "", r.usage.prompt_tokens, r.usage.completion_tokens, stop,
                      getattr(r, "id", None), getattr(det, "reasoning_tokens", 0) or 0,
                      getattr(pdet, "cached_tokens", 0) or 0)


def load_env(path: str | Path = ".env") -> None:
    """.env 의 KEY=VALUE 를 환경변수로 읽는다(이미 설정된 값은 덮어쓰지 않음). 값은 절대 출력하지 않는다."""
    p = Path(path)
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
