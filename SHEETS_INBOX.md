## Google Sheets 실험 로그 기록

### 1. 팀원 작업

실험이 완료되면 `logs/실행ID/` 폴더를 본인 GitHub 브랜치에 커밋하고 Push한다.

```bash
git add logs/
git commit -m "data: add experiment logs"
git push
```

로그 폴더에는 다음 파일이 포함되어야 한다.

- `meta.json`
- `truth.jsonl`
- `summary.json`

실행 ID는 Google Sheets의 `01_실험·실행관리`에 등록한다.

팀원은 로그 업로드까지만 담당하며, 시트 기록 작업은 하지 않는다.

### 2. 승아 작업

팀원 로그를 가져온 뒤 프로젝트의 `sheet_inbox/`에 실행 폴더 전체를 복사한다.
> Ctrl + Alt + F로 실행ID를 찾아서 진행

```text
sheet_inbox/
└── 실행ID/
    ├── meta.json
    ├── truth.jsonl
    └── summary.json
```

로그 폴더를 준비한 후 프로젝트 루트에서 실행한다.

**미리보기**

```cmd
python scripts\export_sheets.py "sheet_inbox\실행ID" --dry-run --config .\google_sheets.export.json
```

**Google Sheets 반영**

```cmd
python scripts\export_sheets.py "sheet_inbox\실행ID" --config .\google_sheets.export.json
```

### 3. 운영 원칙

- Google Sheets 기록은 승아 PC에서만 실행한다.
- 팀원은 GitHub에 로그를 올리고 정리된 시트를 확인한다.
- 실행 ID가 시트에 등록되어 있어야 결과를 기록할 수 있다.
- 기존 실행 ID가 있으면 해당 행의 자동 집계 결과를 갱신한다.
- 원본 로그는 보존한다.
- Google Sheets 인증 파일과 개인 설정 파일은 Git에 올리지 않는다.

### 4. 개인 설정 파일

승아 PC에서만 다음 파일을 사용한다.

- `google_sheets.export.json`
- `oauth_client.json`
- `.google_sheets_oauth_token.json`

대상 스프레드시트 ID는 개인 설정 파일에서 관리한다.