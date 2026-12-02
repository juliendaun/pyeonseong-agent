/**
 * 편성 에이전트 — 승인·보류·발행 기록용 구글 시트 웹앱
 *
 * 설치
 * 1. 새 구글 시트를 만들고 [확장 프로그램] → [Apps Script] 를 연다.
 * 2. 이 파일 내용을 붙여넣고 아래 SECRET 을 아무 긴 문자열로 바꾼다.
 * 3. [배포] → [새 배포] → 유형 '웹 앱'
 *      실행 사용자: 나 / 액세스 권한: 모든 사용자
 * 4. 나오는 웹 앱 URL 과 SECRET 을 site-config.js 와 GitHub Secrets 에 넣는다.
 */
const SECRET = 'CHANGE-ME-TO-A-LONG-RANDOM-STRING';
const SHEET = '기록';
const COLS = ['at', 'id', 'title', 'action', 'category', 'reason', 'reviewer'];

function sheet_() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sh = ss.getSheetByName(SHEET);
  if (!sh) {
    sh = ss.insertSheet(SHEET);
    sh.appendRow(COLS);
    sh.setFrozenRows(1);
  }
  return sh;
}

function json_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj))
    .setMimeType(ContentService.MimeType.JSON);
}

function doGet(e) {
  if ((e.parameter.secret || '') !== SECRET) return json_({ ok: false, error: 'secret' });
  const rows = sheet_().getDataRange().getValues();
  const head = rows.shift();
  const decisions = rows.map(r => Object.fromEntries(head.map((h, i) => [h, r[i] instanceof Date ? r[i].toISOString() : r[i]])));
  return json_({ ok: true, decisions });
}

function doPost(e) {
  const d = JSON.parse(e.postData.contents || '{}');
  if ((d.secret || '') !== SECRET) return json_({ ok: false, error: 'secret' });
  // approve: 승인(카드 제작) / hold: 보류(사유 필수) / redo: 카드 다시 만들기(요청 필수)
  // published: 발행 완료 / undo: 직전 결정 되돌리기
  if (!['approve', 'hold', 'redo', 'published', 'undo'].includes(d.action)) return json_({ ok: false, error: 'action' });
  if ((d.action === 'hold' || d.action === 'redo') && !String(d.reason || '').trim()) return json_({ ok: false, error: 'reason required' });
  const lock = LockService.getScriptLock();
  lock.waitLock(10000);
  try {
    sheet_().appendRow(COLS.map(c => c === 'at' ? new Date() : String(d[c] || '').slice(0, 1000)));
  } finally {
    lock.releaseLock();
  }
  return json_({ ok: true });
}
