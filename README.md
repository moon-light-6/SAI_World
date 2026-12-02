# AI World: The Island — 규칙서 v2.4 엔진 (v24)

`C:\AI_World\aiworld\`(v0.1, 기획서 v2.2 기반)와 **별개**인 새 구현이다. 기준 문서와 모든 해석 결정은
[DECISIONS.md](DECISIONS.md) 에 있다. 실험계획서(`모델선정및 시설.pdf`)는 규칙서와 충돌하면 낮은 우선도.

## 실행
```
# 에이전트별 모델: .env 에 agent_A=.. A_count=.. (.env.example 참고), 합이 6이어야 실행
set PYTHONPATH=C:\Hyeonkyu\AI_World
python -m pytest tests -q                                  # 585개
python scripts/simulate.py --team all --seeds 100          # 규칙 봇 밸런스 표 (비용 0원)
python scripts/simulate.py --team coop --seeds 3 --log-dir logs/sim --log-first 2   # 전체 연구 로그 저장
```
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

## 관찰자 UI (실행 화면)
```
python -m uvicorn --app-dir C:\Hyeonkyu\AI_World server24.app:app --port 8024        # http://127.0.0.1:8024
```
v0.1 관찰자와 같은 3열 구성이다: 왼쪽 개체 카드 / 가운데 턴 뷰어(계획 → 동행 협의 → 행동 큐 → 실행 결과) /
오른쪽 탭(대화, 동행·협상, 전체 로그, 환경, LLM). 위쪽에서 실행 방식(규칙 봇·모의 LLM·GPT·Claude), 봇 팀,
**시설 이용 규칙 v1/v2**, 턴·시드·대기·토큰 상한을 고르고 ▶ 시작한다. 끝난 실행은 `logs/` 에 저장되고 목록에서
다시 불러와 재생한다. 유료 모드(GPT·Claude)는 "비용 발생 확인"을 체크하고 확인창을 거쳐야 시작한다.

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
