"""메일 본문의 이미지 주소와 링크에서 카드용 사진·글을 모은다 (맥에서, 카드 만들 때).

- 본문에 들어 있는 이미지(<img>)를 내려받는다.
- 링크가 사진 파일·구글 드라이브·드롭박스면 사진으로 내려받는다.
- 링크가 기사·보도자료 페이지면 대표 이미지(og:image)와 본문 사진, 글을 가져온다.
가로·세로 중 짧은 변이 600px 미만(로고·아이콘·추적 픽셀)은 버린다.
"""
import hashlib
import io
import re
import urllib.parse
import urllib.request
from html import unescape
from pathlib import Path

from PIL import Image, ImageStat

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36"
MIN_SIDE = 600
MAX_SIDE = 1800
MAX_BYTES = 25 * 1024 * 1024
IMG_EXT = re.compile(r"(?i)\.(jpe?g|png|webp|gif|bmp|tiff?)(\?|$)")


def _get(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        ctype = r.headers.get("Content-Type", "")
        data = r.read(MAX_BYTES)
        return data, ctype, r.geturl()


def _direct(url):
    """공유 링크를 바로 내려받는 주소로 바꾼다."""
    m = re.search(r"drive\.google\.com/(?:file/d/|open\?id=|uc\?(?:export=\w+&)?id=)([\w-]+)", url)
    if m:
        return f"https://drive.google.com/uc?export=download&id={m.group(1)}"
    if "dropbox.com" in url:
        return re.sub(r"([?&])dl=0", r"\1dl=1", url) if "dl=0" in url else url + ("&" if "?" in url else "?") + "dl=1"
    return url


def _save(data, out_dir, n, seen):
    h = hashlib.md5(data).hexdigest()
    if h in seen:
        return None
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception:
        return None
    if min(im.size) < MIN_SIDE:
        return None
    im = im.convert("RGB")
    if max(ImageStat.Stat(im.resize((64, 64))).stddev) < 10:     # 한 가지 색뿐인 빈 이미지
        return None
    seen.add(h)
    im.thumbnail((MAX_SIDE, MAX_SIDE))
    p = out_dir / f"web_{n:02d}.jpg"
    p.parent.mkdir(parents=True, exist_ok=True)
    im.save(p, quality=88)
    return p


def _page(html, base):
    """기사 페이지 → (사진 주소들, 본문 글)."""
    imgs = []
    for m in re.finditer(r'(?is)<meta[^>]+(?:property|name)=["\'](?:og:image|twitter:image)["\'][^>]+content=["\']([^"\']+)', html):
        imgs.append(m.group(1))
    for m in re.finditer(r'(?is)<img[^>]+?(?:data-src|src)\s*=\s*["\']([^"\']+)["\']', html):
        imgs.append(m.group(1))
    imgs = [urllib.parse.urljoin(base, unescape(u)) for u in imgs if not u.startswith("data:")]
    body = re.sub(r"(?is)<(script|style|nav|header|footer|aside).*?</\1>", " ", html)
    m = re.search(r"(?is)<article.*?</article>", body)
    body = m.group(0) if m else body
    body = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>", "\n", body)
    text = unescape(re.sub(r"<[^>]+>", " ", body))
    text = re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n", text)).strip()
    return imgs, text


def collect(mail, out_dir, have=0, want=12, log=print):
    """mail 의 image_urls·links 에서 사진을 내려받아 경로 목록과 링크 글(참고 자료)을 돌려준다."""
    out_dir = Path(out_dir)
    for old in out_dir.glob("web_*.jpg"):
        old.unlink()
    paths, texts, seen, tried = [], [], set(), set()
    budget = max(0, want - have)

    def grab(url):
        if len(paths) >= budget or url in tried:
            return
        tried.add(url)
        try:
            data, ctype, _ = _get(_direct(url))
        except Exception:
            return
        if ctype.startswith("image/") or IMG_EXT.search(url):
            p = _save(data, out_dir, len(paths) + 1, seen)
            if p:
                paths.append(p)

    for u in mail.get("image_urls", []):                       # 1) 본문에 들어 있는 이미지
        grab(u)
    for ln in mail.get("links", [])[:15]:                       # 2) 링크
        if len(paths) >= budget:
            break
        url = ln["url"]
        if IMG_EXT.search(url) or "drive.google.com" in url or "dropbox.com" in url:
            grab(url)
            continue
        try:
            data, ctype, final = _get(url, timeout=15)
        except Exception:
            continue
        if ctype.startswith("image/"):
            p = _save(data, out_dir, len(paths) + 1, seen)
            if p:
                paths.append(p)
            continue
        if "html" not in ctype:
            continue
        html = data.decode("utf-8", "ignore")
        imgs, text = _page(html, final)
        if len(text) > 300:
            texts.append(f"[링크 글: {ln.get('text') or final}]\n{text[:4000]}")
        for u in imgs[:20]:
            grab(u)
    if paths or texts:
        log(f"  링크에서 사진 {len(paths)}장, 글 {len(texts)}건 가져옴")
    return [str(p) for p in paths], "\n\n".join(texts[:3])
