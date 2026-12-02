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


def fetch():
    """{id: [{at, action, note, link, who}, ...]} (오래된 것부터). 연결 전이면 빈 dict."""
    c = _cfg()
    if not c:
        return {}
    url = c["url"] + "?" + urllib.parse.urlencode({"key": c["token"]})
    with urllib.request.urlopen(url, timeout=30) as r:
        res = json.loads(r.read().decode())
    if not res.get("ok"):
        raise RuntimeError(f"버튼 기록을 읽지 못함: {res.get('error')}")
    return res["decisions"]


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
