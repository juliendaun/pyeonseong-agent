#!/bin/bash
# 편성 에이전트 - 평가와 카드 제작 (이 맥에서 실행, Claude 구독 사용)
#   터미널에서:  ~/pyeonseong-agent/run_agent.sh
# 1) 최신 수집분·승인 기록 받기  2) AI 평가·카드 제작  3) 페이지에 반영
cd "$(dirname "$0")" || exit 1
export PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin:$PATH"
mkdir -p logs
LOG="logs/$(date +%Y%m%d).log"
{
  echo "=== $(date '+%Y-%m-%d %H:%M') 실행 ==="
  git pull --rebase --autostash -q || { echo "git pull 실패"; exit 1; }
  .venv/bin/python -W ignore agent/pipeline.py
  rc=$?
  git add data
  if ! git diff --cached --quiet; then
    git commit -q -m "편성 평가 업데이트 $(date '+%m/%d %H:%M')"
    git pull --rebase -q && git push -q && echo "페이지에 반영 완료"
  else
    echo "바뀐 내용 없음"
  fi
  echo "종료 코드 $rc"
} 2>&1 | tee -a "$LOG"
