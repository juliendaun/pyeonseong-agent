"""LIFEPLUS '화제인물·화제작' 카드뉴스 렌더러.

content.json(제목·본문·이미지)을 받아 1080x1350 JPG 캐러셀을 만든다.
레이아웃 수치는 원본 PSD(화제인물_화제작 vol.36)에서 측정한 값.

사용: python render_cards.py content.json out_dir/
"""
import colorsys
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "template" / "assets"
W, H = 1080, 1350
FONT_DIRS = [Path.home() / "Library/Fonts", Path("/Library/Fonts"), ROOT / "template" / "fonts"]

# ── PSD에서 측정한 레이아웃 ─────────────────────────────────────
L = {
    "cover_title": dict(font="Bold", size=110, leading=123, track=-0.025, y=854, width=880, color=(255, 255, 255)),
    "cover_sub": dict(font="SemiBold", size=44, track=-0.04, y=1124, color=(255, 255, 255)),
    "cover_logo_y": 1221,
    "photo_h": 775,                      # 본문 장 상단 사진 영역 높이
    "heading": dict(font="Bold", size=43, track=-0.01, x=45, y=820),
    "body": dict(font="Light", size=42, leading=62, track=-0.01, x=45, y=911, width=990),
    "credit": dict(font="Light", size=20, right=1028, y=1296),
    "info_box": dict(x=757, y=68, w=250, pad_x=21, pad_top=24, pad_bottom=29,
                     size=27, leading=36, gap=23, color=(13, 13, 13)),
    "badge": dict(x=60, y=60, h=74, size=30, track=-0.017, pad_l=50, pad_r=33),
    "info_page": dict(photo_h=520, heading_y=580, rows_y=676, value_x=250,
                      label_size=27, value_size=34, leading=48, gap=30),
    "curator": dict(photo=(59, 325, 327, 592), label_box=(401, 262, 601, 327), label_size=32,
                    name_x=408, name_y=347, name_size=58, bio_x=407, bio_y=439, bio_size=33, bio_leading=46,
                    notice_x=62, notice_y=1037, notice_size=24, notice_leading=38, rule_y=1162),
}

_font_cache = {}


def font(weight, size):
    key = (weight, size)
    if key not in _font_cache:
        for d in FONT_DIRS:
            f = d / f"Pretendard-{weight}.otf"
            if f.exists():
                _font_cache[key] = ImageFont.truetype(str(f), size)
                break
        else:
            raise FileNotFoundError(f"Pretendard-{weight}.otf 폰트를 찾을 수 없습니다")
    return _font_cache[key]


# ── 텍스트 도구 (자간 적용 + 어절 단위 줄바꿈 + 글리프 대체) ──────────
# Pretendard에 없는 ⓒ, 前 등을 채울 대체 폰트 (맥 / GitHub Actions 우분투)
FALLBACK = next((p for p in ["/System/Library/Fonts/AppleSDGothicNeo.ttc",
                             "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"]
                 if Path(p).exists()), None)
_has = {}


def _glyph(c, f):
    im = Image.new("L", (64, 64))
    ImageDraw.Draw(im).text((0, 0), c, font=font_at(f, 40), fill=255)
    return im.tobytes()


def font_at(f, size):
    return ImageFont.truetype(f.path, size)


def pick(c, f):
    """Pretendard에 글자가 없으면 대체 폰트를 돌려준다."""
    key = (c, f.path)
    if key not in _has:
        _has[key] = c.isspace() or _glyph(c, f) != _glyph("￿", f)
    if _has[key] or FALLBACK is None:
        return f
    fk = ("fallback", f.size)
    if fk not in _font_cache:
        _font_cache[fk] = ImageFont.truetype(FALLBACK, f.size)
    return _font_cache[fk]


def text_width(s, f, track):
    if not s:
        return 0
    return sum(pick(c, f).getlength(c) for c in s) + track * f.size * (len(s) - 1)


def draw_tracked(d, xy, s, f, track, fill):
    x, y = xy
    for c in s:
        g = pick(c, f)
        d.text((x, y), c, font=g, fill=fill)
        x += g.getlength(c) + track * f.size


def wrap(s, f, track, width):
    lines = []
    for para in s.split("\n"):
        cur = ""
        for word in para.split(" "):
            cand = f"{cur} {word}" if cur else word
            if text_width(cand, f, track) <= width:
                cur = cand
            else:
                if cur:
                    lines.append(cur)
                cur = word
        lines.append(cur)
    return lines


def draw_block(d, s, spec, fill, align="left", x=None):
    f = font(spec["font"], spec["size"])
    lines = wrap(s, f, spec["track"], spec.get("width", W))
    lead = spec.get("leading", round(spec["size"] * 1.25))
    y = spec["y"]
    for ln in lines:
        w = text_width(ln, f, spec["track"])
        lx = (W - w) / 2 if align == "center" else (x if x is not None else spec["x"])
        draw_tracked(d, (lx, y), ln, f, spec["track"], fill)
        y += lead
    return lines


def credit_text(c):
    """모든 장 오른쪽 아래: '자료 · 이미지 제공: ㈜마노엔터테인먼트' (샘플 기준)."""
    who = c["credit"].replace("©", "").strip()
    return who if who.startswith("자료") else f"자료 · 이미지 제공: {who}"


def credit(d, s, fill):
    c = L["credit"]
    f = font(c["font"], c["size"])
    draw_tracked(d, (c["right"] - text_width(s, f, 0), c["y"]), s, f, 0, fill)


# ── 이미지 배치 (cover-fit + 초점 + 확대) ──────────────────────────
def place(canvas, spec, region):
    """spec: {file, focus:[fx,fy], zoom}  region: (x0,y0,x1,y1)"""
    x0, y0, x1, y1 = region
    rw, rh = x1 - x0, y1 - y0
    im = Image.open(ROOT / spec["file"]).convert("RGB")
    s = max(rw / im.width, rh / im.height) * spec.get("zoom", 1.0)
    im = im.resize((round(im.width * s), round(im.height * s)), Image.LANCZOS)
    fx, fy = spec.get("focus", [0.5, 0.5])
    ox = round((im.width - rw) * fx)
    oy = round((im.height - rh) * fy)
    canvas.paste(im.crop((ox, oy, ox + rw, oy + rh)), (x0, y0))


def overlay(canvas, name):
    canvas.alpha_composite(Image.open(ASSETS / name).convert("RGBA"))


def paper():
    return Image.open(ASSETS / "paper_texture.jpg").convert("RGBA").resize((W, H))


# ── 장 유형별 렌더 ────────────────────────────────────────────
def render_cover(c):
    cv = Image.new("RGBA", (W, H))
    place(cv, c["cover_image"], (0, 0, W, H))
    overlay(cv, "overlay_cover.png")
    d = ImageDraw.Draw(cv)
    draw_block(d, split_title(c["cover_title"]), L["cover_title"], L["cover_title"]["color"], align="center")
    sub = dict(L["cover_sub"], width=W)
    line = f"{c['cover_sub']} 《{c['work_title']}》" if c.get("cover_sub") else f"《{c['work_title']}》"
    draw_block(d, line, sub, sub["color"], align="center")
    logo = Image.open(ASSETS / "lifeplus_tv_logo.png").convert("RGBA")
    cv.alpha_composite(logo, ((W - logo.width) // 2, L["cover_logo_y"]))
    credit(d, credit_text(c), (165, 165, 165))
    if c.get("badge"):
        badge(cv, c["badge"])
    return cv


def split_title(t):
    """커버 제목은 쉼표에서 줄을 나눈다 (샘플: '멈춰 선 여행, / 시작된 마음'). 한 줄에 안 들어가면 그대로."""
    spec = L["cover_title"]
    f = font(spec["font"], spec["size"])
    if "\n" in t or ", " not in t:
        return t
    a, b = t.split(", ", 1)
    if text_width(a + ",", f, spec["track"]) <= spec["width"] and text_width(b, f, spec["track"]) <= spec["width"]:
        return a + ",\n" + b
    return t


def badge(cv, text):
    """커버 좌상단 배지: 반투명 블러 알약 + 빨간 점 + 흰 글씨 (캐러셀 스킬 4장)."""
    b = L["badge"]
    f = font("Bold", b["size"])
    w = round(b["pad_l"] + text_width(text, f, b["track"]) + b["pad_r"])
    x0, y0, x1, y1 = b["x"], b["y"], b["x"] + w, b["y"] + b["h"]
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).rounded_rectangle((x0, y0, x1, y1), radius=b["h"] // 2, fill=255)
    blurred = cv.filter(ImageFilter.GaussianBlur(6))
    cv.paste(blurred, (0, 0), mask)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    ld.rounded_rectangle((x0, y0, x1, y1), radius=b["h"] // 2, fill=(30, 30, 30, 97),
                         outline=(255, 255, 255, 191), width=2)
    cy = (y0 + y1) / 2
    ld.ellipse((x0 + 21, cy - 6.5, x0 + 34, cy + 6.5), fill=(255, 59, 48, 255))
    cv.alpha_composite(layer)
    d = ImageDraw.Draw(cv)
    asc, desc = f.getmetrics()
    draw_tracked(d, (x0 + b["pad_l"], cy - (asc + desc) / 2 + 1), text, f, b["track"], (255, 255, 255))


def tone(spec, L_=.13, smax=.45):
    """사진 하단 절반에서 딥 컬러를 뽑는다 (캐러셀 스킬 6장의 코드)."""
    im = Image.open(ROOT / spec["file"]).convert("RGB")
    w, h = im.size
    c = im.crop((0, h // 2, w, h)).resize((60, 40))
    q = c.quantize(5)
    pal = q.getpalette()
    rgb = lambda i: [x / 255 for x in pal[i * 3:i * 3 + 3]]
    best = max(q.getcolors(), key=lambda nc: nc[0] * (0.3 + colorsys.rgb_to_hls(*rgb(nc[1]))[2]))
    hh, _, ss = colorsys.rgb_to_hls(*rgb(best[1]))
    r, g, b_ = colorsys.hls_to_rgb(hh, L_, min(max(ss, .25), smax))
    return int(r * 255), int(g * 255), int(b_ * 255)


def dark_gradient(cv, color):
    """아래로 어두워지는 그라디언트: 45% 투명 → 62% 75% → 100% 90%."""
    grad = Image.new("RGBA", (1, H))
    for y in range(H):
        t = y / H
        if t < .45:
            a = 0
        elif t < .62:
            a = .75 * (t - .45) / .17
        else:
            a = .75 + .15 * (t - .62) / .38
        grad.putpixel((0, y), color + (round(a * 255),))
    cv.alpha_composite(grad.resize((W, H)))


DARK_PHOTO_H = 780          # 어두운 장: 사진이 차지하는 높이 (아래 260px 동안 검정으로 녹아든다)


def fade_to_black(cv, y0, y1):
    grad = Image.new("RGBA", (1, H))
    for y in range(H):
        a = 0 if y < y0 else 1 if y >= y1 else ((y - y0) / (y1 - y0)) ** 1.3
        grad.putpixel((0, y), (0, 0, 0, round(a * 255)))
    cv.alpha_composite(grad.resize((W, H)))


def render_collage(page):
    """사진 두 장을 겹쳐 놓는 어두운 장 (샘플 3번): 오른쪽 위 1장 + 왼쪽 아래 1장."""
    cv = Image.new("RGBA", (W, H), (0, 0, 0, 255))
    bg = Image.new("RGBA", (1, H))
    for y in range(H):                     # 위는 아주 짙은 회색, 아래는 검정
        v = round(22 * (1 - y / H))
        bg.putpixel((0, y), (v, v - 2 if v > 2 else 0, v - 4 if v > 4 else 0, 255))
    cv.alpha_composite(bg.resize((W, H)))
    place(cv, page["image2"], (518, 0, W, 466))
    x0, y0, x1, y1 = 45, 340, 653, 778
    place(cv, page["image"], (x0, y0, x1, y1))
    ImageDraw.Draw(cv).rectangle((x0, y0, x1 - 1, y1 - 1), outline=(70, 70, 70), width=1)
    return cv


def render_page(c, page):
    style = page.get("style", "paper")
    if style == "collage" and page.get("image2"):
        cv = render_collage(page)
        fg = (255, 255, 255)
    elif style == "dark":
        cv = Image.new("RGBA", (W, H), (0, 0, 0, 255))
        place(cv, page["image"], (0, 0, W, DARK_PHOTO_H))
        fade_to_black(cv, DARK_PHOTO_H - 300, DARK_PHOTO_H - 40)
        fg = (255, 255, 255)
    else:
        cv = paper()
        place(cv, page["image"], (0, 0, W, L["photo_h"]))
        fg = (5, 5, 5)
    d = ImageDraw.Draw(cv)
    draw_block(d, page["heading"], L["heading"], fg)
    draw_block(d, page["body"], L["body"], fg)
    credit(d, credit_text(c), (150, 150, 150) if fg[0] > 128 else (120, 120, 120))
    return cv


def render_info_page(c, ip):
    """마지막 정보 장 (큐레이터가 없을 때): 사진 + 일정·장소·감독/출연·러닝타임·배급 표."""
    k = L["info_page"]
    cv = paper()
    place(cv, ip["image"], (0, 0, W, k["photo_h"]))
    d = ImageDraw.Draw(cv)
    draw_block(d, ip["heading"], dict(L["heading"], y=k["heading_y"]), (5, 5, 5))
    fl, fv = font("Bold", k["label_size"]), font("Regular", k["value_size"])
    y = k["rows_y"]
    vw = W - k["value_x"] - 54
    for i, row in enumerate(ip["rows"]):
        lines = wrap(row["value"], fv, -0.01, vw)
        if i:
            d.line((46, y - k["gap"] / 2, W - 54, y - k["gap"] / 2), fill=(205, 202, 198), width=1)
        draw_tracked(d, (46, y + 4), row["label"], fl, -0.01, (110, 110, 108))
        for ln in lines:
            draw_tracked(d, (k["value_x"], y), ln, fv, -0.01, (5, 5, 5))
            y += k["leading"]
        y += k["gap"]
        if y > 1240:
            break
    credit(d, c["credit"].replace("© ", "©"), (101, 101, 101))
    return cv


def info_box(cv, info):
    b = L["info_box"]
    fb, fr = font("Bold", b["size"]), font("Regular", b["size"])
    inner = b["w"] - 2 * b["pad_x"]
    rows = []  # (font, text) / None=간격
    for i, (label, value) in enumerate(info):
        if i:
            rows.append(None)
        rows.append((fb, label))
        items = value.split(", ")             # 이름은 쉼표마다 줄을 바꾼다
        for j, item in enumerate(items):
            item += "," if j < len(items) - 1 else ""
            for ln in wrap(item, fr, 0, inner):
                rows.append((fr, ln))
    h = b["pad_top"] + b["pad_bottom"] + sum(b["gap"] if r is None else b["leading"] for r in rows)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(layer).rectangle((b["x"], b["y"], b["x"] + b["w"], b["y"] + h),
                                    fill=(255, 255, 255, 235), outline=(226, 226, 223, 255), width=1)
    cv.alpha_composite(layer)
    d = ImageDraw.Draw(cv)
    y = b["y"] + b["pad_top"]
    for r in rows:
        if r is None:
            y += b["gap"]
            continue
        draw_tracked(d, (b["x"] + b["pad_x"], y), r[1], r[0], 0, b["color"])
        y += b["leading"]


def render_curator(cur):
    k = L["curator"]
    cv = paper()
    # 원형 사진
    x0, y0, x1, y1 = k["photo"]
    ph = Image.new("RGBA", (W, H))
    place(ph, cur["photo"], (x0, y0, x1, y1))
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).ellipse((x0, y0, x1, y1), fill=255)
    cv.paste(ph, (0, 0), mask)
    d = ImageDraw.Draw(cv)
    # Curated by 라벨
    lf = font("Bold", k["label_size"])
    lx0, ly0, lx1, ly1 = k["label_box"]
    lw = lf.getlength("Curated by") + 36
    d.rectangle((lx0, ly0, lx0 + lw, ly1), fill=(0, 0, 0))
    d.text((lx0 + 18, ly0 + 14), "Curated by", font=lf, fill=(255, 255, 255))
    draw_tracked(d, (k["name_x"], k["name_y"]), cur["name"], font("Bold", k["name_size"]), -0.01, (0, 0, 0))
    bf = font("SemiBold", k["bio_size"])
    y = k["bio_y"]
    for ln in cur["bio"].split("\n"):
        draw_tracked(d, (k["bio_x"], y), ln, bf, -0.005, (0, 0, 0))
        y += k["bio_leading"] if ln.strip() else 32
    nf = font("Medium", k["notice_size"])
    y = k["notice_y"]
    for ln in cur["notice"].split("\n"):
        draw_tracked(d, (k["notice_x"], y), ln, nf, -0.01, (113, 113, 113))
        y += k["notice_leading"]
    d.line((40, k["rule_y"], W - 40, k["rule_y"]), fill=(150, 150, 150), width=1)
    return cv


def render(content_path, out_dir):
    c = json.loads(Path(content_path).read_text(encoding="utf-8"))
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    slides = [render_cover(c)]
    for page in c["pages"]:                # 커버 1장 + 내지 4~6장 (샘플 기준, 정보 장 없음)
        slides.append(render_page(c, page))
    if c.get("curator"):            # 큐레이터가 있으면 Curated by 장
        slides.append(render_curator(c["curator"]))
    elif c.get("info_page"):        # 없으면 정보 장 (HOT & NEW)
        slides.append(render_info_page(c, c["info_page"]))
    paths = []
    for i, s in enumerate(slides, 1):
        p = out / f"slide_{i:02d}.jpg"
        s.convert("RGB").save(p, quality=92)
        paths.append(p)
    return paths


if __name__ == "__main__":
    for p in render(sys.argv[1], sys.argv[2]):
        print(p)
