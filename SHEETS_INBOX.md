## Google Sheets 동기화 명령어

### 1. 최초 1회 설정

개인 설정 파일 생성:

```cmd
copy google_sheets.export.example.json google_sheets.export.json
```

`oauth_client.json`을 프로젝트 루트에 준비한 뒤 개인 OAuth 인증:

```cmd
python scripts/sheets_login.py
```

### 2. 개별 실험 결과 등록 (권장)

실행 ID를 `01_실험·실행관리`에 먼저 등록한 후 사용합니다.

**① 미리보기**

```cmd
python scripts/sheets_sync.py push <run_id> --dry-run
```

**② Google Sheets 반영**

```cmd
python scripts/sheets_sync.py push <run_id>
```

### 3. 전체 로그 동기화

현재 PC의 `logs/`에 있는 모든 실행 로그를 검사합니다.

**① 미리보기**

```cmd
python scripts/sheets_sync.py reconcile --dry-run
```

**② Google Sheets 반영**

```cmd
python scripts/sheets_sync.py reconcile
```

### 4. 추가 옵션

| 옵션 | 설명 |
|---|---|
| `--dry-run` | 실제 기록 없이 변경 예정 내용 확인 |
| `--yes` | 쓰기 전 확인 과정 생략 |
| `--config <경로>` | 개인 설정 파일 경로 변경 |
| `--logs-dir <경로>` | 로그 폴더 경로 변경 |

**예시**

```cmd
python scripts/sheets_sync.py push <run_id> --yes
python scripts/sheets_sync.py reconcile --logs-dir my_logs
```

> **주의사항**
> - 모든 팀원은 개인 OAuth 인증을 사용합니다.
> - 실행 ID는 반드시 `01_실험·실행관리`에 먼저 등록해야 합니다.
> - `reconcile`은 현재 PC에 존재하는 로컬 로그만 검사합니다.
> - 실제 반영 전에는 `--dry-run`으로 변경 내용을 확인하는 것을 권장합니다.

자세한 설정 및 운영 규칙은 아래 [Google 스프레드시트 실험 로그 운영](#google-스프레드시트-실험-로그-운영) 문서를 참고하세요.