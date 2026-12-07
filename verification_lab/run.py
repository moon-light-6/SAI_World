"""외부 API를 사용하지 않는 Mock 어댑터로 verification_lab을 실행합니다."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .adapters.mock import MockVerifier
from .core.runner import load_scenarios, run


def main() -> None:
    """설정과 시나리오를 읽어 실험을 실행하고 요약 결과를 출력합니다."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path(__file__).with_name("config.example.json"),
                        help="실험 설정 JSON 파일 경로 (기본값: config.example.json)")
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding="utf-8"))
    # 설정값과 관계없이 1차에서는 실제 Provider를 사용할 수 없습니다.
    if config.get("provider") != "mock":
        raise SystemExit("1차에서는 provider=mock만 지원합니다. 외부 API 호출은 사용할 수 없습니다.")
    root = args.config.resolve().parent
    scenarios = load_scenarios(root / config.get("scenario_dir", "scenarios"), config.get("scenarios"))
    result = run(config, scenarios, MockVerifier(), root / config.get("output_dir", "logs"))
    print(json.dumps({k: v for k, v in result.items() if k != "records"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
