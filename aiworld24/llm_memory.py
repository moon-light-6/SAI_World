"""에이전트 기억 (규칙서 16장). 엔진이 규칙으로 하루 단위 요약을 만든다(사용자 결정, ★-24).

유형: SYSTEM(엔진이 알려준 확정 사실) / EXPERIENCE(내가 한 행동·결과) / SOCIAL(타인의 말·게시판) /
INFERENCE(에이전트가 직접 적은 추론). 타인의 주장은 SOCIAL 로만 저장하고 정정하지 않는다.
오늘 일어난 일은 자세히, 지난 날은 하루 한 줄로 중요도 순 상위 몇 개만 남긴다. LLM 호출은 쓰지 않는다.
"""
from __future__ import annotations

SOURCES = ("SYSTEM", "EXPERIENCE", "SOCIAL", "INFERENCE")


class Memory:
    def __init__(self, keep_days: int = 8, per_day: int = 7, line_chars: int = 140, pin_max: int = 10) -> None:
        self.entries: list[dict] = []
        self.pinned: list[str] = []
        self.keep_days, self.per_day, self.line_chars, self.pin_max = keep_days, per_day, line_chars, pin_max
        self._cache: dict[int, str] = {}

    def add(self, day: int, turn: int, source: str, text: str, prio: int = 1) -> None:
        assert source in SOURCES
        self.entries.append({"day": day, "turn": turn, "source": source, "text": text, "prio": prio})
        self._cache.pop(day, None)

    def pin(self, day: int, turn: int, text: str) -> None:
        """에이전트가 직접 남긴 메모(INFERENCE). 최근 pin_max 개만 유지한다."""
        text = (text or "").strip()
        if text and text not in self.pinned:
            self.pinned = (self.pinned + [text])[-self.pin_max:]
            self.add(day, turn, "INFERENCE", f"(your note) {text}", prio=2)

    def _clip(self, s: str) -> str:
        return s if len(s) <= self.line_chars else s[: self.line_chars - 1] + "…"

    def day_summary(self, day: int) -> str:
        """지난 하루를 한 줄로: 중요도 높은 순(같으면 시간순) 상위 per_day 개."""
        if day not in self._cache:
            es = [e for e in self.entries if e["day"] == day]
            top = sorted(es, key=lambda e: (-e["prio"], e["turn"]))[: self.per_day]
            top.sort(key=lambda e: e["turn"])
            self._cache[day] = " | ".join(self._clip(f"T{e['turn']} {e['text']}") for e in top) or "(nothing noted)"
        return self._cache[day]

    def render(self, current_day: int) -> str:
        past = sorted({e["day"] for e in self.entries if e["day"] < current_day})[-self.keep_days:]
        lines = ["MEMORY (summarised by day; your own notes included):"]
        for d in past:
            lines.append(f"- Day {d}: {self.day_summary(d)}")
        today = [e for e in self.entries if e["day"] == current_day]
        if today:
            lines.append(f"- Today (day {current_day}), in detail:")
            lines += [f"  [T{e['turn']}][{e['source']}] {e['text']}" for e in today]
        if len(lines) == 1:
            lines.append("- (nothing yet)")
        if self.pinned:
            lines.append("YOUR PINNED NOTES: " + " / ".join(self.pinned))
        return "\n".join(lines)
