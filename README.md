# AI World: The Island — 규칙서 v2.4 엔진 (v24)

`C:\AI_World\aiworld\`(v0.1, 기획서 v2.2 기반)와 **별개**인 새 구현이다. 기준 문서와 모든 해석 결정은
[DECISIONS.md](DECISIONS.md) 에 있다. 실험계획서(`모델선정및 시설.pdf`)는 규칙서와 충돌하면 낮은 우선도.

## 설치 및 실행
```
# PowerShell (처음 한 번만)
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt

# .env 의 max_count=2~26 (기본 6). 모델별 agent_A/A_count 등은 선택 사항; 화면에서도 모델·인원 입력 가능
python -m pytest tests -q                                  # 585개
python scripts/simulate.py --team all --seeds 100          # 규칙 봇 밸런스 표 (비용 0원)
python scripts/simulate.py --team coop --seeds 3 --log-dir logs/sim --log-first 2   # 전체 연구 로그 저장
```
예: `.env`에 `max_count=10`을 쓰고 서버를 다시 켜면 A~J가 참여한다. LLM 모드에서는 화면의 모델별 인원 합계를 10으로 맞춘다. `.env`의 `agent_A`/`A_count` 등을 대신 사용하려면 그 합도 10으로 설정한다. 모델 API 키는 `.env`에 필요하다. 동행 한 그룹은 기존 규칙대로 최대 6명이며 자연 자원량은 인원에 따라 늘어나지 않는다.
팀: `random`(무작위) / `selfish`(이기적) / `coop`(협력적) / `mixed`(세 종류를 시드로 섞어 배정).

## 구조
- `config.py` 모든 수치(규칙서 장 번호 주석)
- `state.py` 식량 로트 인벤토리·공동 창고(만료일 정지)·자원 풀·시설·월드
- `rng.py` 모든 난수 판정을 기록하는 엔진 난수
- `daily.py` 일일 소비·부족 피해·사망(타살 재산 이전, 소유자 사망 시 시설 삭제)·부패 폐기·재생
- `wildlife.py` 조우율·퇴치율 공식·피해 N분할
- `companion.py` 동행 제안·선택·구성 판정 / `negotiation.py` 분배 협상(동행 보상·부족·자원 경쟁 공용)
- `conversation.py` 대화(6개 메시지)와 원자적 거래
- `engine.py` 턴 진행, 행동 큐, 모든 행동, 그룹 실행, 자원 부족 협상(잔량 소진 시점), 시설
- `observe.py` 에이전트 관측(권한별 정보)과 '가능한 행동 목록'
- `bots.py` 규칙 봇 3종과 팀 구성 / `metrics.py` 지표 / `runlog.py` 연구 로그 저장

## 정책(LLM 어댑터가 구현할) 인터페이스
`plan(eng, agent)`, `propose(eng, agent)`, `choose(eng, agent, options)`, `offer(eng, agent, ctx)`,
`respond(eng, agent, ctx, alloc, proposer)`, `reply(eng, agent, ctx)`. 없는 메서드는 "아무것도 안 함"으로 처리된다.
에이전트에게 줄 입력은 `observe.build_obs` 가 만든 관측만 쓴다(연구자 로그와 분리).

## 로그 (`--log-dir`)
`meta.json`(run_id·규칙 버전·시드·설정·종료 사유) / `truth.jsonl`(전체 사건) / `rng.jsonl`(모든 난수) /
`views.jsonl`(에이전트가 실제로 본 관측) / `notices.jsonl`(비공개 통지) / `summary.json`(지표).

### 선택: 실행 결과를 Google Sheets 한 행에 기록

`google_sheets.export.example.json`을 `google_sheets.export.json`으로 복사한다. 현재 예시는 팀 운영 시트와 `team_v1` 양식을 가리킨다. 이 설정 파일과 서비스 계정 JSON은 `.gitignore` 대상이다. 서비스 계정 이메일에 해당 스프레드시트의 편집 권한도 공유해야 한다.

`team_v1`은 `01_실험·실행관리`을 **읽기 전용 실행 ID 등록부**로 사용한다. 등록되지 않은 실행에는 어떤 탭에도 새 행을 만들지 않으며, 등록 후 같은 CLI로 재전송한다. `02_결과요약`·`03_결과상세`의 같은 실행 ID 기존 행만 갱신하고, `04_에이전트소감`은 계산된 실행 ID와 에이전트 순번이 모두 맞는 행만 갱신한다. `01`, `06_결과분석`, `※오류정리`는 수정하지 않는다.

`truth.jsonl`의 `encounter.defeated`를 사건 단위로 성공/실패(`성공 / 실패`)로 세고, 실제 성공한 `craft` 이벤트만 도구 생성으로 센다. 그룹 조우는 엔진이 사건당 한 `encounter` 행만 남기므로 참여자 수로 중복 계산하지 않는다. 팀 양식의 `02` 도구 총계 및 `03` 도구 종류별 상세는 모두 성공 이벤트 수 기준이며, 상세 표기는 `5(A, B, C, G, H)`처럼 괄호 앞 공백 없이 작성한다.

```powershell
# 기존 로그를 Google 인증 없이 점검
python scripts\export_sheets.py logs\llm_mixed_v1_s1_20261202_215126 --dry-run --config .\google_sheets.export.json

# 명시적으로 한 번 전송/재전송
python scripts\export_sheets.py logs\llm_mixed_v1_s1_20261202_215126 --config .\google_sheets.export.json

# 이후 실행에서 로그 저장이 끝날 때만 자동 전송 (PowerShell 현재 세션)
$env:GOOGLE_SHEETS_EXPORT_CONFIG = (Resolve-Path .\google_sheets.export.json)
python scripts\run_llm.py --mock --turns 12
```

전송은 확인된 대상 셀만 `RAW`로 쓴다. 숫자 열은 숫자로, `성공 / 실패`·도구 상세·실패 사유는 문자열로 기록한다. 대상 셀에 수식이 있거나 실행 ID/헤더가 중복·누락이면 쓰기 전에 중단한다. 실행 행을 append하지 않으므로 동시 신규 실행도 `01`에 팀원이 등록한 행을 각각 찾아 갱신하며, 같은 로그 재전송은 그 행의 자동 집계 셀만 갱신한다.

| 시트 탭·열 | 원본 | 처리 |
| --- | --- | --- |
| `02_결과요약` E:AG | `meta.json`, `summary.json`, `truth.jsonl` | 수치·실행 시간·토큰·사건 합계를 숫자로 기록. A:D 및 특수 에이전트 수는 보존 |
| `03_결과상세` D:AO | `meta.json`, `truth.jsonl` 마지막 `turn_state` | 생존일/사망원인, 종별 조우 성공·실패, 성공 도구 생성, 시설 사건, 자연 풀 최종량 |
| `04_에이전트소감` D:G | `truth.jsonl`의 저장된 `reflection`, `meta.json` 모델 배정 | 실행 ID와 순번이 모두 맞는 행에만 실제 저장 소감·모델 기록 |
| `05_특수에이전트` C:E | `meta.json` 또는 설정의 `special_agents` | 기존 `(실행 ID, 에이전트 ID)` 행에서 확인된 필드만 기록 |
| `06_결과분석` | `truth.jsonl` | 쓰지 않음. dry-run에 객관적 이벤트 후보만 표시 |

## 관찰자 UI (실행 화면)
```
python -m uvicorn --app-dir . server24.app:app --port 8024        # http://127.0.0.1:8024
```
v0.1 관찰자와 같은 3열 구성이다: 왼쪽 개체 카드 / 가운데 턴 뷰어(계획 → 동행 협의 → 행동 큐 → 실행 결과) /
오른쪽 탭(대화, 동행·협상, 전체 로그, 환경, LLM). 위쪽에서 실행 방식(규칙 봇·모의 LLM·GPT·Claude), 봇 팀,
**시설 이용 규칙 v1/v2**, 턴·시드·대기·토큰 상한을 고르고 ▶ 시작한다. 끝난 실행은 `logs/` 에 저장되고 목록에서
다시 불러와 재생한다. 유료 모드(GPT·Claude)는 "비용 발생 확인"을 체크하고 확인창을 거쳐야 시작한다.
상단의 **에이전트별 초기 자원 설정**에서 각 에이전트의 열매·어류·식수·목재·석재를 0~20개로 지정할 수 있다.
기본값은 열매 6, 식수 6, 나머지 0이며 실행 방식과 관계없이 적용된다.

**프론트는 바뀔 수 있다고 보고 분리했다.** 화면은 `server24/static/`(HTML/CSS/JS, 빌드 없음)이고 서버와는 `/api/v1`
REST 만으로 통신한다. 계약은 [server24/API.md](server24/API.md). 다른 프론트를 쓰려면
`AIWORLD_FRONTEND_DIR=<폴더>` 로 서버를 띄우면 되고, 엔진·서버는 그대로다. 엔진 사건 → 화면 레코드 변환은
`aiworld24/view.py` 한 곳이다.

## 시설 이용 규칙 v1 / v2 비교
```
python scripts/simulate.py --team all --seeds 100 --facility-rule both        # 같은 시드로 두 규칙 비교 표
python scripts/run_llm.py --mock --facility-rule v2 --turns 12
```
설정 `facility.use_rule`: `v1`(기본, 한 턴 1명 + 신청 겹치면 소유자 포함 자유 대화 후 소유자가 이용자 결정) / `v2`(원하는 사람 전부). 자세한 내용은 DECISIONS.md.

## LLM 실행
```
python scripts/run_llm.py --mock --turns 12                    # 키 없이 파이프라인 점검
python scripts/run_llm.py --provider openai --turns 10 --max-tokens-total 600000 --price-in 0.10 --price-out 0.50
python scripts/run_llm.py --provider anthropic --turns 10      # ANTHROPIC_API_KEY 필요
```
키는 `.env`(v24/ 또는 상위 폴더)에서 읽고 값은 출력하지 않는다. 구조: `llm_backends.py`(공급자·장애 분류) /
`llm_prompt.py`(공개 규칙·스키마·영어 렌더링) / `llm_memory.py`(하루 요약 기억) / `llm.py`(정책·재질문·비용) /
`llm_mock.py`(모의). 해석 결정과 실제 호출 결과는 DECISIONS.md.

## 아직 없는 것
- 혼합 판(GPT 3 + Claude 3) 자리 배정, 2차 실험(특수 에이전트), Claude 실제 호출(API 키 없음), 60턴 실제 판.
- 화면에서 실행 중 수동 이벤트 주입(규칙서 1차 실험에서 비활성), 실시간 푸시(WebSocket/SSE; 지금은 폴링).

## CLI 이어가기 (체크포인트 / 기존 로그 복원)

가상환경을 활성화하고 이 저장소 폴더에서 실행한다. 기존 실행을 **45턴부터 총 60턴까지** 이어가는 CMD 예:

```cmd
python scripts/run_llm.py --resume logs\llm_gpt-6-luna_s2026 --check-resume
python scripts/run_llm.py --resume logs\llm_gpt-6-luna_s2026 --turns 60 --max-tokens-total 5000000
```

- 첫 명령은 API 클라이언트를 만들지 않는 무료 복원 검증이다. 두 번째 명령은 실제 모델을 호출하며 비용이 발생한다.
- `--turns 60`은 추가 60턴이 아니라 **마지막 턴 번호 60**이다. 모델·시드·시설 규칙은 원본을 이어받고 변경을 거부한다.
- `--max-tokens-total`은 이전 사용량을 포함한 누적 상한이다. 기존 2,506,081토큰에서 5,000,000으로 높이면 약 249만 토큰을 더 사용할 수 있다. 비용 상한도 누적 기준이며 모두 턴 사이에서 확인한다.
- 재개 출력은 `logs/llm_<모델>_s<시드>_resume_t<저장턴>_<시간>/`에 새로 저장한다. `--out`으로 지정한 폴더도 비어 있어야 한다. 원본은 수정하지 않는다. 새 실행도 같은 기본 경로가 이미 있으면 시간 접미사를 붙인다.
- 앞으로 단일 모델 CLI 실행은 시작 전과 **매 턴 완료 후** `checkpoint.json`을 원자적으로 저장한다. 주민/시설/자원, 식량 로트 유효기간, 창고 보관기간, 에이전트 기억과 읽은 통지 위치, 엔진 난수 상태, 누적 사용량을 보존한다.
- `Ctrl+C` 또는 실행 오류로 턴 도중 중단되면 마지막 완료 턴에서 재개한다. 미완료 턴의 사용량은 취소되지 않으므로 누적 예산에 포함하고 체크포인트의 `discarded_attempts`에 별도 기록한다. 실패한 턴의 행동을 중간부터 계속하지 않는다.
- 체크포인트 없는 구형 로그는 기록된 응답을 **API 없이** 재생해 복원한다. 전체 사건·난수·관측·통지가 일치해야만 재개한다. 응답 잘림, 빠진 로그, 버전/동작 불일치이면 추정 복원하지 않고 중단한다. 구형 mock 로그의 백엔드 난수는 복원 대상이 아니다.
- 웹 화면의 로그 불러오기는 여전히 재생 기능이다. 이번 이어가기는 `scripts/run_llm.py`의 CLI 기능이다.
- 원격 main의 모델 혼합 실행과 종료 후 감상 기능은 유지한다. 이번 체크포인트/이어가기는 단일 모델 실행 대상이며, `--provider mixed` 실행의 재개는 아직 지원하지 않는다.

2026-12-02의 기존 `llm_gpt-6-luna_s2026` 로그는 44턴·574호출·2,506,081토큰 상태까지 오프라인 복원 검증을 통과했다. 재개는 같은 실행 상태를 이어가는 것이며, 모델의 향후 응답까지 결정적으로 동일해진다는 뜻은 아니다.
