# 공용 Google Drive 로그 자동 기록

팀원은 브라우저로 공용 Google Drive 폴더에 완성된 실행 로그 **폴더 전체**를 업로드하고, 승아 PC만 Google Sheets OAuth 로그인과 감시 프로그램을 실행합니다. 승아가 로그를 받아 다시 복사할 필요는 없습니다.

## 팀원이 할 일

1. 실험이 끝나면 `logs` 아래의 실행 폴더 하나를 선택합니다.
2. 공용 Google Drive의 `completed_runs` 폴더(팀에서 공유한 업로드 위치)에 그 실행 폴더를 통째로 업로드합니다. 폴더 안의 `meta.json`, `truth.jsonl`, `summary.json`을 포함해야 합니다.
3. 업로드가 끝나면 끝입니다. Python 설치, OAuth 클라이언트, Google Cloud 설정, Google 로그인, CMD 실행은 필요 없습니다.

실행 ID는 시트 `01_실험·실행관리`에 팀원이 먼저 등록해야 합니다. 아직 등록하지 않아도 로그를 업로드할 수 있으며, 승아 PC 감시기가 `[WAIT]` 상태로 보관했다가 등록 후 자동 전송합니다.

## 승아 PC에서 처음 한 번 설정

1. Google Drive for desktop에서 공용 `completed_runs` 폴더가 로컬에 동기화되는지 확인합니다. 탐색기 주소창에서 폴더를 열고 실제 Windows 경로를 복사합니다.
2. `google_sheets.export.example.json`을 복사해 Git 제외 대상인 `google_sheets.export.json`을 만듭니다. `watch.inbox_dir`에 위 경로를 JSON 문자열로 넣습니다. 예시:

```json
"watch": {
  "inbox_dir": "C:\\Users\\seunga\\Google Drive\\Shared drives\\SAI World\\completed_runs",
  "poll_seconds": 5,
  "stability_seconds": 10
}
```

3. 테스트가 끝날 때까지 `spreadsheet_id`는 테스트 사본 ID를 유지합니다. 운영 시트로 전환하려면 별도 설정 파일을 만들거나 문서 ID를 바꾸며, 성공 상태는 시트 ID별로 분리됩니다.
4. 데스크톱 OAuth 클라이언트 JSON을 설정 파일 옆에 `oauth_client.json`으로 둔 뒤 한 번 로그인합니다.

```cmd
python scripts\sheets_login.py --config .\google_sheets.export.json
```

## 승아 PC의 평소 실행

```cmd
python scripts\watch_sheet_inbox.py --config .\google_sheets.export.json
```

감시기는 `watch.inbox_dir` 바로 아래 폴더만 처리합니다. Google Drive가 파일을 동기화하는 중이면 세 필수 로그가 모두 있고 변경이 `stability_seconds` 동안 멈출 때까지 기다립니다. 원본 폴더는 수정·이동·삭제하지 않습니다.

성공 상태는 공유 Google Drive가 아닌 승아 PC의 `%LOCALAPPDATA%\SAI_World\sheet_inbox_state\<스프레드시트-ID>.json`에 저장됩니다. 따라서 테스트 사본과 운영 시트는 같은 Drive 폴더를 보더라도 서로의 성공 기록을 공유하지 않습니다.

| CMD 상태 | 의미 |
| --- | --- |
| `[COPYING]` | Drive 동기화 또는 파일 복사가 끝나기를 기다리는 중 |
| `[WAIT]` | 실행 ID 미등록 또는 결과 행 미준비. 다음 확인 때 재시도 |
| `[AUTH]` | 승아 PC OAuth 로그인·권한을 확인해야 함 |
| `[RETRY]` | 네트워크/API 일시 오류. 로그를 보존하고 재시도 |
| `[SENT]` | 지정된 결과 셀 기록과 로컬 성공 상태 저장 완료 |
| `[SKIP]` | 현재 대상 시트에 이미 성공한 실행 ID라 API 쓰기 없이 건너뜀 |

멈추려면 `Ctrl+C`를 누릅니다. 수동 재전송은 아래처럼 실행할 수 있습니다.

```cmd
python scripts\export_sheets.py "C:\Users\seunga\Google Drive\Shared drives\SAI World\completed_runs\llm_mixed_v1_s1_20261202_215126" --config .\google_sheets.export.json
```

`oauth_client.json`, OAuth 토큰, 실제 설정 파일, 로컬 성공 상태는 Git에 포함하지 않습니다. Google Drive 동기화 폴더 안에는 성공 상태 파일을 만들지 않습니다.
