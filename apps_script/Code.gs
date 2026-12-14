/**
 * LIFEPLUS TV 인스타그램 콘텐츠 에이전트 — 페이지 버튼 기록 + 직접 자료 받기 (구글 시트 없음)
 *
 * - 버튼 기록(시안 만들기·보류·수정 요청·발행 완료·되돌리기): 스크립트 속성에 저장
 * - 직접 만들기 자료(글·사진): 스크립트 임시 보관함에 6시간 (맥 에이전트가 5분마다 가져가 저장)
 * - 선별 / PO 컨펌(담기, OK, 반려): 스크립트 속성 '_s_<id>' 에 저장 (12/3 추가)
 * - 코치 평가(12/14): 코치 한 명의 점수 하나를 '_v_<시안 id>_<코치 열쇠>' 에 저장. 같은 이름으로 다시 내면 덮어쓴다
 * 맥의 에이전트가 5분마다 읽어 카드를 만든다.
 *
 * 설치·교체 (마스터 계정으로)
 * 1. script.google.com → 프로젝트 → 이 내용 붙여넣기 → 저장
 * 2. 처음: 배포 → 새 배포 → 웹 앱 / 실행 사용자: 나 / 액세스 권한: 모든 사용자
 *    교체: 배포 → 배포 관리 → 연필(수정) → 버전: 새 버전 → 배포   (주소가 그대로 유지된다)
 *
 * PAGE_HASH  : 페이지 비밀번호의 SHA-256 (site-config.js 와 같은 값)
 * COACH_HASH : 코치 전용 비밀번호의 SHA-256. 이 비밀번호로는 시안 평가만 할 수 있다 (삭제, 수정, 발행 불가)
 *              agent/setup_coach.py 가 세 값을 채운 완성본을 클립보드에 넣어 준다
 * AGENT_TOKEN: 맥 에이전트 전용 열쇠 (저장소에 올리지 않는다)
 */
const PAGE_HASH = '__PAGE_HASH__';
const AGENT_TOKEN = '__AGENT_TOKEN__';
const COACH_HASH = '__COACH_HASH__';
const VOTE_AXES = 4;      // 시의성, 화제성, 경험 가능, 저장/공유 (각 1~5점)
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
  if (key && sha256_(key) === COACH_HASH) return 'coach';
  return null;
}

// ── 직접 만들기 자료: 드라이브 대신 스크립트 임시 보관함(최대 6시간)에 나눠 담는다 (추가 권한 필요 없음) ──
// 맥 에이전트가 5분마다 가져가서 맥에 저장한다.
const CHUNK = 90000;      // 보관함 한 칸 최대 100KB
const KEEP_SEC = 21600;   // 6시간

function putData_(key, b64) {
  const cache = CacheService.getScriptCache(), parts = {};
  let n = 0;
  for (let i = 0; i < b64.length; i += CHUNK) parts[key + '_' + (n++)] = b64.slice(i, i + CHUNK);
  parts[key + '_n'] = String(n);
  cache.putAll(parts, KEEP_SEC);
}

function getData_(key) {
  const cache = CacheService.getScriptCache();
  const n = Number(cache.get(key + '_n') || 0);
  if (!n) return null;
  const keys = [];
  for (let i = 0; i < n; i++) keys.push(key + '_' + i);
  const got = cache.getAll(keys);
  if (Object.keys(got).length < n) return null;
  return keys.map(k => got[k]).join('');
}

// 코치 열쇠: 이름으로 만든다 (다른 기기에서 다시 내도 한 사람 한 표)
function coachKey_(who) { return sha256_(String(who || '').replace(/\s+/g, '')).slice(0, 12); }

// 시안별 평가 모음. 코치에게는 자기 점수만 준다 (평균, 순위, 참여 인원, 다른 코치 점수는 주지 않는다)
function votes_(props, role, who) {
  const out = {}, me = coachKey_(who);
  Object.keys(props).filter(k => k.startsWith('_v_')).forEach(k => {
    const m = /^_v_([0-9a-f]+)_([0-9a-f]+)$/.exec(k);
    if (m) (out[m[1]] = out[m[1]] || []).push(Object.assign({ k: m[2] }, JSON.parse(props[k])));
  });
  if (role !== 'coach') return out;
  Object.keys(out).forEach(id => {
    const mine = who && out[id].find(v => v.k === me);
    if (mine) out[id] = { mine: { s: mine.s, c: mine.c } }; else delete out[id];
  });
  return out;
}

function doGet(e) {
  const role = who_(e.parameter.key);
  if (!role) return json_({ ok: false, error: 'key' });
  const props = PropertiesService.getScriptProperties().getProperties();

  // 맥 에이전트: 직접 자료 파일 내려받기 (등록된 파일만)
  if (e.parameter.file) {
    if (role !== 'agent') return json_({ ok: false, error: 'key' });
    const fid = e.parameter.file;
    // 직접 만들기 자료, 또는 수정 요청에 첨부한 사진만 내려준다
    const known = Object.keys(props).some(k => (k.startsWith('_m_') || !k.startsWith('_')) && props[k].indexOf(fid) >= 0);
    if (!known) return json_({ ok: false, error: 'file' });
    const data = getData_(fid);
    if (data === null) return json_({ ok: false, error: '보관 시간(6시간)이 지나 자료가 사라졌습니다' });
    return json_({ ok: true, data: data });
  }

  if (role === 'coach') {
    const sl = {};
    Object.keys(props).filter(k => k.startsWith('_s_')).forEach(k => { sl[k.slice(3)] = { state: JSON.parse(props[k]).state }; });
    return json_({ ok: true, role, shortlist: sl, votes: votes_(props, role, e.parameter.who) });
  }

  const decisions = {}, manual = {}, shortlist = {};
  Object.keys(props).forEach(k => {
    if (k.startsWith('_m_')) manual[k.slice(3)] = JSON.parse(props[k]);
    else if (k.startsWith('_s_')) shortlist[k.slice(3)] = JSON.parse(props[k]);
    else if (!k.startsWith('_')) decisions[k] = JSON.parse(props[k]);
  });
  return json_({ ok: true, decisions, manual, shortlist, votes: votes_(props, role), heartbeat: props._heartbeat ? JSON.parse(props._heartbeat) : null });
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

  // 코치 평가
  if (d.action === 'vote') {
    if (role === 'agent') return json_({ ok: false, error: 'role' });          // 코치, 또는 이름을 적고 코치용 화면에 들어온 담당자
    const who = String(d.who || '').trim().slice(0, 30), sc = (d.s || []).map(Number);
    if (!validId || !who || sc.length !== VOTE_AXES || sc.some(x => !(Number.isInteger(x) && x >= 1 && x <= 5)))
      return json_({ ok: false, error: '이름과 점수를 모두 채워 주세요' });
    const sent = JSON.parse(store.getProperty('_s_' + d.id) || '{}');         // 담당자가 보낸, 아직 마감 전인 시안만
    if (sent.state !== 'picked') return json_({ ok: false, error: '평가가 마감된 시안이에요' });
    store.setProperty('_v_' + d.id + '_' + coachKey_(who), JSON.stringify({ who, s: sc, c: String(d.note || '').slice(0, 200), at: now }));
    return json_({ ok: true, at: now, votes: votes_(store.getProperties(), role, who) });
  }
  if (role === 'coach') return json_({ ok: false, error: '코치 비밀번호로는 평가만 할 수 있어요' });

  // 담당자: 시험 삼아 했거나 잘못 들어온 코치 평가 지우기
  if (d.action === 'unvote') {
    if (role !== 'page' || !validId || !/^[0-9a-f]{6,64}$/.test(String(d.k || ''))) return json_({ ok: false, error: 'unvote' });
    store.deleteProperty('_v_' + d.id + '_' + d.k);
    return json_({ ok: true, at: now, votes: votes_(store.getProperties(), role) });
  }

  // 맥 에이전트: 살아 있다는 신호와 지금 하는 일
  if (d.action === 'heartbeat') {
    if (role !== 'agent') return json_({ ok: false, error: 'key' });
    store.setProperty('_heartbeat', JSON.stringify({ at: now, msg: String(d.msg || '').slice(0, 300) }));
    prune_(store);
    return json_({ ok: true });
  }

  // 직접 만들기 1단계: 사진 한 장 올리기 → 임시 보관함 열쇠
  if (d.action === 'upload') {
    if (!validId || !d.data) return json_({ ok: false, error: 'upload' });
    const fid = d.id + '_' + Utilities.getUuid().slice(0, 8);
    putData_(fid, String(d.data));
    return json_({ ok: true, file: fid });
  }

  // 직접 만들기 2단계: 글·링크·정보 저장 + '시안 만들기' 기록
  if (d.action === 'manual') {
    if (!validId || !String(d.title || '').trim()) return json_({ ok: false, error: '제목을 적어 주세요' });
    const text = String(d.text || '');
    let textFile = '';
    if (text) { textFile = d.id + '_text'; putData_(textFile, Utilities.base64Encode(text, Utilities.Charset.UTF_8)); }
    const meta = {
      id: d.id, at: now, title: String(d.title).slice(0, 100), kind: String(d.kind || '기타').slice(0, 10),
      template: d.template === 'new' ? 'new' : 'person',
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

  // 선별 / PO 컨펌: picked(담김) / ok(컨펌) / reject(반려) / none(빼기)
  if (d.action === 'shortlist') {
    const ids = (Array.isArray(d.ids) ? d.ids : [d.id]).map(String).filter(x => /^[0-9a-f]{6,32}$/.test(x)).slice(0, 50);
    if (!ids.length || ['picked', 'ok', 'reject', 'none'].indexOf(d.state) < 0) return json_({ ok: false, error: 'shortlist' });
    const lock = LockService.getScriptLock();
    lock.waitLock(10000);
    try {
      ids.forEach(id => {
        if (d.state === 'none') store.deleteProperty('_s_' + id);
        else store.setProperty('_s_' + id, JSON.stringify({ state: d.state, at: now,
          note: String(d.note || '').slice(0, 500), who: String(d.who || '').slice(0, 30) }));
      });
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
      files: (d.files || []).map(String).slice(0, 10),   // 수정 요청에 첨부한 사진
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
    if (k.startsWith('_v_') && JSON.parse(props[k]).at < cutoff) { store.deleteProperty(k); return; }
    if (k.startsWith('_')) return;
    const hist = JSON.parse(props[k]);
    if (!hist.length || hist[hist.length - 1].at < cutoff) store.deleteProperty(k);
  });
}

