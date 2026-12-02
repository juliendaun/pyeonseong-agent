# LIFEPLUS 편성 에이전트 (HOT & NEW)

라플 공식 Gmail로 받은 보도자료를 모아 AI가 1차 평가하고, 사람이 승인한 것만 인스타 캐러셀(1080×1350, 6~8장)로 만들어 발행 대기열에 올린다.

```
01 Gmail 수집 → 02 롱리스트 → 03 AI 1차 평가(시의성, 저장/공유)
→ 04 사람 확인(승인 / 보류+사유) → 05 카드 제작(캐러셀 스킬 기준)
→ 06 발행 대기열(날짜 빠른 순, 같은 발행처 2일 연속 X) → 07 담당자가 발행 → '발행 완료' 표시
```

## 구성
| 경로 | 내용 |
|---|---|
| `index.html`, `site-config.js` | 편성 에이전트 페이지 (GitHub Pages) |
| `config/scoring.yaml` | 평가 기준 (시의성, 저장/공유 0~10점, 둘 다 6점 이상이면 발행 후보) |
| `config/settings.yaml` | Gmail 검색식, 모델, 보관 기간 |
| `agent/pipeline.py` | 1회 실행: 수집 → 평가 → 승인된 항목 카드 제작 |
| `agent/render_cards.py` | 캐러셀 렌더러 (커버 배지, 정보 박스, 밝은형/어두운형, 정보 장) |
| `apps_script/Code.gs` | 승인·보류·발행 기록용 구글 시트 웹앱 |
| `.github/workflows/agent.yml` | 2시간마다 자동 실행 (한국 시간 07~21시) |
| `data/` | 실행 결과 (자동 커밋) |

## 처음 설정 (한 번만)
1. **GitHub 저장소**: 이 폴더를 공개 저장소로 올리고 Settings → Pages → Branch `main` / `/(root)` 선택.
2. **Claude API 키**: console.anthropic.com 에서 발급 → Settings → Secrets → Actions 에 `ANTHROPIC_API_KEY`.
3. **Gmail 읽기 권한**: Google Cloud 콘솔에서 OAuth 클라이언트(데스크톱 앱) 생성 →
   `python agent/get_gmail_token.py client_secret.json` → 팀 계정으로 로그인, 허용 →
   출력된 `GMAIL_CLIENT_ID`, `GMAIL_CLIENT_SECRET`, `GMAIL_REFRESH_TOKEN` 을 Secrets 에 등록.
4. **구글 시트**: 새 시트 → 확장 프로그램 → Apps Script → `apps_script/Code.gs` 붙여넣기, `SECRET` 변경 →
   배포(웹 앱, 실행: 나, 액세스: 모든 사용자) → 웹 앱 URL 을
   Secrets `SHEET_WEBAPP_URL`, `SHEET_SECRET` 과 `python agent/set_password.py --sheet <URL> <SECRET>` 에 넣기.
5. **페이지 비밀번호**: `python agent/set_password.py` (데모 비밀번호를 꼭 바꿀 것).
6. Actions 탭 → "편성 에이전트" → Run workflow 로 첫 실행.

## 주의
- 공개 저장소라 `data/` 의 보도자료 요약, 이미지, 카드는 주소를 아는 누구나 볼 수 있다. 엠바고 자료는 넣지 말 것.
- 비밀번호 화면은 가볍게 가리는 용도다.
- `data/items.json` 의 `[예시]` 항목과 `demo-hex` 는 데모용이다. 첫 실행 전에 지워도 된다.
