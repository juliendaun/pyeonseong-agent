"""팀 Gmail에서 보도자료 메일을 읽어 온다 (읽기 전용 권한).

필요한 환경변수 (GitHub Secrets):
  GMAIL_CLIENT_ID, GMAIL_CLIENT_SECRET, GMAIL_REFRESH_TOKEN
리프레시 토큰은 agent/get_gmail_token.py 를 로컬에서 한 번 실행해 발급받는다.
"""
import base64
import io
import os
import re
from email.utils import parsedate_to_datetime
from html import unescape
from pathlib import Path

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from PIL import Image

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
MIN_IMAGE_SIDE = 600          # 이보다 작은 이미지(로고·서명 등)는 버림
MAX_IMAGE_SIDE = 1800         # 저장 시 긴 변 기준 축소


def service():
    creds = Credentials(
        token=None,
        refresh_token=os.environ["GMAIL_REFRESH_TOKEN"],
        client_id=os.environ["GMAIL_CLIENT_ID"],
        client_secret=os.environ["GMAIL_CLIENT_SECRET"],
        token_uri="https://oauth2.googleapis.com/token",
        scopes=SCOPES,
    )
    return build("gmail", "v1", credentials=creds, cache_discovery=False)


def _b64(data):
    return base64.urlsafe_b64decode(data.encode())


def _html_to_text(html):
    html = re.sub(r"(?is)<(script|style).*?</\1>", " ", html)
    html = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>", "\n", html)
    return unescape(re.sub(r"<[^>]+>", " ", html))


def _walk(part):
    yield part
    for p in part.get("parts", []) or []:
        yield from _walk(p)


def _pdf_text(data, max_pages=10):
    try:
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(data))
        return "\n".join((pg.extract_text() or "") for pg in reader.pages[:max_pages])
    except Exception as e:  # 손상된 PDF 등은 건너뜀
        return f"[PDF 읽기 실패: {e}]"


def _save_image(data, out_path):
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception:
        return False
    if min(im.size) < MIN_IMAGE_SIDE:
        return False
    im = im.convert("RGB")
    im.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    im.save(out_path, quality=86)
    return True


LINK_SKIP = re.compile(r"(?i)unsubscribe|수신거부|수신\s*거부|mailto:|tel:|instagram\.com|facebook\.com|twitter\.com|//(www\.)?x\.com/|"
                       r"youtube\.com|youtu\.be|tiktok\.com|kakao|naver\.me|play\.google|apps\.apple|"
                       r"list-manage\.com/(track|unsub)|/track/open|/open\.php|pixel|beacon|google\.com/maps")


def _html_refs(html):
    """메일 HTML 에서 본문 이미지 주소와 링크(사진 다운로드·기사 페이지)를 뽑는다."""
    imgs, links, seen = [], [], set()
    for m in re.finditer(r"(?is)<img[^>]+?src\s*=\s*[\"']([^\"']+)[\"']", html):
        u = unescape(m.group(1)).strip()
        if u.startswith("http") and u not in seen and not LINK_SKIP.search(u):
            seen.add(u)
            imgs.append(u)
    for m in re.finditer(r"(?is)<a[^>]+?href\s*=\s*[\"']([^\"']+)[\"'][^>]*>(.*?)</a>", html):
        u = unescape(m.group(1)).strip()
        if u.startswith("http") and u not in seen and not LINK_SKIP.search(u):
            seen.add(u)
            links.append({"url": u, "text": re.sub(r"\s+", " ", _html_to_text(m.group(2))).strip()[:80]})
    for u in re.findall(r"https?://[^\s<>\"')\]]+", re.sub(r"(?is)<[^>]+>", " ", html)):   # 글로만 적힌 주소
        u = unescape(u).rstrip(".,")
        if u not in seen and not LINK_SKIP.search(u):
            seen.add(u)
            links.append({"url": u, "text": ""})
    return imgs[:40], links[:40]


def _parse(users, mid, image_root, download=True):
    msg = users.messages().get(userId="me", id=mid, format="full").execute()
    headers = {h["name"].lower(): h["value"] for h in msg["payload"].get("headers", [])}
    plain, html, raw_html, pdf_texts, images = [], [], [], [], []
    for part in _walk(msg["payload"]):
        mime = part.get("mimeType", "")
        body = part.get("body", {})
        fname = part.get("filename") or ""
        if not download and mime != "text/html":
            continue
        data = None
        if body.get("data"):
            data = _b64(body["data"])
        elif body.get("attachmentId"):
            att = users.messages().attachments().get(
                userId="me", messageId=mid, id=body["attachmentId"]).execute()
            data = _b64(att["data"])
        if data is None:
            continue
        if mime == "text/plain" and not fname:
            plain.append(data.decode("utf-8", "ignore"))
        elif mime == "text/html" and not fname:
            h = data.decode("utf-8", "ignore")
            raw_html.append(h)
            html.append(_html_to_text(h))
        elif mime == "application/pdf" or fname.lower().endswith(".pdf"):
            pdf_texts.append(f"[첨부 PDF: {fname}]\n" + _pdf_text(data))
        elif mime.startswith("image/"):
            p = image_root / mid / f"img_{len(images) + 1:02d}.jpg"
            if _save_image(data, p):
                images.append(str(p))
    image_urls, links = _html_refs("\n".join(raw_html))
    if not download:
        return {"image_urls": image_urls, "links": links}
    text = "\n".join(plain) if plain else "\n".join(html)
    text = re.sub(r"\n\s*\n+", "\n\n", text).strip()
    try:
        received = parsedate_to_datetime(headers.get("date", "")).isoformat()
    except Exception:
        received = None
    return {
        "id": mid,
        "subject": headers.get("subject", ""),
        "sender": headers.get("from", ""),
        "received_at": received,
        "text": (text + "\n\n" + "\n\n".join(pdf_texts)).strip()[:30000],
        "images": images,
        "image_urls": image_urls,     # 본문에 들어 있는 이미지 (카드 만들 때 내려받음)
        "links": links,               # 사진 다운로드·기사 페이지 링크
    }


def refs_only(mid):
    """이미 받은 메일의 본문 이미지 주소·링크만 다시 읽는다 (예전 수집분 보충용)."""
    return _parse(service().users(), mid, None, download=False)


def fetch(query, max_messages, skip_ids, image_root: Path):
    """새 메일을 [{id, subject, sender, received_at, text, images:[path], image_urls, links}] 로 반환."""
    svc = service()
    users = svc.users()
    refs, token = [], None
    while True:   # 검색 결과를 끝까지 (여러 쪽) 가져온다
        res = users.messages().list(userId="me", q=query, maxResults=100, pageToken=token).execute()
        refs += [r["id"] for r in res.get("messages", []) if r["id"] not in skip_ids]
        token = res.get("nextPageToken")
        if not token or len(refs) >= max_messages:
            break
    return [_parse(users, mid, image_root) for mid in reversed(refs[:max_messages])]      # 오래된 메일부터
