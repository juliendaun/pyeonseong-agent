# LIFEPLUS 편성 에이전트 (취재·소재 + HOT & NEW)

**메일함(master.lpbucket@)이 출발점이고, 모든 일은 에이전트 페이지에서 한다.** 구글 시트는 쓰지 않는다(12/2).
페이지: https://juliendaun.github.io/pyeonseong-agent/ (팀 공용 비밀번호)

```
01 수집      GitHub Actions(무료, 15분마다)   메일함의 최근 3일 메일 전부 → data/inbox.json
02 채점      맥 run_agent.sh (5분마다, launchd)  채점 규칙 v0.2. 보도자료가 아닌 메일은 '제외'로 남김
03 사람 확인  페이지 버튼                      시안 만들기 / 보류(사유)
04 카드 제작  맥 run_agent.sh                   '시안 만들기' 누른 것 → 카드 JPG + 검수 5개
05 수정      페이지 '수정 요청' + 고칠 내용     다음 실행(5분 안)에 다시 제작
06 발행      담당자                            올린 뒤 '발행 완료' + 게시물 링크
```

- 버튼 기록은 마스터 계정의 Apps Script 웹 앱(`apps_script/Code.gs`, 시트 없음)에 저장된다.
  페이지 비밀번호를 아는 사람만 기록할 수 있다. 맥 에이전트는 따로 받은 열쇠로 읽는다.
- 맥이 5분마다 '살아 있음'을 알려서, 페이지 위쪽 불빛으로 에이전트 상태를 볼 수 있다 (초록: 작동 중, 빨강: 맥 꺼짐·잠자기).
- 파일 나눠 쓰기: `inbox.json`·`state.json`·`sources/` 는 GitHub(수집)만, `items.json`·`scored.json`·`drafts/` 는 맥만 쓴다.

## 채점 규칙 v0.2 (`config/scoring.yaml`)
- 분류 5종: 현장 · 프리뷰 · 알림 · 회신 · 제외
- 5축 각 0~25: 시의성 · 화제성 · 경험 가능 · 자료 확보 · **저장/공유(12/2 추가)**
- 총점 = 다섯 축 점수 합 (0~100). 축마다 20/15/10/5/0 다섯 칸 중 하나 (12/18 v0.5). 12/21 v0.6부터 가점·감점 없음: 광고 제안은 회신, 끝난 행사 결과는 제외, 재발송은 중복 표시로 추천에서 뺀다
- 상태: 총점 70↑ 또는 HOT & NEW 발행 후보면 '후보', 회신·제외는 '보류'
- **HOT & NEW 발행 후보**: 프리뷰·알림 중 시의성 15↑ 그리고 저장/공유 15↑ (12/2 피드백)
- 형식: 85↑ 또는 현장 D-3 이내 → 게시물+스토리
- 같은 발행처는 2일 연속 발행하지 않는다 (페이지 발행 대기에 경고)

## 카드 (12/2 피드백, lifeplus-insta-carousel 스킬 기준)
템플릿 2종(신작 소개 / 화제작·화제인물). 커버(AI가 지은 헤드카피·서브카피, 가로형 로고 1개, 배지 없음) → 내지(로고 없음). 자세한 규칙은 `template/GUIDE.md`. 1080×1350 JPG.
검수 5개(스틸 사용 조건 · 엠바고 · 팩트 · 크레딧 · 톤)를 함께 만들고, 하나라도 '확인 필요'면 발행 전에 확인한다.

## 맥에서 실행
자동: `~/Library/LaunchAgents/com.lifeplus.pyeonseong-agent.plist` 가 5분마다 `run_agent.sh` 를 돌린다.
할 일(새 메일, 새 버튼)이 없으면 아무것도 바꾸지 않는다. 맥이 잠자면 멈추고, 깨면 이어서 한다.
```bash
~/pyeonseong-agent/run_agent.sh                                     # 지금 바로 한 번
launchctl unload ~/Library/LaunchAgents/com.lifeplus.pyeonseong-agent.plist   # 자동 실행 끄기
launchctl load   ~/Library/LaunchAgents/com.lifeplus.pyeonseong-agent.plist   # 다시 켜기
```
처음 한 번: `python3 -m venv .venv && .venv/bin/pip install -r agent/requirements.txt`, `claude` 로그인(구독 계정),
버튼 기록 연결 `~/.config/pyeonseong-agent/decisions.json` (`{"url": 웹 앱 주소, "token": 에이전트 열쇠}`)
과 `agent/set_password.py --decisions <웹 앱 주소>`.

## 주의
- 공개 저장소라 `data/` 의 보도자료 요약·이미지·카드는 주소를 아는 사람이 볼 수 있다. 엠바고 자료 주의.
- 보도자료 스틸의 SNS 사용 조건은 건별로 배급사에 확인한다.
- Gmail 연결 앱은 12/9 '프로덕션'으로 게시해 7일 만료가 없다 (Google 인증 심사 전이라 허용할 때 '확인하지 않은 앱' 경고가 뜬다). 연결이 끊기면 `agent/get_gmail_token.py` 로 다시 허용.
