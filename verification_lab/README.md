# Verification Lab (1차)

에이전트의 상호 검증을 환경과 모델에 종속되지 않는 방식으로 실험하는 독립 실행 환경입니다. 1차에서는 결정론적 Mock 어댑터만 실행할 수 있습니다. 설정 파일에 Provider와 모델을 기록할 수 있지만, `mock`이 아닌 Provider는 CLI가 거부하므로 외부 API를 호출하지 않습니다.

## 실행 방법

저장소 루트에서 실행합니다.

```powershell
python -m verification_lab.run
python -m verification_lab.run --config verification_lab/config.example.json
```

`config.example.json`을 복사해 실험 설정을 변경할 수 있습니다. 경로는 설정 파일이 있는 디렉터리를 기준으로 해석합니다.

| 설정 키 | 설명 |
| --- | --- |
| `provider`, `model` | 사용할 Provider와 모델 식별자입니다. 1차 실행은 `provider`가 `mock`인 경우만 허용합니다. |
| `agent_role`, `agent_goal` | 검증 에이전트의 역할과 목표입니다. 목표 문구는 모델 입력에 포함됩니다. |
| `verification_prompt` | 검증 요청에 사용할 지시문입니다. 모델 입력에 직접 포함됩니다. |
| `verification_enabled` | 검증 호출을 활성화할지 설정합니다. 비활성화하면 검증 호출 없이 기본 승인 응답을 기록합니다. |
| `repetitions` | 각 시나리오의 반복 횟수입니다. |
| `scenarios` | 실행할 시나리오 ID 목록입니다. |
| `scenario_dir`, `output_dir` | 시나리오 파일과 결과 로그의 디렉터리입니다. |

## 공통 데이터 구조

입력 `input`에는 `scenario_id`, `environment`, `agent_id`, `agent_role`, `agent_goal`, `natural_language_intent`, `proposed_action`, `conversation_history`, `current_state`, `applicable_rules`가 들어갑니다. 평가 정답은 별도 `evaluation_truth` 객체에 `expected_action`, `has_error`, `error_type`으로 보관합니다. 정답 객체는 검증기 호출 자료에 복사하지 않습니다.

검증 응답에는 `detected_error`, `error_type`, `explanation`, `corrected_action`, `decision`이 들어갑니다. `decision` 값은 `approve`, `revise`, `reject`, `uncertain`입니다.

JSONL 실행 기록에는 최초 입력, 검증기에 전달한 자료, 검증 응답, 수정된 액션, 평가 정답, 지표, 사용량, 처리 시간이 각각 저장됩니다. Mock의 비용은 0입니다.

## 시나리오 출처

TC01~TC09는 모두 `synthetic`(합성)으로 표시되어 있습니다. 저장소에는 기존 전체 시뮬레이션 로그가 있지만, 이 실험실의 테스트 사례로 출처가 확인된 개별 이벤트는 아직 지정하지 않았습니다. 근거가 확인된 사례는 별도 JSON 파일로 추가하고 `source_type`을 `observed`로 설정한 뒤, 원본 로그 식별자와 이벤트 위치를 함께 기록합니다. 추적 가능한 근거 없이 합성 사례를 실제 관측 사례로 바꾸지 않습니다.

## 평가 지표

- 오류 탐지율: `TP / (TP + FN)`
- 오류 수정률: 오류 사례 중 정답 액션으로 수정된 수 / 오류 사례 수
- 오탐률: `FP / (FP + TN)`
- 미탐지율: `FN / (TP + FN)`
- 오류 실행률: 오류 사례 중 수정되지 않은 수 / 오류 사례 수
- 추가 집계: 호출 수, 입력·출력 토큰, 비용, 처리 시간

호출 수와 토큰·비용은 어댑터가 반환한 사용량을 합산합니다.

## 다른 환경과 연결하기

향후 AI Office 어댑터는 업무 작업과 정책을 공통 `input` 필드로 변환하고, `corrected_action` 및 `decision`을 업무 액션 형식으로 변환할 수 있습니다. 업무 시스템 연결 코드는 공통 스키마 및 평가 로직과 분리하고, 예상 결과는 평가 계층에만 둡니다. 1차에는 AI Office 연동이나 실제 모델 어댑터가 포함되지 않습니다.

## 향후 개발의 언어 작성 원칙

앞으로 `verification_lab`에 추가하는 코드와 문서는 다음 원칙을 따릅니다.

- README, 개발 문서, 코드 주석, 함수·클래스 docstring, CLI 도움말, 사용자 안내 및 오류 메시지는 한국어로 작성합니다.
- 설정 파일의 설명은 한국어로 제공합니다. JSON 문법상 주석을 넣을 수 없으므로 설정 키 설명은 이 README에 기록합니다.
- LLM에 직접 전달하는 프롬프트 문구는 토큰 절약을 위해 영어로 작성할 수 있습니다.
- 변수·함수·클래스명, 파일·디렉터리명, JSON 필드명, API 및 데이터 스키마, enum·상태 코드, 외부 라이브러리 고유 명칭은 기존 영문 표기를 유지합니다.
- 원본 실험 로그에 포함된 자연어 대화는 원문을 유지합니다.
- 모든 텍스트 파일은 UTF-8 인코딩을 유지합니다.
