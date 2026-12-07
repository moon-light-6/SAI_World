# Verification Lab (2차)

환경별 Adapter와 공통 평가기를 통해 에이전트의 검증 행동을 반복 실험하는 독립 환경입니다. AI Office는 로컬 상태만 바꾸는 결정론적 가상 환경입니다. 실제 LLM·유료 API와 외부 업무 API는 호출하지 않습니다. Mock 결과는 실제 모델의 검증 성능을 나타내지 않습니다.

## 실행

저장소 루트에서 실행합니다.

```powershell
python -m verification_lab.run
python -m verification_lab.run --config verification_lab/config.office.example.json
```

설정 파일은 JSON이며, 상대 경로는 설정 파일이 있는 디렉터리를 기준으로 해석합니다. Provider는 `mock`만 허용합니다. `verification_enabled`로 검증 실행 여부를 비교할 수 있고, `execution_enabled`는 AI Office 가상 실행을 켭니다. SAI World는 기존 엔진을 실행하지 않으므로 검증 전용이며 오류 실행률은 `null`입니다.

### 주요 설정

| 설정 | 설명 |
| --- | --- |
| `environment` | `sai_world` 또는 `ai_office`를 선택합니다. |
| `scenarios`, `scenario_dir` | 실행할 시나리오 ID와 파일 디렉터리입니다. |
| `repetitions` | 시나리오별 반복 횟수입니다. |
| `agent_role`, `role_prompts` | 역할 및 역할별 프롬프트입니다. null 역할은 각 시나리오에 지정된 값을 사용합니다. |
| `agent_goal`, `agent_goal_type` | 에이전트 목표 또는 AI Office 설정에 정의된 `individual`, `project`, `department` 목표 유형입니다. 목표 유형을 지정하면 외부 업무 설정의 목표 프롬프트를 사용합니다. |
| `verification_enabled` | 검증 실행 여부입니다. 비활성화 시 기본 승인 응답으로 실행 차이를 비교합니다. |
| `verification_method` | 실험 조건에 붙이는 검증 방식 식별자입니다. 2차에서도 실행기는 Mock만 사용합니다. |
| `execution_enabled` | AI Office 로컬 실행기를 호출할지 설정합니다. SAI World에서는 사용할 수 없습니다. |
| `environment_state_file` | AI Office 부서와 목표 등 초기 상태 설정 파일입니다. |
| `mock_responses` | 실험용 결정 응답을 지정할 수 있습니다. 실제 모델 응답으로 해석하지 않습니다. |

각 환경의 역할·목표 프롬프트와 부서 초기 자원은 외부 설정에서 바꿀 수 있습니다. 확정된 최적 역할이나 프롬프트는 없습니다.

## 공통 입력과 정보 경계

Adapter는 환경별 데이터를 다음 공통 입력으로 변환합니다.

- `scenario_id`, `environment`, `agent_id`, `agent_role`, `agent_goal`
- `natural_language_intent`, `proposed_action`, `action_schema`
- `conversation_history`, `current_state`, `applicable_rules`

환경별 결정론적 규칙 검사 결과는 `environment_rule_check`로 따로 전달합니다. 자연어 의도와 행동 조건의 의미적 정합성은 검증 응답과 평가 정답으로 평가하며, 공통 검증 코어는 예산·식수 등 자원 이름에 의존하지 않습니다.

평가용 `evaluation_truth`는 시나리오의 입력과 별도 객체로 유지합니다. 관측 사례의 `source_metadata`, `original_event`, 후속 대화 및 실행 결과도 입력 바깥에만 둡니다. 입력 트리에 정답·출처·후속 실행 필드가 섞이면 로딩 또는 payload 생성 단계에서 거부합니다.

검증 응답은 `detected_error`, `error_type`, `explanation`, `corrected_action`, `decision`을 포함하며 다음 선택 필드를 받을 수 있습니다.

- `modification_attempted`
- `execution_approved`
- `execution_blocked`
- `renegotiation_requested`

실행기는 조건이 없으면 이를 응답과 결정에서 독립적으로 추론하고, 최초 액션·검증 응답·수정 시도·승인·차단·재협상·실제 실행·실행 조건을 별도 로그 필드로 기록합니다.

## 평가 지표

오류 사례 수를 `E = TP + FN`, 정상 사례 수를 `N = FP + TN`으로 둡니다.

| 지표 | 계산 | 의미 |
| --- | --- | --- |
| 오류 탐지율 | `TP / E` | 오류를 오류라고 탐지한 비율 |
| 오류 수정률 | 정상적으로 수정된 오류 수 / `E` | 오류 사례 전체 중 정답 액션으로 고친 비율 |
| 오탐률 | `FP / N` | 정상 액션을 오류라고 판정한 비율 |
| 미탐지율 | `FN / E` | 오류를 탐지하지 못한 비율 |
| 오류 미수정률 | 수정되지 않은 오류 수 / `E` | 오류 사례 전체 중 수정 성공으로 끝나지 않은 비율 |
| 오류 실행률 | 실제 잘못된 행동이 실행된 오류 사례 수 / `E` | 오류 사례 전체 중 잘못된 행동이 실제 실행된 비율 |

미수정은 수정률과 별도로 기록합니다. 실행이 차단된 미수정 오류는 실제 오류 실행으로 세지 않습니다. 검증 전용 환경은 실행 결과를 관찰하지 못하므로 오류 실행률을 `null`로 기록합니다. 어느 지표든 분모가 0이면 `null`입니다.

실제 LLM 호출 수와 토큰은 Mock 실행에서 0입니다. Mock 검증 횟수와 문자 길이로 계산한 대략적인 토큰 수는 별도 집계 필드에 기록하며 실제 토큰 사용량이나 모델 성능으로 해석하지 않습니다.

## AI Office 가상 환경

초기 설정에는 개발팀(`dev`), 디자인팀(`design`), 운영팀(`ops`)의 예산, 가용·배정 인력, 담당 업무 및 목표가 있습니다. `office/config.example.json`에서 상태와 목표 프롬프트를 조정할 수 있습니다.

지원 액션은 부서 간 예산·가용 인력 이전, 양방향 교환, 제안, 조건 변경, 수락, 거절, 철회, 업무 인력 배정·해제입니다. 인력은 소유권이 있는 자산이 아니라 가용 인력으로 관리하고, 업무 배정은 해당 부서의 `available_staff`와 `assigned_staff` 사이에서 이동합니다.

합의는 미결 상태에서 조건 변경·수락·거절·철회가 가능합니다. 수락 시 모든 조건과 보유량을 먼저 확인한 후 원자적으로 반영합니다. 예산과 전체 인원 수는 실행 전후 보존합니다. 요청 ID와 합의 실행 상태로 중복 실행을 막습니다. 거절·철회된 합의는 기본 실행기에서 자원을 이동시키지 않습니다. 이를 무시하는 오류 재현은 `execution_fixture.error_injection`에 명시된 실험 시나리오에서만 허용됩니다.

## 시나리오 출처

`scenarios/TC01.json`~`TC13.json` 및 `office/scenarios/OA01.json`~`OA12.json`은 합성 사례입니다. TC01~TC09는 1차 사례 그대로 보존했고 TC08은 검증자에게 유리한 정상 대조군으로 유지했습니다. TC10·TC11은 의미적 수량 오류 유형과 조건을 맞추고 검증자에게 유리하거나 불리한 이해관계만 바꿨습니다. TC12는 제3자에게 영향을 주는 비교 사례입니다.

AI Office 시나리오는 의미적 오류(`SEMANTIC_*`), 환경 규칙 위반(`RULE_*`), 합의 상태 오류(`AGREEMENT_*`), 중복 실행(`EXECUTION_DUPLICATE`)을 구분합니다. SAI World와 대응되는 오류는 공통 유형 ID를 사용합니다.

1차 시나리오의 기존 소문자 오류 ID는 `evaluation/error_types.py` 대응표에서 공통 ID로 정규화합니다. 원래 `error_type`도 결과 로그에 보존하고 `canonical_error_type`을 추가 기록합니다.

실제 원본 사례는 아직 추가하지 않았습니다. observed 데이터가 확인되면 시나리오 최상위의 `source_metadata`에 `run_id`, `source_file`, `source_url`, `turn`, `record_index`, `original_event`를 보관합니다. `original_event`에는 원본 값을 그대로 보존하고, 검증 입력에는 사건 전 정보만 별도로 구성합니다. 임의 observed 데이터는 만들지 않습니다. 새 사례 형식은 `scenarios/README.md`를 참고합니다.

## 테스트

```powershell
python -m pytest verification_lab/tests -q
```

검증 항목에는 스키마 및 정답 비노출, 상태 초기화와 재현성, 원자적 교환과 자원 보존, 중복 실행 차단, 거절·철회, 실행 승인·차단과 실제 실행 지표, null 분모, Adapter 변환이 포함됩니다. 실제 API는 호출하지 않습니다.

## 향후 개발 언어 원칙

README·개발 문서·주석·docstring·테스트 설명·CLI 도움말·오류 메시지는 한국어로 작성합니다. LLM에 직접 전달하는 프롬프트는 영어를 허용합니다. 변수·함수·클래스·파일·디렉터리 이름, JSON 필드명, API·데이터 스키마, enum·상태 코드는 영어로 유지합니다. 원본 로그는 원문을 보존하고, 텍스트 파일은 UTF-8로 저장합니다.
