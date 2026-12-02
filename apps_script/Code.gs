/**
 * 편성 에이전트 — 페이지 버튼 기록 (구글 시트 없음)
 *
 * 페이지에서 누른 버튼(시안 만들기·보류·수정 요청·발행 완료·되돌리기)을
 * 이 스크립트 안(스크립트 속성)에 저장한다. 맥의 에이전트가 5분마다 읽어 카드를 만든다.
 *
 * 설치 (마스터 계정으로 한 번)
 * 1. script.google.com → 새 프로젝트 → 이 내용 붙여넣기 → 저장
 * 2. 배포 → 새 배포 → 유형 '웹 앱' / 실행 사용자: 나 / 액세스 권한: 모든 사용자 → 배포
 * 3. 나오는 웹 앱 URL 을 에이전트에 알려 준다.
 *
 * PAGE_HASH  : 페이지 비밀번호의 SHA-256 (site-config.js 와 같은 값)
 * AGENT_TOKEN: 맥 에이전트 전용 열쇠 (저장소에 올리지 않는다)
 */
const PAGE_HASH = '__PAGE_HASH__';
const AGENT_TOKEN = '__AGENT_TOKEN__';
const ACTIONS = ['make', 'hold', 'redo', 'published', 'undo'];
const KEEP_PER_ITEM = 10;
const KEEP_DAYS = 180;

function json_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}

function sha256_(s) {
  return Utilities.computeDigest(Utilities.DigestAlgorithm.SHA_256, String(s), Utilities.Charset.UTF_8)
    .map(b => ((b + 256) % 256).toString(16).padStart(2, '0')).join('');
}

function who_(key) {
  if (key && key === AGENT_TOKEN) return 'agent';
  if (key && sha256_(key) === PAGE_HASH) return 'page';
  return null;
}

function doGet(e) {
  if (!who_(e.parameter.key)) return json_({ ok: false, error: 'key' });
  const props = PropertiesService.getScriptProperties().getProperties();
  const decisions = {};
  Object.keys(props).forEach(k => { if (!k.startsWith('_')) decisions[k] = JSON.parse(props[k]); });
  return json_({ ok: true, decisions, heartbeat: props._heartbeat ? JSON.parse(props._heartbeat) : null });
}

function doPost(e) {
  const d = JSON.parse((e.postData && e.postData.contents) || '{}');
  const role = who_(d.key);
  if (!role) return json_({ ok: false, error: 'key' });
  const store = PropertiesService.getScriptProperties();
  const now = new Date().toISOString();

  // 맥 에이전트: 살아 있다는 신호와 지금 하는 일
  if (d.action === 'heartbeat') {
    if (role !== 'agent') return json_({ ok: false, error: 'key' });
    store.setProperty('_heartbeat', JSON.stringify({ at: now, msg: String(d.msg || '').slice(0, 300) }));
    prune_(store);
    return json_({ ok: true });
  }

  if (!ACTIONS.includes(d.action) || !/^[0-9a-f]{6,32}$/.test(String(d.id || ''))) return json_({ ok: false, error: 'action' });
  if (d.action === 'redo' && !String(d.note || '').trim()) return json_({ ok: false, error: '수정할 내용을 적어 주세요' });
  const lock = LockService.getScriptLock();
  lock.waitLock(10000);
  try {
    const hist = JSON.parse(store.getProperty(d.id) || '[]');
    hist.push({
      at: now, action: d.action,
      note: String(d.note || '').slice(0, 800), link: String(d.link || '').slice(0, 300),
      who: String(d.who || '').slice(0, 30),
    });
    store.setProperty(d.id, JSON.stringify(hist.slice(-KEEP_PER_ITEM)));
  } finally {
    lock.releaseLock();
  }
  return json_({ ok: true, at: now });
}

function prune_(store) {
  const cutoff = new Date(Date.now() - KEEP_DAYS * 864e5).toISOString();
  const props = store.getProperties();
  Object.keys(props).forEach(k => {
    if (k.startsWith('_')) return;
    const hist = JSON.parse(props[k]);
    if (!hist.length || hist[hist.length - 1].at < cutoff) store.deleteProperty(k);
  });
}
