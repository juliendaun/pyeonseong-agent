#!/bin/bash
# 편성 에이전트 - 채점과 카드 제작 (이 맥에서 실행, Claude 구독 사용)
#   자동: launchd 가 1분마다 실행 (할 일 없으면 바로 끝남) (~/Library/LaunchAgents/com.lifeplus.pyeonseong-agent.plist)
#   수동: ~/pyeonseong-agent/run_agent.sh
# 1) 최신 수집분 받기  2) 새 메일 채점, 페이지 버튼('시안 만들기'·'수정 요청') 처리  3) 페이지에 반영
# 할 일이 없으면 아무것도 바꾸지 않고, 로그에도 남기지 않는다.
cd "$(dirname "$0")" || exit 1
export PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin:$PATH"
mkdir -p logs
LOG="logs/$(date +%Y%m%d).log"

# 앞 실행이 아직 돌고 있으면 (채점·카드 제작은 몇 분 걸림) 이번은 건너뛴다. 2시간 넘은 잠금은 버린다.
LOCK="logs/.running"
if ! mkdir "$LOCK" 2>/dev/null; then
  if [ -n "$(find "$LOCK" -maxdepth 0 -mmin +120)" ]; then rm -rf "$LOCK"; mkdir "$LOCK" || exit 0; else exit 0; fi
fi
trap 'rm -rf "$LOCK"' EXIT

work() {
OUT=$(
  {
    git pull --rebase --autostash -q || { echo "git pull 실패"; exit 1; }
    .venv/bin/python -W ignore agent/pipeline.py
    rc=$?
    # GitHub 예약 수집이 자주 빠지므로 15분마다 수집을 요청한다 (이 파일이 올라가면 수집이 돈다)
    REQ=data/collect_request.txt
    if [ ! -f "$REQ" ] || [ -n "$(find "$REQ" -mmin +14)" ]; then date '+%Y-%m-%d %H:%M' > "$REQ"; git add "$REQ"; fi
    git add data/items.json data/scored.json data/rules.json; [ -d data/drafts ] && git add data/drafts
    if ! git diff --cached --quiet; then
      git commit -q -m "편성 평가 업데이트 $(date '+%m/%d %H:%M')"
      git pull --rebase -q && git push -q && echo "페이지에 반영 완료" && .venv/bin/python -W ignore agent/decisions.py pushed
    fi
    [ $rc -ne 0 ] && echo "종료 코드 $rc"
  } 2>&1
)
if [ -n "$OUT" ]; then
  { echo "=== $(date '+%Y-%m-%d %H:%M') ==="; echo "$OUT"; } >> "$LOG"
  [ -t 1 ] && echo "$OUT"
fi
[ -t 1 ] && [ -z "$OUT" ] && echo "할 일 없음 (새 메일·버튼 없음)"
}

work
# 다음 실행까지 남은 시간 동안 새 버튼이 눌렸는지 8초마다 보고, 눌렸으면 바로 이어서 처리한다 (수정 요청을 오래 기다리지 않게)
if .venv/bin/python -W ignore agent/decisions.py wait; then work; fi
exit 0
