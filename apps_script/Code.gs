/**
 * LIFEPLUS TV 인스타그램 콘텐츠 에이전트 — 페이지 버튼 기록 + 직접 자료 받기 (구글 시트 없음)
 *
 * - 버튼 기록(시안 만들기·보류·수정 요청·발행 완료·되돌리기): 스크립트 속성에 저장
 * - 직접 만들기 자료(글·사진): 이 계정 드라이브의 「콘텐츠 에이전트 직접 자료」 폴더에 저장
 * 맥의 에이전트가 5분마다 읽어 카드를 만든다.
 *
 * 설치·교체 (마스터 계정으로)
 * 1. script.google.com → 프로젝트 → 이 내용 붙여넣기 → 저장
 * 2. 처음: 배포 → 새 배포 → 웹 앱 / 실행 사용자: 나 / 액세스 권한: 모든 사용자
 *    교체: 배포 → 배포 관리 → 연필(수정) → 버전: 새 버전 → 배포   (주소가 그대로 유지된다)
 *
 * PAGE_HASH  : 페이지 비밀번호의 SHA-256 (site-config.js 와 같은 값)
 * AGENT_TOKEN: 맥 에이전트 전용 열쇠 (저장소에 올리지 않는다)
 */
const PAGE_HASH = '__PAGE_HASH__';
const AGENT_TOKEN = '__AGENT_TOKEN__';
const ACTIONS = ['make', 'hold', 'redo', 'published', 'undo'];
const KEEP_PER_ITEM = 10;
const KEEP_DAYS = 180;
const FOLDER = '콘텐츠 에이전트 직접 자료';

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

function root_() {
  // drive.file 권한: 이 스크립트가 만든 폴더만 열 수 있으므로, 만들 때 받은 폴더 ID를 기억해 둔다
  const store = PropertiesService.getScriptProperties();
  const id = store.getProperty('_folder');
  if (id) {
    try { return DriveApp.getFolderById(id); } catch (err) { /* 지워졌으면 새로 만든다 */ }
  }
  const f = DriveApp.createFolder(FOLDER);
  store.setProperty('_folder', f.getId());
  return f;
}

function entryFolder_(id) {
  return root_();   // 한 폴더에 '<id>_파일이름' 으로 모아 둔다
}

function doGet(e) {
  const role = who_(e.parameter.key);
  if (!role) return json_({ ok: false, error: 'key' });
  const props = PropertiesService.getScriptProperties().getProperties();

  // 맥 에이전트: 직접 자료 파일 내려받기 (등록된 파일만)
  if (e.parameter.file) {
    if (role !== 'agent') return json_({ ok: false, error: 'key' });
    const fid = e.parameter.file;
    const known = Object.keys(props).some(k => k.startsWith('_m_') && props[k].indexOf(fid) >= 0);
    if (!known) return json_({ ok: false, error: 'file' });
    const f = DriveApp.getFileById(fid);
    return json_({ ok: true, name: f.getName(), mime: f.getMimeType(), data: Utilities.base64Encode(f.getBlob().getBytes()) });
  }

  const decisions = {}, manual = {};
  Object.keys(props).forEach(k => {
    if (k.startsWith('_m_')) manual[k.slice(3)] = JSON.parse(props[k]);
    else if (!k.startsWith('_')) decisions[k] = JSON.parse(props[k]);
  });
  return json_({ ok: true, decisions, manual, heartbeat: props._heartbeat ? JSON.parse(props._heartbeat) : null });
}

function addDecision_(store, id, entry) {
  const hist = JSON.parse(store.getProperty(id) || '[]');
  hist.push(entry);
  store.setProperty(id, JSON.stringify(hist.slice(-KEEP_PER_ITEM)));
}

function doPost(e) {
  const d = JSON.parse((e.postData && e.postData.contents) || '{}');
  const role = who_(d.key);
  if (!role) return json_({ ok: false, error: 'key' });
  const store = PropertiesService.getScriptProperties();
  const now = new Date().toISOString();
  const validId = /^[0-9a-f]{6,32}$/.test(String(d.id || ''));

  // 맥 에이전트: 살아 있다는 신호와 지금 하는 일
  if (d.action === 'heartbeat') {
    if (role !== 'agent') return json_({ ok: false, error: 'key' });
    store.setProperty('_heartbeat', JSON.stringify({ at: now, msg: String(d.msg || '').slice(0, 300) }));
    prune_(store);
    return json_({ ok: true });
  }

  // 직접 만들기 1단계: 사진 한 장 올리기 → 드라이브 파일 ID
  if (d.action === 'upload') {
    if (!validId || !d.data) return json_({ ok: false, error: 'upload' });
    const blob = Utilities.newBlob(Utilities.base64Decode(d.data), d.mime || 'image/jpeg', d.id + '_' + String(d.name || 'photo.jpg').slice(0, 80));
    const f = entryFolder_(d.id).createFile(blob);
    return json_({ ok: true, file: f.getId() });
  }

  // 직접 만들기 2단계: 글·링크·정보 저장 + '시안 만들기' 기록
  if (d.action === 'manual') {
    if (!validId || !String(d.title || '').trim()) return json_({ ok: false, error: '제목을 적어 주세요' });
    const text = String(d.text || '');
    const textFile = text ? entryFolder_(d.id).createFile(d.id + '_내용.txt', text, MimeType.PLAIN_TEXT).getId() : '';
    const meta = {
      id: d.id, at: now, title: String(d.title).slice(0, 100), kind: String(d.kind || '기타').slice(0, 10),
      date: String(d.date || '').slice(0, 10), date_type: String(d.date_type || '').slice(0, 10),
      credit: String(d.credit || '').slice(0, 60), note: String(d.note || '').slice(0, 500),
      links: (d.links || []).map(String).slice(0, 10).map(u => u.slice(0, 500)),
      files: (d.files || []).map(String).slice(0, 20), text_file: textFile, who: String(d.who || '').slice(0, 30),
    };
    const lock = LockService.getScriptLock();
    lock.waitLock(10000);
    try {
      store.setProperty('_m_' + d.id, JSON.stringify(meta));
      addDecision_(store, d.id, { at: now, action: 'make', note: '', link: '', who: meta.who });
    } finally {
      lock.releaseLock();
    }
    return json_({ ok: true, at: now });
  }

  if (!ACTIONS.includes(d.action) || !validId) return json_({ ok: false, error: 'action' });
  if (d.action === 'redo' && !String(d.note || '').trim()) return json_({ ok: false, error: '수정할 내용을 적어 주세요' });
  const lock = LockService.getScriptLock();
  lock.waitLock(10000);
  try {
    addDecision_(store, d.id, {
      at: now, action: d.action,
      note: String(d.note || '').slice(0, 800), link: String(d.link || '').slice(0, 300),
      who: String(d.who || '').slice(0, 30),
    });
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

/** 처음 한 번 편집기에서 '실행' → 드라이브 권한 허용 → 「콘텐츠 에이전트 직접 자료」 폴더 생성 */
function setup() {
  const f = root_();
  Logger.log('준비 완료: ' + f.getName() + ' 폴더');
}
