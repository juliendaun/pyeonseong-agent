"""인스타그램 바로 올리기 (Meta 공식 Instagram Graph API, 캐러셀).

연결 정보는 ~/.config/pyeonseong-agent/instagram.json 에만 둔다 (공개 저장소에 넣지 않음):
  {"token": "<시스템 사용자 액세스 토큰>", "ig_user_id": "<비워 두면 자동으로 찾음>"}

확인:  .venv/bin/python agent/instagram.py check   (토큰이 맞는지, 어느 계정에 올라가는지만 보여 줌)
"""
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

CFG = Path.home() / ".config/pyeonseong-agent/instagram.json"
API = "https://graph.facebook.com/v23.0"


class IGError(Exception):
    pass


def _cfg():
    if not CFG.exists():
        return None
    c = json.loads(CFG.read_text(encoding="utf-8") or "{}")
    return c if c.get("token", "").strip() else None


def configured():
    return _cfg() is not None


def _call(method, path, token, **params):
    params["access_token"] = token
    data = urllib.parse.urlencode(params).encode()
    if method == "GET":
        req = urllib.request.Request(f"{API}/{path}?{data.decode()}")
    else:
        req = urllib.request.Request(f"{API}/{path}", data=data, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try:
            err = json.loads(e.read().decode()).get("error", {})
            msg = err.get("error_user_msg") or err.get("message") or str(e)
        except Exception:
            msg = str(e)
        raise IGError(msg) from None


def account():
    """(ig_user_id, username). ig_user_id 가 비어 있으면 토큰에 연결된 페이지에서 찾아 저장한다."""
    c = _cfg()
    if not c:
        raise IGError("인스타그램 연결 전 (토큰 파일이 비어 있음)")
    tok, uid = c["token"].strip(), str(c.get("ig_user_id") or "").strip()
    if not uid:
        pages = _call("GET", "me/accounts", tok, fields="name,instagram_business_account").get("data", [])
        ids = [p["instagram_business_account"]["id"] for p in pages if p.get("instagram_business_account")]
        if not ids:
            raise IGError("토큰에 연결된 인스타그램 비즈니스 계정을 찾지 못함 (페이지 연결, 권한 확인 필요)")
        uid = ids[0]
        c["ig_user_id"] = uid
        CFG.write_text(json.dumps(c, ensure_ascii=False, indent=2), encoding="utf-8")
    name = _call("GET", uid, tok, fields="username").get("username", "")
    return uid, name


def _wait(cid, tok, what):
    for _ in range(30):
        s = _call("GET", cid, tok, fields="status_code").get("status_code")
        if s == "FINISHED":
            return
        if s in ("ERROR", "EXPIRED"):
            raise IGError(f"{what} 처리 실패 ({s})")
        time.sleep(3)
    raise IGError(f"{what} 처리 시간이 너무 오래 걸림")


def publish(image_urls, caption, comment=""):
    """캐러셀을 올리고 {"id", "permalink", "username", "comment_error"} 를 돌려준다."""
    if not 2 <= len(image_urls) <= 10:
        raise IGError(f"캐러셀은 2~10장만 올릴 수 있음 (지금 {len(image_urls)}장)")
    tok = _cfg()["token"].strip()
    uid, name = account()
    kids = []
    for i, u in enumerate(image_urls, 1):
        kids.append(_call("POST", f"{uid}/media", tok, image_url=u, is_carousel_item="true")["id"])
    for i, k in enumerate(kids, 1):
        _wait(k, tok, f"{i}번째 장")
    box = _call("POST", f"{uid}/media", tok, media_type="CAROUSEL", children=",".join(kids), caption=caption)["id"]
    _wait(box, tok, "캐러셀")
    mid = _call("POST", f"{uid}/media_publish", tok, creation_id=box)["id"]
    res = {"id": mid, "username": name, "permalink": "", "comment_error": ""}
    try:
        res["permalink"] = _call("GET", mid, tok, fields="permalink").get("permalink", "")
    except IGError:
        pass
    if comment.strip():
        try:
            _call("POST", f"{mid}/comments", tok, message=comment.strip())
        except IGError as e:
            res["comment_error"] = str(e)
    return res


if __name__ == "__main__":
    if sys.argv[1:] == ["check"]:
        try:
            uid, name = account()
            print(f"연결됨: @{name} (계정 번호 {uid})")
        except IGError as e:
            print("연결 안 됨:", e)
            sys.exit(1)
