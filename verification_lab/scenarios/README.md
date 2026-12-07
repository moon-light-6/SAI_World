# 시나리오 추가 안내

새 시나리오는 `input`과 `evaluation_truth`를 분리한 JSON 파일로 추가합니다. 합성 사례는 `source_type`을 `synthetic`으로 둡니다.

실제 로그를 확인한 사례만 `observed`로 지정하고 최상위 `source_metadata`에 다음 항목을 기록합니다.

- `run_id`: 원본 실행 식별자
- `source_file`: 원본 로그 파일명 또는 경로
- `source_url`: 원본 로그 출처 URL. 없으면 빈 문자열
- `turn`: 원본 턴 번호
- `record_index`: 원본 로그 레코드 인덱스
- `original_event`: 변경하지 않은 원본 이벤트 객체

`original_event`, 정답, 사건 후 대화 및 최종 실행 결과는 `input`에 넣지 않습니다. `conversation_history`에는 검증 시점 이전 내용만 포함합니다. 로더는 출처 필드가 `input` 안에 섞이는 것을 거부합니다. 실제 로그를 확인하지 않은 예시나 자리표시자를 observed 사례로 저장하지 않습니다.

```json
{
  "source_type": "observed",
  "source_metadata": {
    "run_id": "원본에서 확인한 값",
    "source_file": "원본 로그 파일명",
    "source_url": "",
    "turn": 1,
    "record_index": 0,
    "original_event": {}
  },
  "input": {},
  "evaluation_truth": {}
}
```

위 예시는 필드 구조 설명용이며 실제 관측 사례가 아닙니다.
