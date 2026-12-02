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


def fetch(query, max_messages, skip_ids, image_root: Path):
    """새 메일을 [{id, subject, sender, received_at, text, images:[path]}] 로 반환."""
    svc = service()
    users = svc.users()
    refs, token = [], None
    while True:   # 검색 결과를 끝까지 (여러 쪽) 가져온다
        res = users.messages().list(userId="me", q=query, maxResults=100, pageToken=token).execute()
        refs += [r["id"] for r in res.get("messages", []) if r["id"] not in skip_ids]
        token = res.get("nextPageToken")
        if not token or len(refs) >= max_messages:
            break
    out = []
    for mid in reversed(refs[:max_messages]):      # 오래된 메일부터
        msg = users.messages().get(userId="me", id=mid, format="full").execute()
        headers = {h["name"].lower(): h["value"] for h in msg["payload"].get("headers", [])}
        plain, html, pdf_texts, images = [], [], [], []
        for part in _walk(msg["payload"]):
            mime = part.get("mimeType", "")
            body = part.get("body", {})
            fname = part.get("filename") or ""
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
                html.append(_html_to_text(data.decode("utf-8", "ignore")))
            elif mime == "application/pdf" or fname.lower().endswith(".pdf"):
                pdf_texts.append(f"[첨부 PDF: {fname}]\n" + _pdf_text(data))
            elif mime.startswith("image/"):
                p = image_root / mid / f"img_{len(images) + 1:02d}.jpg"
                if _save_image(data, p):
                    images.append(str(p))
        text = "\n".join(plain) if plain else "\n".join(html)
        text = re.sub(r"\n\s*\n+", "\n\n", text).strip()
        try:
            received = parsedate_to_datetime(headers.get("date", "")).isoformat()
        except Exception:
            received = None
        out.append({
            "id": mid,
            "subject": headers.get("subject", ""),
            "sender": headers.get("from", ""),
            "received_at": received,
            "text": (text + "\n\n" + "\n\n".join(pdf_texts)).strip()[:30000],
            "images": images,
        })
    return out
