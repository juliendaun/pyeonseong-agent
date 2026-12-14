"""페이지 버튼 기록 (Apps Script 웹 앱) 읽기와 맥 에이전트 상태 알림.

연결 정보는 ~/.config/pyeonseong-agent/decisions.json 에만 둔다 (공개 저장소에 넣지 않음):
  {"url": "https://script.google.com/macros/s/.../exec", "token": "<AGENT_TOKEN>"}
"""
import json
import urllib.parse
import urllib.request
from pathlib import Path

CFG = Path.home() / ".config/pyeonseong-agent/decisions.json"


def _cfg():
    if not CFG.exists():
        return None
    c = json.loads(CFG.read_text(encoding="utf-8"))
    return c if c.get("url") and c.get("token") else None


def configured():
    return _cfg() is not None


def fetch_all():
    """(버튼 기록 {id: [{at, action, note, link, who}, ...]}, 직접 만들기 자료 {id: meta}). 연결 전이면 빈 dict 둘."""
    c = _cfg()
    if not c:
        return {}, {}
    url = c["url"] + "?" + urllib.parse.urlencode({"key": c["token"]})
    with urllib.request.urlopen(url, timeout=30) as r:
        res = json.loads(r.read().decode())
    if not res.get("ok"):
        raise RuntimeError(f"버튼 기록을 읽지 못함: {res.get('error')}")
    return res["decisions"], res.get("manual", {})


def fetch():
    return fetch_all()[0]


def file(file_id):
    """직접 만들기로 올린 파일(사진·글) 내용 bytes."""
    import base64
    c = _cfg()
    url = c["url"] + "?" + urllib.parse.urlencode({"key": c["token"], "file": file_id})
    with urllib.request.urlopen(url, timeout=120) as r:
        res = json.loads(r.read().decode())
    if not res.get("ok"):
        raise RuntimeError(f"파일을 받지 못함: {res.get('error')}")
    return base64.b64decode(res["data"])


def open_to_coaches(ids):
    """완성된 시안(ids)을 코치 화면에 연다: 선별 기록이 없으면 'picked' 로 만든다. 이미 있는 기록(선정 등)은 건드리지 않는다.
    12/14 이전 방식으로 선정한 것(ok)은 새 표시(picked + [선정])로 옮겨, 선정한 뒤에도 평가를 받을 수 있게 한다. 연 개수를 돌려준다."""
    c = _cfg()
    if not c or not ids:
        return 0
    with urllib.request.urlopen(c["url"] + "?" + urllib.parse.urlencode({"key": c["token"]}), timeout=30) as r:
        res = json.loads(r.read().decode())
    if not res.get("ok"):
        return 0
    sl = res.get("shortlist", {})
    new = [i for i in ids if i not in sl]
    old = [i for i in ids if sl.get(i, {}).get("state") == "ok"]
    for group, note in ((new, ""), (old, "[선정]")):
        if not group:
            continue
        body = json.dumps({"key": c["token"], "action": "shortlist", "ids": group[:50], "state": "picked", "note": note}).encode()
        req = urllib.request.Request(c["url"], data=body, headers={"Content-Type": "text/plain;charset=utf-8"})
        with urllib.request.urlopen(req, timeout=30) as r:
            out = json.loads(r.read().decode())
        if not out.get("ok"):
            raise RuntimeError(f"코치 화면에 열지 못함: {out.get('error')}")
    return len(new)


def heartbeat(msg):
    """페이지에 '에이전트 작동 중'과 지금 하는 일을 알린다. 실패해도 무시."""
    c = _cfg()
    if not c:
        return
    body = json.dumps({"key": c["token"], "action": "heartbeat", "msg": msg}).encode()
    req = urllib.request.Request(c["url"], data=body, headers={"Content-Type": "text/plain;charset=utf-8"})
    try:
        urllib.request.urlopen(req, timeout=20).read()
    except Exception:
        pass
