"""LIFEPLUS TV 인스타그램 캐러셀 렌더러 (1080x1350 JPG).

템플릿 두 가지 (12/3 담당자 샘플을 픽셀 단위로 잰 값, 원본은 template/reference/new, person):
커버는 두 템플릿 모두 이전 버전 레이아웃(배지 + 큰 제목 + 부제 + 가로형 로고), 로고는 모두 가로형.
- new    신작 소개: 커버(이번 주 뭐 볼지 N선) + 작품마다 1장(사진 위 제목·정보·줄거리) + 팔로우 장
- person 화제작·화제인물: 커버(<작품> + 큰 제목) + 내지(위 사진 + 아래 종이 바탕 소제목·본문) + Curated by 장

사용: python render_cards.py content.json out_dir/
"""
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "template" / "assets"
W, H = 1080, 1350
FONT_DIRS = [Path.home() / "Library/Fonts", Path("/Library/Fonts"), ROOT / "template" / "fonts"]
WHITE, INK = (255, 255, 255), (20, 20, 20)

# 글자 위치는 '한글 글자 윗선(top)' 기준. size 는 Pretendard 크기.
S = {
    # 커버 (두 템플릿 공통, 이전 버전 레이아웃: PSD 화제인물_화제작 vol.36 기준, y 는 그리는 기준점)
    # 12/15 커버 가이드 (담당자 기준 이미지 실측, 1080×1350): 서브 윗선 806 · 제목 윗선 901/1020 · 로고 윗선 1197 너비 238
    # 12/18 헤드카피 96 → 104 (담당자 요청). 제목 아래 끝과 로고 사이 여백은 그대로 (마지막 줄 윗선 1012)
    # 12/15 커버 순서: 서브카피(위) → 큰 제목 → 로고. last_top = 제목 마지막 줄 글자 윗선, gap = 서브 윗선과 제목 첫 줄 윗선 사이
    "cover_title": dict(font="Bold", size=104, track=-0.03, last_top=1012, leading=126, width=900),
    "cover_sub": dict(font="Medium", size=43, track=-0.04, gap=95, width=1000),
    "cover_logo_y": 1197,
    "cover_credit": dict(font="Regular", size=20, right=1040, y=1296),
    "badge": dict(x=60, y=60, h=74, size=30, track=-0.017, pad_l=50, pad_r=33),
    # 가로형 로고 LIFEPLUS TV (원본 210x25)
    "logo_w": 238,
    "inner_logo": dict(x=50, y=56, width=190),
    # 신작 내지
    "new_credit": dict(font="Regular", size=20, right=1040, top=50),
    "new_title": dict(font="Bold", size=70, track=-0.035, top=835, width=1000, min_size=52),
    "new_meta": dict(size=29, top=924),
    "new_people": dict(size=25, top=989, width=1000, gap=44),
    "new_body": dict(font="Regular", size=31, track=-0.03, top=1115, leading=58.5, width=1024, max_lines=3),
    "new_platform_bottom": 796,
    "split_y": 578,
    # 팔로우 장
    "follow_lines": dict(font="Bold", size=43, track=-0.01, top=546, leading=74),
    "follow_pill": (291, 769),
    "follow_logo_y": 1221,
    # 화제작·화제인물 내지
    "photo_h": 636,
    "heading": dict(font="Bold", size=39, track=-0.02, x=46, top=688, width=990),
    "body": dict(font="Regular", size=39, track=-0.012, x=46, top=779, leading=62, width=990, max_lines=8),
    "credit": dict(font="Regular", size=20, right=1028, top=1297),
    "info_box": dict(x=776, y=44, w=228, max_w=460, pad_x=21, first=23, size=25, label_value=36, value_pitch=35,
                     group=59, bottom=56),
    # 전문가 픽 내지 (12/10, 박진영 필모그래피 발행본 기준. 글씨는 화제작 본문과 같은 39px, 줄마다 점선)
    "ex_body": dict(font="Regular", size=39, track=-0.012, x=46, top=52, leading=72, width=988, max_lines=11),
    "ex_rule": dict(x0=30, x1=1050, dy=52, color=(176, 176, 176)),
    "ex_img": dict(x0=46, x1=1034, gap=26, below_text=40, bottom=1262, cap_size=26, cap_pitch=36, cap_gap=14),
    "curator": dict(photo=(62, 316, 330, 584), label_box=(378, 262, 578, 325), label_size=30,
                    x=385, name_top=345, name_size=56, tag_top=439, tag_size=29, tag_pitch=45,
                    bullet_top=581, bullet_size=25, bullet_pitch=44,
                    notice_x=62, notice_top=1038, notice_size=22, notice_pitch=38, rule_y=1162,
                    logo_y=1221),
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
    ImageDraw.Draw(im).text((0, 0), c, font=ImageFont.truetype(f.path, 40), fill=255)
    return im.tobytes()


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


def text_width(s, f, track=0):
    if not s:
        return 0
    return sum(pick(c, f).getlength(c) for c in s) + track * f.size * (len(s) - 1)


def top_offset(f):
    """글자 윗선을 맞추기 위한 보정값 ('가'의 윗선)."""
    return f.getbbox("가")[1]


def draw_tracked(d, xy, s, f, track, fill):
    x, y = xy
    for c in s:
        g = pick(c, f)
        d.text((x, y), c, font=g, fill=fill)
        x += g.getlength(c) + track * f.size


def put(d, x, top, s, f, track, fill):
    """글자 윗선이 top 에 오도록 쓴다."""
    draw_tracked(d, (x, top - top_offset(f)), s, f, track, fill)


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


def spec_font(spec):
    return font(spec["font"], spec["size"])


def n_lines(text, key):
    """이 글이 그 자리에서 몇 줄이 되는지 (길이 검사용)."""
    spec = S[key]
    return len(wrap(text, spec_font(spec), spec["track"], spec.get("width", W)))


def block(d, s, spec, fill, align="left"):
    f = spec_font(spec)
    lines = wrap(s, f, spec["track"], spec.get("width", W))[:spec.get("max_lines", 99)]
    top = spec["top"]
    for ln in lines:
        x = (W - text_width(ln, f, spec["track"])) / 2 if align == "center" else spec["x"]
        put(d, x, round(top), ln, f, spec["track"], fill)
        top += spec.get("leading", 0)
    return lines


def with_shadow(cv, draw_fn, radius=10, alpha=110):
    """흰 글씨 아래 은은한 그림자 (사진 위 글자가 잘 읽히게)."""
    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw_fn(ImageDraw.Draw(sh), (0, 0, 0, alpha))
    cv.alpha_composite(sh.filter(ImageFilter.GaussianBlur(radius)))
    draw_fn(ImageDraw.Draw(cv), WHITE)


# ── 이미지 ────────────────────────────────────────────────────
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


def gradient(cv, y0, y1, a_max=1.0, color=(0, 0, 0)):
    """y0 에서 투명 → y1 에서 a_max 로 짙어지고, 그 아래는 a_max 로 유지."""
    g = Image.new("RGBA", (1, H))
    for y in range(H):
        t = 0 if y <= y0 else 1 if y >= y1 else (y - y0) / (y1 - y0)
        t = t * t * (3 - 2 * t)                        # 부드럽게 (smoothstep)
        g.putpixel((0, y), color + (round(a_max * t * 255),))
    cv.alpha_composite(g.resize((W, H)))


def shade(cv, a):
    cv.alpha_composite(Image.new("RGBA", (W, H), (0, 0, 0, round(a * 255))))


_paper = None


def paper():
    """종이 질감 (샘플처럼 밝고 은은하게: 질감의 진하기를 절반으로 줄이고 평균 밝기를 #F2F1F0 에 맞춘다)."""
    global _paper
    if _paper is None:
        from PIL import ImageStat
        tex = Image.open(ASSETS / "paper_texture.jpg").convert("RGB").resize((W, H))
        mean = ImageStat.Stat(tex).mean
        target = (242, 241, 240)
        _paper = Image.merge("RGB", [ch.point(lambda v, m=m, t=t: max(0, min(255, round(t + (v - m) * 0.5))))
                                     for ch, m, t in zip(tex.split(), mean, target)]).convert("RGBA")
    return _paper.copy()


LOGO_OPACITY = 0.67   # 12/23: 하단 가운데 LIFEPLUS TV 로고 불투명도 67% (담당자 요청, 모든 장 같은 자리 cover_logo_y)
BRAND = None   # 수정 요청으로 하단 로고를 바꾼 시안이면 그 파일 (render()가 정한다)


def logo(cv, x, y, width=None, dark=False, center=False):
    """가로형 LIFEPLUS TV 로고 (template/assets/lifeplus_tv_logo.png). 바꾼 하단 로고가 있으면 그 그림을 색 그대로."""
    width = width or S["logo_w"]
    if BRAND and Path(BRAND).exists():
        lg = Image.open(BRAND).convert("RGBA")
        bb = lg.getchannel("A").getbbox()
        if bb:
            lg = lg.crop(bb)
        sc = min(width * 1.25 / lg.width, 64 / lg.height)
        lg = lg.resize((max(1, round(lg.width * sc)), max(1, round(lg.height * sc))), Image.LANCZOS)
        base_h = round(25 * width / 210)                      # 원래 로고 높이에 맞춰 세로 가운데
        pos = (round((W - lg.width) / 2) if center else x, y + round((base_h - lg.height) / 2))
        lg.putalpha(lg.getchannel("A").point(lambda v: round(v * LOGO_OPACITY)))
        cv.alpha_composite(lg, pos)
        return
    lg = Image.open(ASSETS / "lifeplus_tv_logo.png").convert("RGBA")
    if width != lg.width:
        lg = lg.resize((width, round(lg.height * width / lg.width)), Image.LANCZOS)
    a = lg.getchannel("A")
    lg = Image.new("RGBA", lg.size, (17, 17, 17, 255) if dark else (240, 240, 240, 255))
    lg.putalpha(a.point(lambda v: round(v * LOGO_OPACITY)))
    pos = (round((W - lg.width) / 2) if center else x, y)
    if not dark:                                       # 밝은 사진 위에서도 보이게 옅은 그림자
        sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        blk = Image.new("RGBA", lg.size, (0, 0, 0, 255))
        blk.putalpha(a.point(lambda v: round(v * 0.45 * LOGO_OPACITY)))
        sh.alpha_composite(blk, pos)
        cv.alpha_composite(sh.filter(ImageFilter.GaussianBlur(6)))
    cv.alpha_composite(lg, pos)


def swap_bottom_logo(im, path=None):
    """완성본 이미지로 통째로 바꾼 장: 아래 가운데에 이미 그려진 로고를 지우고, 커버와 같은 자리·같은 크기로 LIFEPLUS TV 로고를 넣는다.
    path 가 있으면 그 로고 파일을, 없으면 기본 로고를 쓴다."""
    cv = im.convert("RGBA")
    x0, y0, x1, y1 = 330, 1195, 750, 1340                    # 로고가 들어가는 구역
    g = cv.convert("L")
    zone = g.crop((x0, y0, x1, y1))
    base = sorted(zone.getdata())[zone.width * zone.height // 2]           # 바탕 밝기 (중앙값)
    bb = zone.point(lambda v: 255 if abs(v - base) > 60 else 0).filter(ImageFilter.MedianFilter(3)).getbbox()
    if bb:
        pad = 22
        bx = (x0 + bb[0] - pad, y0 + bb[1] - pad, x0 + bb[2] + pad, min(H, y0 + bb[3] + pad))
        w, h = bx[2] - bx[0], bx[3] - bx[1]
        src_x = max(0, bx[0] - w - 20)                      # 바로 왼쪽 같은 높이의 빈 바탕을 옮겨 덮는다
        patch = cv.crop((src_x, bx[1], src_x + w, bx[3]))
        m = Image.new("L", (w, h), 0)
        ImageDraw.Draw(m).rectangle((8, 8, w - 9, h - 9), fill=255)
        cv.paste(patch, bx[:2], m.filter(ImageFilter.GaussianBlur(4)))
    dark = base > 128
    if path and Path(path).exists():
        lg = Image.open(path).convert("RGBA")
        lg = lg.crop(lg.getchannel("A").getbbox() or (0, 0, *lg.size))
        sc = min(S["logo_w"] / lg.width, 64 / lg.height)
        lg = lg.resize((max(1, round(lg.width * sc)), max(1, round(lg.height * sc))), Image.LANCZOS)
        lg.putalpha(lg.getchannel("A").point(lambda v: round(v * LOGO_OPACITY)))
        cv.alpha_composite(lg, (round((W - lg.width) / 2), S["cover_logo_y"] + round((25 - lg.height) / 2)))
    else:
        global BRAND
        keep, BRAND = BRAND, None
        logo(cv, 0, S["cover_logo_y"], dark=dark, center=True)
        BRAND = keep
    return cv.convert("RGB")


def credit_label(c):
    return (c.get("credit") or "").replace("©", "").strip()


def draw_credit(cv, who, top=None):
    """출처 '© 제공처'. 신작 소개는 모든 장(커버, 작품, 팔로우)에서 오른쪽 위 같은 자리.
    밝은 사진에서도 읽히도록 옅은 그림자를 깐다 (가이드: 출처 자리에는 항상 글씨가 보여야 함)."""
    who = (who or "").replace("©", "").strip()
    if not who:
        return
    cs = S["new_credit"]
    fc = spec_font(cs)
    s = f"© {who}"
    x = cs["right"] - text_width(s, fc)
    y = cs["top"] if top is None else top
    # 글씨 뒤 오른쪽 위 모서리만 은은하게 어둡게 (사진 내용은 그대로 보이도록 가장자리로 갈수록 투명)
    pw, ph = int(W - x + 80), int(y + 70)
    m = Image.new("L", (pw, ph), 0)
    md = m.load()
    for j in range(ph):
        for i in range(pw):
            md[i, j] = int(120 * min(1, i / 90) * max(0, 1 - j / ph) ** 0.8)
    cv.alpha_composite(Image.merge("RGBA", (*Image.new("RGB", (pw, ph), (0, 0, 0)).split(), m)), (W - pw, 0))
    with_shadow(cv, lambda d, fill: put(d, x, cs["top"] if top is None else top, s, fc, 0, fill), radius=4, alpha=150)
    put(ImageDraw.Draw(cv), x, cs["top"] if top is None else top, s, fc, 0, (235, 235, 235))


# ── 커버 (공통, 이전 버전 레이아웃) ─────────────────────────────────
def split_title(text, f, track, width):
    """큰 제목 줄 나누기: 줄바꿈 표시 > 쉼표 > 두 줄 고르게."""
    if "\n" in text:
        return text.split("\n")[:2]
    if ", " in text:
        a, b = text.split(", ", 1)
        if text_width(a + ",", f, track) <= width and text_width(b, f, track) <= width:
            return [a + ",", b]
    if text_width(text, f, track) <= width:
        return [text]
    words = text.split(" ")
    if len(words) < 2:
        return [text]
    best = min(range(1, len(words)), key=lambda i: max(text_width(" ".join(words[:i]), f, track),
                                                        text_width(" ".join(words[i:]), f, track)))
    return [" ".join(words[:best]), " ".join(words[best:])]


def title_lines(text):
    t = S["cover_title"]
    f = spec_font(t)
    lines = split_title(text, f, t["track"], t["width"])
    return len(lines) + sum(text_width(ln, f, t["track"]) > t["width"] for ln in lines)


def badge(cv, text):
    """커버 좌상단 배지: 반투명 블러 알약 + 빨간 점 + 흰 글씨."""
    b = S["badge"]
    f = font("Bold", b["size"])
    w = round(b["pad_l"] + text_width(text, f, b["track"]) + b["pad_r"])
    x0, y0, x1, y1 = b["x"], b["y"], b["x"] + w, b["y"] + b["h"]
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).rounded_rectangle((x0, y0, x1, y1), radius=b["h"] // 2, fill=255)
    cv.paste(cv.filter(ImageFilter.GaussianBlur(6)), (0, 0), mask)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    ld.rounded_rectangle((x0, y0, x1, y1), radius=b["h"] // 2, fill=(30, 30, 30, 97),
                         outline=(255, 255, 255, 191), width=2)
    cy = (y0 + y1) / 2
    ld.ellipse((x0 + 21, cy - 6.5, x0 + 34, cy + 6.5), fill=(255, 59, 48, 255))
    cv.alpha_composite(layer)
    asc, desc = f.getmetrics()
    draw_tracked(ImageDraw.Draw(cv), (x0 + b["pad_l"], cy - (asc + desc) / 2 + 1), text, f, b["track"], WHITE)


def render_cover(c):
    """커버: 사진 전면 + 아래쪽 어둠 + 큰 제목 2줄 + 부제 한 줄 + 가로형 로고 + 출처 + 배지."""
    if (c.get("design") or {}).get("cover") == "cutout":
        return render_cover_cutout(c)
    if (c.get("design") or {}).get("cover") == "collage":
        return render_cover_collage(c)
    cv = Image.new("RGBA", (W, H), (0, 0, 0, 255))
    place(cv, c["cover_image"], (0, 0, W, H))
    cv.alpha_composite(Image.open(ASSETS / "overlay_cover.png").convert("RGBA").resize((W, H)))
    return cover_text(cv, c)


def cover_text(cv, c):
    """커버 글자: 서브카피 → 큰 제목 → 로고, 출처."""
    d = ImageDraw.Draw(cv)
    t, sb = S["cover_title"], S["cover_sub"]
    ft, fs = spec_font(t), spec_font(sb)
    # 12/15: 서브카피 → 큰 제목 → 로고 순서. 제목 마지막 줄을 로고 위에 맞추고 위로 쌓는다 (한 줄이면 서브도 함께 내려온다)
    lines = split_title(c["cover_title"], ft, t["track"], t["width"])[:2]
    top = t["last_top"] - t["leading"] * (len(lines) - 1)
    sub = c.get("cover_sub_line") or ""
    if sub:
        put(d, (W - text_width(sub, fs, sb["track"])) / 2, top - sb["gap"], sub, fs, sb["track"], WHITE)
    for i, ln in enumerate(lines):
        put(d, (W - text_width(ln, ft, t["track"])) / 2, top + t["leading"] * i, ln, ft, t["track"], WHITE)
    logo(cv, 0, S["cover_logo_y"], center=True)
    who = (c.get("cover_credit") or "").replace("©", "").strip() or credit_label(c)
    if c.get("template") == "new":                  # 12/10: 신작은 커버도 오른쪽 위 (모든 장 같은 자리)
        draw_credit(cv, c.get("cover_credit") or who)
    elif who:
        cs = S["cover_credit"]
        fc = spec_font(cs)
        txt = f"© {who}"                     # 12/3: 나머지 장과 같은 '© 제공처' 모양
        draw_tracked(d, (cs["right"] - text_width(txt, fc), cs["y"]), txt, fc, 0, (200, 200, 200))
    return cv                       # 가이드: 커버 배지 없음


# ── 12/21 디자인 옵션 (draft.json 의 design, 담당자 요청으로 켠 시안만) ────────────────
# design = {"cover": "cutout", "work": "framed", "summary": {"title": "...", "sub": "..."}}
def firework(layer, rnd, cx, cy, r, color, rays=36, alpha=150):
    """가는 선 불꽃 한 송이 (12/21 2차: 스톡 느낌을 덜게 1px 선, 끝으로 갈수록 옅어지게, 불똥 작게)."""
    import math
    d = ImageDraw.Draw(layer)
    for k in range(rays):
        a = 2 * math.pi * k / rays + rnd.uniform(-0.04, 0.04)
        L = r * rnd.uniform(0.7, 1.0)
        steps = 12
        for j in range(steps):
            t0, t1 = 0.28 + 0.72 * j / steps, 0.28 + 0.72 * (j + 1) / steps
            al = round(alpha * math.sin(math.pi * (j + 0.5) / steps) ** 1.2)   # 가운데가 가장 밝고 양끝은 사라지게
            d.line((cx + math.cos(a) * L * t0, cy + math.sin(a) * L * t0,
                    cx + math.cos(a) * L * t1, cy + math.sin(a) * L * t1), fill=color + (al,), width=1)
        tx, ty = cx + math.cos(a) * L * 1.04, cy + math.sin(a) * L * 1.04
        d.ellipse((tx - 1.4, ty - 1.4, tx + 1.4, ty + 1.4), fill=(255, 240, 215, round(alpha * 0.9)))


def sparkle(layer, x, y, r, alpha=255, color=(255, 240, 205)):
    """네 갈래 반짝이 별 (가늘게)."""
    d = ImageDraw.Draw(layer)
    w = r * 0.09
    d.polygon([(x, y - r), (x + w, y - w), (x + r, y), (x + w, y + w), (x, y + r), (x - w, y + w), (x - r, y), (x - w, y - w)],
              fill=color + (alpha,))


def year_end_bg(seed=7, bursts=None):
    """연말 배경 (12/21 2차): 깊은 버건디 레드 그라데이션 + 가는 금빛 불꽃 몇 송이 + 작은 반짝이. 튀지 않게 채도와 밝기를 낮춤."""
    import random
    rnd = random.Random(seed)
    cv = Image.new("RGBA", (W, H), (0, 0, 0, 255))
    g = Image.new("RGBA", (1, H))
    for y in range(H):                                  # 위 버건디 → 아래 거의 검정
        t = y / H
        top, bot = (112, 10, 22), (14, 2, 4)
        g.putpixel((0, y), tuple(round(a + (b - a) * t ** 1.3) for a, b in zip(top, bot)) + (255,))
    cv.alpha_composite(g.resize((W, H)))
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse((120, 60, W - 120, 820), fill=(178, 24, 38, 200))
    cv.alpha_composite(glow.filter(ImageFilter.GaussianBlur(180)))
    fw = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    for cx, cy, r, col in bursts or [(150, 250, 130, (236, 196, 128)), (935, 330, 150, (236, 196, 128)),
                                     (80, 640, 85, (220, 150, 120))]:
        firework(fw, rnd, cx, cy, r, col)
    cv.alpha_composite(fw.filter(ImageFilter.GaussianBlur(3)))
    cv.alpha_composite(fw)
    st = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    for _ in range(9):
        sparkle(st, rnd.uniform(40, W - 40), rnd.uniform(140, 900), rnd.uniform(6, 12), rnd.randint(120, 200))
    for _ in range(60):
        x, y = rnd.uniform(0, W), rnd.uniform(0, 1000)
        ImageDraw.Draw(st).ellipse((x - 1, y - 1, x + 1, y + 1), fill=(255, 230, 200, rnd.randint(50, 140)))
    cv.alpha_composite(st)
    return cv


def year_mark(cv, text="2026", top=74, size=46, track=0.62):
    """최상단 가운데 '2026' (12/21 2차): 고딕(LIFEPLUS 굵은체), 작게, 자간 넓게, 옅은 금색 + 양옆 가는 선."""
    f = font("Bold", size)
    gaps = [text_width(ch, f) for ch in text]
    tw = sum(gaps) + size * track * (len(text) - 1)
    x0 = (W - tw) / 2
    mask = Image.new("L", (W, H), 0)
    md = ImageDraw.Draw(mask)
    x = x0
    for ch, g in zip(text, gaps):
        put(md, x, top, ch, f, 0, 255)
        x += g + size * track
    bb = mask.getbbox()
    gold = Image.new("RGBA", (W, H), (240, 212, 160, 0))
    gold.putalpha(mask)
    halo = Image.new("RGBA", (W, H), (255, 190, 120, 0)); halo.putalpha(mask.point(lambda v: v * 0.35))
    cv.alpha_composite(halo.filter(ImageFilter.GaussianBlur(10)))
    cv.alpha_composite(gold)
    ln = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    cy = (bb[1] + bb[3]) / 2
    ImageDraw.Draw(ln).line((bb[0] - 30 - 56, cy, bb[0] - 30, cy), fill=(236, 204, 150, 170), width=1)
    ImageDraw.Draw(ln).line((bb[2] + 30, cy, bb[2] + 30 + 56, cy), fill=(236, 204, 150, 170), width=1)
    cv.alpha_composite(ln)
    return bb


def cutout_file(src):
    """사진의 사람 누끼(PNG). 처음 한 번 macOS Vision 으로 만들고 사진 옆에 저장해 다시 쓴다.
    12/21 2차: 사람 분할(가장자리 정밀) + 전경 마스크(몸 안쪽 꽉 참)를 합친다. 전경 마스크는 약 45px 안으로 줄여 가장자리를 맡기지 않는다."""
    import subprocess
    src = ROOT / src
    out = src.with_name("cutout2_" + src.stem + ".png")       # attach_ 로 시작하면 첨부 사진으로 잘못 셈
    if not out.exists():
        person, fgm = src.with_name("mask_person_" + src.stem + ".png"), src.with_name("mask_fg_" + src.stem + ".png")
        subprocess.run(["swift", str(ROOT / "agent" / "tools" / "cutout.swift"), str(src), str(person), str(fgm)],
                       check=True, capture_output=True, timeout=900)
        im = Image.open(src).convert("RGBA")
        pa = matte_edges(im.convert("RGB"), Image.open(person).convert("RGBA").getchannel("A"))
        if fgm.exists():
            fa = Image.open(fgm).convert("L").resize(im.size)
            sm = fa.point(lambda v: 255 if v > 128 else 0).resize((im.width // 4, im.height // 4))
            fa = sm.filter(ImageFilter.MinFilter(23)).resize(im.size, Image.BILINEAR).filter(ImageFilter.GaussianBlur(10))
            from PIL import ImageChops
            pa = ImageChops.lighter(pa, fa)
        im.putalpha(pa)
        im.save(out)
    return out


def matte_edges(rgb, pm, lo=24, hi=58):
    """사람 분할 마스크의 가장자리 띠(바깥 20px ~ 안쪽 6px)를 색으로 다시 판정한다 (12/21 4차: 손가락 끝이 반투명·흐리게 나오던 문제).
    띠 안에서는 '그 자리 배경(커튼) 색과 얼마나 다른가'로 알파를 정한다: 배경과 같으면 투명, 충분히 다르면 불투명.
    배경판은 확실한 배경(마스크<10)의 색을 안쪽으로 번지게 채워 만든다."""
    from PIL import ImageChops, ImageMath
    small = (rgb.width // 3, rgb.height // 3)
    core = pm.point(lambda v: 255 if v > 128 else 0)
    grown = core.resize(small).filter(ImageFilter.MaxFilter(13)).resize(rgb.size)      # 약 20px 바깥
    shrunk = core.resize(small).filter(ImageFilter.MinFilter(5)).resize(rgb.size)      # 약 6px 안쪽
    band = ImageChops.subtract(grown.point(lambda v: 255 if v > 128 else 0), shrunk.point(lambda v: 255 if v > 128 else 0))
    sure_bg = pm.point(lambda v: 255 if v < 10 else 0)
    sure_bg = ImageChops.subtract(sure_bg, grown.point(lambda v: 255 if v > 20 else 0))   # 띠와 떨어진 배경만
    num = Image.composite(rgb, Image.new("RGB", rgb.size), sure_bg).resize(small).filter(ImageFilter.GaussianBlur(12))
    den = sure_bg.resize(small).filter(ImageFilter.GaussianBlur(12))
    plate = Image.merge("RGB", [ImageMath.unsafe_eval("convert(float(n) * 255 / (float(d) + 1), 'L')", n=c, d=den)
                                for c in num.split()]).resize(rgb.size, Image.BILINEAR)
    d = ImageChops.difference(rgb, plate).split()
    d = ImageChops.lighter(ImageChops.lighter(d[0], d[1]), d[2]).filter(ImageFilter.MedianFilter(3))
    key = d.point(lambda v: 0 if v <= lo else 255 if v >= hi else round((v - lo) * 255 / (hi - lo)))
    hsv = rgb.convert("HSV").split()                   # 커튼(주름 포함): 무채색이고 어둡지 않다
    curtain = ImageChops.darker(hsv[1].point(lambda v: 255 if v < 14 else 0), hsv[2].point(lambda v: 255 if v > 95 else 0))
    curtain = ImageChops.subtract(curtain, pm.point(lambda v: 255 if v > 235 else 0))   # 마스크가 확신하는 흰 옷(레이스 소매)은 남긴다
    key = ImageChops.subtract(key, curtain)
    key = key.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.MaxFilter(3))     # 가는 줄무늬·점 지우기
    skin = ImageChops.darker(ImageChops.darker(hsv[0].point(lambda v: 255 if v < 35 or v > 248 else 0),
                                               hsv[1].point(lambda v: 255 if 30 < v < 200 else 0)),
                             hsv[2].point(lambda v: 255 if v > 80 else 0)).filter(ImageFilter.MedianFilter(5))
    key = ImageChops.lighter(key, skin)               # 손가락 끝(살색)은 커튼 앞이어도 또렷하게
    base = pm.point(lambda v: 0 if v < 60 else 255 if v > 170 else round((v - 60) * 255 / 110))
    out = Image.composite(key, base, band)
    return out.filter(ImageFilter.MedianFilter(3))


def key_background(rgb, a, lo=14, hi=40):
    """가장자리 띠(약 15px)에서 커튼처럼 밝고 무채색이며 주변 배경색과 비슷한 픽셀만 투명하게 (손가락 사이·위에 남던 커튼 조각 제거)."""
    from PIL import ImageChops, ImageMath
    small = (rgb.width // 3, rgb.height // 3)
    sure_bg = a.point(lambda v: 255 if v < 10 else 0)
    num = Image.composite(rgb, Image.new("RGB", rgb.size), sure_bg).resize(small).filter(ImageFilter.GaussianBlur(10))
    den = sure_bg.resize(small).filter(ImageFilter.GaussianBlur(10))
    plate = Image.merge("RGB", [ImageMath.unsafe_eval("convert(float(n) * 255 / (float(d) + 1), 'L')", n=c, d=den)
                                for c in num.split()]).resize(rgb.size, Image.BILINEAR)
    d = ImageChops.difference(rgb, plate).split()
    d = ImageChops.lighter(ImageChops.lighter(d[0], d[1]), d[2])
    key = d.point(lambda v: 0 if v <= lo else 255 if v >= hi else round((v - lo) * 255 / (hi - lo)))
    hsv = rgb.convert("HSV").split()
    curtain = ImageChops.darker(hsv[2].point(lambda v: 255 if v > 110 else 0), hsv[1].point(lambda v: 255 if v < 17 else 0))
    solid = a.point(lambda v: 255 if v > 128 else 0)
    inner = solid.resize(small).filter(ImageFilter.MinFilter(11)).resize(rgb.size)        # 약 15px 안쪽
    band = ImageChops.darker(ImageChops.invert(inner.point(lambda v: 255 if v > 200 else 0)), curtain)
    band = ImageChops.darker(band, den.resize(rgb.size).point(lambda v: 255 if v > 8 else 0))   # 배경이 가까운 곳만
    return Image.composite(ImageChops.darker(a, key), a, band.filter(ImageFilter.MedianFilter(3)))


def clean_alpha(a):
    """누끼 가장자리 정리 (12/21 2차: 손 주변이 번진 것처럼 보이던 문제): 반투명 띠를 잘라 또렷하게, 1px 안으로 줄이고 살짝만 부드럽게."""
    a = a.point(lambda v: 0 if v < 40 else 255 if v > 215 else round((v - 40) * 255 / 175))
    a = a.filter(ImageFilter.MinFilter(3))            # 1px 안으로: 흰 커튼이 비치던 가장자리 띠를 걷어 낸다
    return a.filter(ImageFilter.GaussianBlur(0.6))


def defringe(im):
    """누끼 가장자리에 남은 밝은 배경(커튼)색을 걷어 낸다: 가장자리 픽셀 색을 안쪽 사람 색으로 채우고, 알파는 또렷하게."""
    from PIL import ImageMath
    a0 = im.getchannel("A")
    inner = a0.point(lambda v: 255 if v > 250 else 0).filter(ImageFilter.MinFilter(7))
    rgb = im.convert("RGB")
    black = Image.new("RGB", rgb.size)
    num = Image.composite(rgb, black, inner).filter(ImageFilter.GaussianBlur(8))
    den = inner.filter(ImageFilter.GaussianBlur(8))
    chans = []
    for ch in num.split():
        f = ImageMath.unsafe_eval("convert(float(n) * 255 / (float(d) + 1), 'L')", n=ch, d=den)
        chans.append(f)
    fill = Image.merge("RGB", chans)
    edge = Image.composite(inner.point(lambda v: 255 - v), Image.new("L", a0.size, 0), a0.point(lambda v: 255 if v else 0))
    rgb = Image.composite(fill, rgb, edge.filter(ImageFilter.GaussianBlur(1)).point(lambda v: round(v * 0.9)))
    out = rgb.convert("RGBA")
    out.putalpha(clean_alpha(a0))
    return out


def person_cutouts(src):
    """사람마다 따로 딴 누끼 목록 [(RGBA 이미지, 원본 bbox)] (12/21 3차 콜라주용).
    사람별 영역(Vision 인스턴스 마스크)과 정밀 누끼 알파를 곱해서, 가장자리는 정밀 누끼를 따른다."""
    import subprocess, glob
    from PIL import ImageChops
    src = ROOT / src
    base = Image.open(cutout_file(str(src.relative_to(ROOT))))
    pre = src.with_name("inst_" + src.stem)
    if not glob.glob(str(pre) + "_*.png"):
        subprocess.run(["swift", str(ROOT / "agent" / "tools" / "person_instances.swift"), str(src), str(pre)],
                       check=True, capture_output=True, timeout=900)
    out = []
    soft = [Image.open(f).convert("L").resize(base.size) for f in sorted(glob.glob(str(pre) + "_*.png"))]
    strong = [m.point(lambda v: 255 if v > 128 else 0) for m in soft]
    raw = [m.point(lambda v: 255 if v > 45 else 0) for m in soft]
    hsv = base.convert("RGB").convert("HSV").split()          # 살색: 붉은 계열, 채도 중간, 밝음
    skin = ImageChops.darker(ImageChops.darker(hsv[0].point(lambda v: 255 if v < 40 or v > 245 else 0),
                                               hsv[1].point(lambda v: 255 if 35 < v < 190 else 0)),
                             hsv[2].point(lambda v: 255 if v > 90 else 0)).filter(ImageFilter.MedianFilter(5))
    for j in range(len(raw)):          # 반쯤 걸친 곳(약한 마스크)이 다른 사람과 겹치면 그 사람의 살(손)만 가져간다
        weak = ImageChops.subtract(raw[j], strong[j])
        others = strong[0]
        for k in range(1, len(strong)):
            others = ImageChops.lighter(others, strong[k]) if k != j else others
        if j == 0 and len(strong) > 1:
            others = strong[1]
            for k in range(2, len(strong)):
                others = ImageChops.lighter(others, strong[k])
        drop = ImageChops.darker(ImageChops.darker(weak, others), ImageChops.invert(skin))
        raw[j] = ImageChops.subtract(raw[j], drop)
    small = (base.width // 4, base.height // 4)
    grow = [r.resize(small).filter(ImageFilter.MaxFilter(9)).resize(base.size, Image.BILINEAR) for r in raw]   # 약 16px 넓혀 손가락까지
    tops = [r.getbbox()[1] if r.getbbox() else 0 for r in raw]
    front = max(range(len(raw)), key=lambda i: tops[i])          # 앉은 사람(머리가 가장 낮은 사람)이 맨 앞: 겹친 곳은 먼저 가져간다
    for j in range(len(raw)):
        m = grow[j]
        for k in range(len(raw)):
            if k != j and (j != front):
                m = ImageChops.subtract(m, grow[k] if k == front else raw[k])
            elif k != j:                                # 맨 앞 사람도 넓힌 자리에서 다른 사람 몸은 가져가지 않는다
                m = ImageChops.subtract(m, ImageChops.subtract(strong[k], raw[j]))
        top = (strong[j].getbbox() or (0, 0, 0, 0))[1]   # 머리 위로 삐져나온 것(커튼 봉 등)은 지운다
        if top > 20:
            ImageDraw.Draw(m).rectangle((0, 0, base.width, top - 20), fill=0)
        m = m.filter(ImageFilter.GaussianBlur(1.5))
        a = ImageChops.multiply(base.getchannel("A"), m)
        a = ImageChops.darker(a, a.filter(ImageFilter.MinFilter(5)).filter(ImageFilter.MaxFilter(5)))   # 아주 가는 줄(커튼 주름) 지우기
        if top > 0:                                     # 머리 윗부분 띠에서는 굵은 막대(커튼 봉)까지 지운다
            zone = (0, 0, base.width, top + 40)
            part = a.crop(zone)
            sm = part.resize((part.width // 3, part.height // 3))
            sm = sm.filter(ImageFilter.MinFilter(7)).filter(ImageFilter.MaxFilter(7)).resize(part.size, Image.BILINEAR)
            a.paste(ImageChops.darker(part, sm), zone)
        bb = a.point(lambda v: 255 if v > 60 else 0).getbbox()
        if not bb or (bb[2] - bb[0]) * (bb[3] - bb[1]) < base.width * base.height * 0.02:
            continue
        im = base.copy(); im.putalpha(a)
        out.append((im.crop(bb), bb))
    return out


def big_year(cv, text="2026", top=40, size=330, weight="ExtraLight", alpha=235):
    """뒤에 크게 까는 '2026' (12/21 4차: 금빛·빛번짐이 촌스럽다는 피드백): 아주 가는 고딕, 아이보리 단색, 자간 기본.
    사람이 아랫부분을 가려 잡지 표지처럼 겹쳐 보인다."""
    f = font(weight, size)
    tr = -0.03
    x = (W - text_width(text, f, tr)) / 2
    mask = Image.new("L", (W, H), 0)
    put(ImageDraw.Draw(mask), x, top, text, f, tr, alpha)
    ink = Image.new("RGBA", (W, H), (248, 236, 222, 0))
    ink.putalpha(mask)
    cv.alpha_composite(ink)
    return mask.getbbox()


def render_cover_collage(c):
    """커버 (12/21 3차 3MC 7선): 사람마다 누끼 → 크게 키워 겹친 콜라주, 뒤에 큰 2026. 글자 자리와 크기는 기본 커버와 같다."""
    cv = year_end_bg(bursts=[(120, 470, 110, (236, 196, 128)), (970, 520, 120, (236, 196, 128))])
    big_year(cv)
    people = person_cutouts(c["cover_image"]["file"])
    lay = (c.get("design") or {}).get("collage") or {}
    people.sort(key=lambda p: p[1][0])                 # 왼쪽부터
    front = max(range(len(people)), key=lambda i: people[i][1][1])   # 머리가 가장 낮은 사람(앉은 사람)이 앞 가운데
    order = [i for i in range(len(people)) if i != front] + [front]
    # 자리: (가운데 x, 머리 윗선 y, 배율). 양옆은 같은 배율이라 얼굴 크기가 같다
    slots = lay.get("slots") or {"left": (270, 262, 1.42), "right": (820, 272, 1.42), "front": (540, 548, 1.52)}
    sides = iter(["left", "right"])
    for i in order:
        im, bb = people[i]
        name = "front" if i == front else next(sides, "right")
        cx, y, k = slots[name]
        w = round(im.width * k)
        x = round(cx - w / 2)
        crop_h = round(min(im.height, im.width * 1.45))        # 상반신 위주
        im = im.crop((0, 0, im.width, crop_h)).resize((w, round(crop_h * k)), Image.LANCZOS)
        if crop_h < people[i][0].height:              # 잘린 아랫단은 부드럽게 사라지게 (가로 잘림선이 보이지 않게)
            from PIL import ImageChops
            fade = Image.new("L", (1, im.height))
            for yy in range(im.height):
                t = (yy - im.height * 0.7) / (im.height * 0.3)
                fade.putpixel((0, yy), 255 if t <= 0 else max(0, round(255 * (1 - t) ** 1.5)))
            im.putalpha(ImageChops.multiply(im.getchannel("A"), fade.resize(im.size)))
        sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        blk = Image.new("RGBA", im.size, (0, 0, 0, 0)); blk.putalpha(im.getchannel("A").point(lambda v: round(v * 0.6)))
        sh.alpha_composite(blk, (x - 10, y + 16))
        cv.alpha_composite(sh.filter(ImageFilter.GaussianBlur(24)))
        cv.alpha_composite(im, (x, y))
    gradient(cv, 700, 1120, 0.95, color=(8, 1, 3))
    return cover_text(cv, c)


def render_cover_cutout(c):
    """커버 (12/21 3MC 7선 요청): 사람 누끼 + 버건디 레드 연말 배경 + 위쪽 작은 2026. 글자 자리와 크기는 기본 커버와 같다."""
    cv = year_end_bg()
    ci = c["cover_image"]
    im = Image.open(cutout_file(ci["file"])).convert("RGBA")
    im = defringe(im)
    im = im.crop(im.getchannel("A").getbbox())
    k = W * 1.06 * ci.get("zoom", 1.0) / im.width       # 2차: 사람을 더 크게
    im = im.resize((round(im.width * k), round(im.height * k)), Image.LANCZOS)
    x = round((W - im.width) / 2 + (0.5 - ci.get("focus", [0.5])[0]) * 200)
    y = round(150 - (ci.get("focus", [0.5, 0.5])[1] - 0.5) * 200)
    year_mark(cv)
    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))       # 사람 뒤 옅은 그림자 (붉은 테두리 빛 대신: 가장자리가 번져 보이지 않게)
    blk = Image.new("RGBA", im.size, (0, 0, 0, 0)); blk.putalpha(im.getchannel("A").point(lambda v: round(v * 0.55)))
    sh.alpha_composite(blk, (x + 6, y + 14))
    cv.alpha_composite(sh.filter(ImageFilter.GaussianBlur(22)))
    cv.alpha_composite(im, (x, y))
    gradient(cv, 660, 1130, 0.94, color=(8, 1, 3))
    return cover_text(cv, c)


def poster_frame(cv, file, box, radius=14, stroke=(255, 255, 255, 150)):
    """포스터를 자르지 않고 box 안에 맞춰 넣고, 모서리 둥근 얇은 테두리 + 그림자로 배경과 구분한다."""
    x0, y0, x1, y1 = box
    im = Image.open(ROOT / file).convert("RGBA")
    k = min((x1 - x0) / im.width, (y1 - y0) / im.height)
    im = im.resize((round(im.width * k), round(im.height * k)), Image.LANCZOS)
    px, py = round(x0 + ((x1 - x0) - im.width) / 2), round(y0 + ((y1 - y0) - im.height) / 2)
    m = Image.new("L", im.size, 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, im.width - 1, im.height - 1), radius=radius, fill=255)
    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((px, py + 10, px + im.width, py + im.height + 10), radius=radius, fill=(0, 0, 0, 170))
    cv.alpha_composite(sh.filter(ImageFilter.GaussianBlur(18)))
    im.putalpha(m)
    cv.alpha_composite(im, (px, py))
    ol = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(ol).rounded_rectangle((px, py, px + im.width - 1, py + im.height - 1), radius=radius,
                                         outline=stroke, width=max(1, round(im.width / 160)))
    cv.alpha_composite(ol)
    return px, py, im.width, im.height


def framed_bg(file):
    """작은 포스터 장의 배경: 같은 포스터를 크게 흐리고 어둡게."""
    cv = Image.new("RGBA", (W, H), (0, 0, 0, 255))
    place(cv, {"file": file, "focus": [0.5, 0.4], "zoom": 1.15}, (0, 0, W, H))
    cv = cv.filter(ImageFilter.GaussianBlur(46))
    shade(cv, 0.5)
    return cv


def night_bg(seed=5):
    """밤하늘 배경 (12/21 담당자가 준 3MC 커버 완성본에서 뽑은 색): 위 짙은 남색 → 가운데 은은한 빛 → 아래 거의 검정, 흰 별."""
    import random
    rnd = random.Random(seed)
    cv = Image.new("RGBA", (W, H), (0, 0, 0, 255))
    g = Image.new("RGBA", (1, H))
    stops = [(0, (28, 33, 47)), (380, (58, 65, 84)), (760, (34, 38, 52)), (1080, (8, 10, 20)), (H, (4, 6, 16))]
    for y in range(H):
        for (y0, c0), (y1, c1) in zip(stops, stops[1:]):
            if y0 <= y <= y1:
                t = (y - y0) / max(1, y1 - y0)
                g.putpixel((0, y), tuple(round(a + (b - a) * t) for a, b in zip(c0, c1)) + (255,))
                break
    cv.alpha_composite(g.resize((W, H)))
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse((140, 120, W - 140, 780), fill=(92, 102, 128, 120))
    cv.alpha_composite(glow.filter(ImageFilter.GaussianBlur(160)))
    st = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(st)
    for _ in range(130):
        x, y, r = rnd.uniform(0, W), rnd.uniform(0, 1150), rnd.choice([1.2, 1.5, 2, 2.5, 3])
        d.ellipse((x - r, y - r, x + r, y + r), fill=(255, 255, 255, rnd.randint(70, 220)))
    bk = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    bd = ImageDraw.Draw(bk)
    for _ in range(12):
        x, y, r = rnd.uniform(0, W), rnd.uniform(0, 1000), rnd.uniform(5, 10)
        bd.ellipse((x - r, y - r, x + r, y + r), fill=(255, 255, 255, rnd.randint(40, 90)))
    cv.alpha_composite(bk.filter(ImageFilter.GaussianBlur(4)))
    cv.alpha_composite(st)
    return cv


def render_summary(c, conf):
    """한눈에 보기 장 (12/21): 커버와 같은 연말 배경 + 2026, 작품 포스터 4 + 3 격자, 포스터마다 테두리와 작품명."""
    night = conf.get("bg") == "night"                 # 12/21: 커버를 담당자 완성본(밤하늘 남색)으로 바꿔 9장도 같은 색
    if night:
        cv = night_bg()
        fy = font("Bold", 58)                         # 2026 은 둘째 줄과 같은 크기 (담당자 요청)
        y0 = 56
        with_shadow(cv, lambda d, fill: put(d, (W - text_width("2026", fy, 0.06)) / 2, y0, "2026", fy, 0.06, fill), radius=8, alpha=90)
        bb = (0, y0, W, y0 + 42)
    else:
        cv = year_end_bg(seed=11, bursts=[(110, 150, 95, (236, 196, 128)), (975, 170, 105, (236, 196, 128))])
        bb = big_year(cv, top=40, size=124)           # 커버와 같은 가는 아이보리 2026 (자간 기본, 양옆 선 없음)
    title = conf.get("title") or "한눈에 보기"
    title = title.replace("2026 ", "") if title.startswith("2026 ") else title
    ft = font("Bold", 58)
    with_shadow(cv, lambda d, fill: put(d, (W - text_width(title, ft, -0.035)) / 2, bb[3] + 28, title, ft, -0.035, fill),
                radius=8, alpha=110)
    if conf.get("note"):                              # 12/23: 제목 아래 한 줄 코멘트 (예: 친구에게 공유해주세요!)
        fnote, nt = font("Medium", 34), conf["note"]
        with_shadow(cv, lambda d, fill: put(d, (W - text_width(nt, fnote, -0.02)) / 2, bb[3] + 106, nt, fnote, -0.02, fill),
                    radius=6, alpha=100)
    works = c["works"]
    pw, ph, gap = 236, 356, 18
    rows = [works[:4], works[4:]] if len(works) > 4 else [works]
    fn = font("Medium", 25)
    y = bb[3] + 118 + conf.get("posters_dy", 0)
    for row in rows:
        x = (W - (len(row) * pw + (len(row) - 1) * gap)) / 2
        for w in row:
            poster_frame(cv, w["image"]["file"], (round(x), y, round(x) + pw, y + ph), radius=10,
                         stroke=(255, 255, 255, 120) if night else (236, 204, 150, 150))
            d = ImageDraw.Draw(cv)
            t = w["title"]
            lines = ([t.split(": ", 1)[0] + ":", t.split(": ", 1)[1]] if text_width(t, fn, -0.03) > pw + 16 and ": " in t
                     else wrap(t, fn, -0.03, pw + 16))
            for i, ln in enumerate(lines[:2]):
                put(d, x + (pw - text_width(ln, fn, -0.03)) / 2, y + ph + 14 + i * 30, ln, fn, -0.03, (250, 240, 235))
            x += pw + gap
        y += ph + 14 + 60 + 20
    gradient(cv, 1190, 1320, 0.45, color=(4, 6, 16) if night else (20, 2, 5))
    logo(cv, 0, S["cover_logo_y"], center=True)
    draw_credit(cv, (c["works"][0].get("credit") if c.get("works") else "") or credit_label(c))
    return cv


# ── 신작 내지 ────────────────────────────────────────────────
def fit_people(people, f_label, f_value, width, gap):
    """'출연 | 이름, 이름   감독 | 이름' 이 한 줄에 들어가도록 뒤쪽 이름을 줄이고 '등'을 붙인다."""
    groups = [[p["label"], [n.strip() for n in p["value"].split(",") if n.strip()]] for p in people if p.get("value")]
    cuts = [False] * len(groups)

    def total():
        return sum(text_width(lb, f_label) + text_width("  |  ", f_value) +
                   text_width(", ".join(ns) + (" 등" if cut else ""), f_value)
                   for (lb, ns), cut in zip(groups, cuts)) + gap * (len(groups) - 1)
    while groups and total() > width:
        i = max(range(len(groups)), key=lambda j: len(groups[j][1]))
        if len(groups[i][1]) <= 1:
            break
        groups[i][1].pop()
        cuts[i] = True
    return [(lb, ", ".join(ns) + (" 등" if cut else "")) for (lb, ns), cut in zip(groups, cuts)]


def logo_icon(path, max_h=92, max_w=300):
    """로고·앱 아이콘을 제목 위 자리에 맞게 줄인다. 투명 배경이 없는 정사각형 아이콘은 모서리를 둥글게 깎는다."""
    im = Image.open(ROOT / path).convert("RGBA")
    k = min(max_h / im.height, max_w / im.width)
    im = im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.LANCZOS)
    if im.getextrema()[3][0] == 255 and 0.85 <= im.width / im.height <= 1.18:
        m = Image.new("L", im.size, 0)
        ImageDraw.Draw(m).rounded_rectangle((0, 0, im.width - 1, im.height - 1), radius=round(im.width * 0.22), fill=255)
        im.putalpha(m)
    return im


PLATFORM = {"티빙": "platform_tving.png", "tving": "platform_tving.png",
            "유튜브": "platform_youtube.png", "youtube": "platform_youtube.png"}


def render_work(c, w):
    cv = Image.new("RGBA", (W, H), (0, 0, 0, 255))
    if (c.get("design") or {}).get("work") == "framed":  # 12/21: 포스터를 절반 크기 테두리 칸으로, 제목 위 가운데
        cv = framed_bg(w["image"]["file"])
        poster_frame(cv, w["image"]["file"], (300, 92, W - 300, 792))
        gradient(cv, 760, 1060, 0.92)
    elif w.get("image2"):                                # 사진 두 장 (위 / 아래)
        place(cv, w["image2"], (0, 0, W, S["split_y"]))
        place(cv, w["image"], (0, S["split_y"], W, H))
    else:
        place(cv, w["image"], (0, 0, W, H))
    if (c.get("design") or {}).get("work") != "framed":
        gradient(cv, 520, 1180, 1.0)
    draw_credit(cv, w.get("credit") or credit_label(c))   # 작품마다 그 사진의 제공처. 가이드: 내지에는 로고 없음
    d = ImageDraw.Draw(cv)
    pf = PLATFORM.get((w.get("platform") or "").strip().lower())
    if w.get("logo"):                                  # 첨부하거나 보관함에 있는 로고·앱 아이콘 (티빙·유튜브 아이콘 대신)
        icon = logo_icon(w["logo"]["file"])
        cv.alpha_composite(icon, ((W - icon.width) // 2, S["new_platform_bottom"] - icon.height))
    elif pf:                                           # 티빙·유튜브 아이콘
        icon = Image.open(ASSETS / pf).convert("RGBA")
        cv.alpha_composite(icon, ((W - icon.width) // 2, S["new_platform_bottom"] - icon.height))
    t = S["new_title"]                                 # 제목 (넘치면 글씨를 줄인다)
    size = t["size"]
    while size > t["min_size"] and text_width(w["title"], font("Bold", size), t["track"]) > t["width"]:
        size -= 2
    ft = font("Bold", size)
    title_top = t["top"] + round((t["size"] - size) * 0.89)
    m, p = S["new_meta"], S["new_people"]
    fb, fr = font("Bold", m["size"]), font("Regular", m["size"])
    meta = [(w.get("kind") or "", fb), ("  |  " if w.get("kind") and w.get("date_text") else "", fr),
            (w.get("date_text") or "", fr)]
    meta = [(s, f) for s, f in meta if s]

    def draw(d, fill):
        put(d, (W - text_width(w["title"], ft, t["track"])) / 2, title_top, w["title"], ft, t["track"], fill)
        x = (W - sum(text_width(s, f) for s, f in meta)) / 2
        for s, f in meta:
            put(d, x, m["top"], s, f, 0, fill)
            x += text_width(s, f)
    with_shadow(cv, draw, radius=8, alpha=90)
    d = ImageDraw.Draw(cv)
    pl, pv = font("Bold", p["size"]), font("Regular", p["size"])
    segs = []
    for i, (lb, val) in enumerate(fit_people(w.get("people", []), pl, pv, p["width"], p["gap"])):
        if i:
            segs.append(("", pv, None, p["gap"]))
        segs += [(lb, pl, (215, 215, 215), 0), ("  |  ", pv, (160, 160, 160), 0), (val, pv, (180, 180, 180), 0)]
    x = (W - sum(text_width(s, f) + extra for s, f, _, extra in segs)) / 2
    for s, f, col, extra in segs:
        if col:
            put(d, x, p["top"], s, f, 0, col)
        x += text_width(s, f) + extra
    pick = ((c.get("design") or {}).get("picks") or {}).get(w["title"])
    if pick:                                           # 12/22: 누가 고른 작품인지 (design.picks {작품명: "안현모 · 궤도"})
        fk, fn = font("Bold", 24), font("SemiBold", 25)
        tag, gap = "PICK", 16
        tw = text_width(tag, fk, 0.08) + gap + text_width(pick, fn)
        h, padx = 46, 26
        x0, y0 = round((W - tw) / 2 - padx), 1040
        ol = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(ol).rounded_rectangle((x0, y0, x0 + tw + 2 * padx, y0 + h), radius=h // 2,
                                             fill=(255, 255, 255, 26), outline=(255, 255, 255, 120), width=2)
        cv.alpha_composite(ol)
        d = ImageDraw.Draw(cv)
        x = x0 + padx
        put(d, x, y0 + 11, tag, fk, 0.08, (255, 214, 140))
        put(d, x + text_width(tag, fk, 0.08) + gap, y0 + 10, pick, fn, 0, (255, 255, 255))
    body = dict(S["new_body"])
    if pick:
        body["top"] += 22
    while body["size"] > 27 and len(wrap(w["synopsis"], spec_font(body), body["track"], body["width"])) > 3:
        body["size"] -= 1                              # 3줄을 넘으면 글씨를 조금 줄인다
    block(d, w["synopsis"], body, (242, 242, 242), align="center")
    return cv


def render_follow(c):
    cv = Image.new("RGBA", (W, H), (0, 0, 0, 255))
    place(cv, c["cover_image"], (0, 0, W, H))
    shade(cv, 0.62)
    gradient(cv, 700, 1260, 1.0)
    fl = S["follow_lines"]
    f = spec_font(fl)
    lines = ["뭘 볼지 고민이라면?", "팔로우하고 문화 콘텐츠 큐레이션 받으세요"]

    def draw(d, fill):
        for i, ln in enumerate(lines):
            put(d, (W - text_width(ln, f, fl["track"])) / 2, fl["top"] + i * fl["leading"], ln, f, fl["track"], fill)
    with_shadow(cv, draw, radius=8, alpha=80)
    cv.alpha_composite(Image.open(ASSETS / "follow_pill.png").convert("RGBA"), S["follow_pill"])
    logo(cv, 0, S["cover_logo_y"], center=True)     # 12/3: 마지막 팔로우 장은 커버와 같은 자리에 로고
    draw_credit(cv, c.get("cover_credit") or credit_label(c))   # 커버와 같은 사진이라 같은 출처
    return cv


def render_app_end(c):
    """보도자료·행사 시안 마지막 장 (12/11): 커버 사진 위 'PLUS 트라이브 앱에서 더 다양한 콘텐츠' 안내 + 앱 카드."""
    cv = Image.new("RGBA", (W, H), (0, 0, 0, 255))
    place(cv, c["cover_image"], (0, 0, W, H))
    shade(cv, 0.62)
    gradient(cv, 700, 1260, 1.0)
    fl = S["follow_lines"]
    UP = 90                         # 아래 로고와 떨어지게 글과 카드를 통째로 위로
    f = spec_font(fl)
    lines = ["더 다양한 문화 콘텐츠가 궁금하다면?", "앱에서 더 많은 이야기를 만나 보세요"]

    def draw(d, fill):
        for i, ln in enumerate(lines):
            put(d, (W - text_width(ln, f, fl["track"])) / 2, fl["top"] - UP + i * fl["leading"], ln, f, fl["track"], fill)
    with_shadow(cv, draw, radius=8, alpha=80)
    # 앱 카드: 사진을 흐리게 비친 유리 카드 + 아이콘 모서리와 맞춘 둥근 사각형. 인스타 이미지라 누르는 버튼 없이 정보만
    ft, fs = font("Bold", 40), font("Medium", 25)
    name, sub = "PLUS 트라이브", "앱스토어 · 플레이스토어에서 검색해 보세요"
    ch, r, pad, pl, gap = 176, 48, 26, 44, 32
    ic = ch - pad * 2                                                     # 124
    cw = pl + ic + gap + max(text_width(name, ft, 0.01), text_width(sub, fs, -0.01)) + 52
    cw = int(max(cw, 640))
    x0, top = (W - cw) // 2, S["follow_pill"][1] - 40 - UP
    box = (x0, top, x0 + cw, top + ch)
    m = Image.new("L", (W, H), 0)
    ImageDraw.Draw(m).rounded_rectangle(box, radius=r, fill=255)
    glass = cv.filter(ImageFilter.GaussianBlur(26))
    glass.alpha_composite(Image.new("RGBA", (W, H), (255, 255, 255, 46)))
    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))                       # 카드 아래 은은한 그림자
    ImageDraw.Draw(sh).rounded_rectangle((box[0], box[1] + 14, box[2], box[3] + 14), radius=r, fill=(0, 0, 0, 90))
    cv.alpha_composite(sh.filter(ImageFilter.GaussianBlur(22)))
    cv.paste(glass, (0, 0), m)
    ImageDraw.Draw(cv).rounded_rectangle(box, radius=r, outline=(255, 255, 255, 60), width=2)
    icon = Image.open(ASSETS / "plus_tribes_app.png").convert("RGBA").resize((ic, ic), Image.LANCZOS)
    im = Image.new("L", (ic, ic), 0)
    ImageDraw.Draw(im).rounded_rectangle((0, 0, ic - 1, ic - 1), radius=r - pad + 6, fill=255)
    cv.paste(icon, (x0 + pl, top + pad), im)
    d = ImageDraw.Draw(cv)
    tx = x0 + pl + ic + gap
    put(d, tx, top + 46, name, ft, 0.01, (255, 255, 255))
    put(d, tx, top + 104, sub, fs, -0.01, (255, 255, 255, 200))
    logo(cv, 0, S["cover_logo_y"], center=True)
    draw_credit(cv, c.get("cover_credit") or credit_label(c))
    return cv


# ── 화제작·화제인물 내지 ─────────────────────────────────────────
def info_box(cv, info):
    """사진 오른쪽 위 정보 박스 (공개일·작가·출판사 등)."""
    b = S["info_box"]
    fb, fr = font("Bold", b["size"]), font("Regular", b["size"])
    # 글이 길면 박스를 왼쪽으로 넓힌다 (오른쪽 끝은 그대로). 최대 폭에서도 넘칠 때만 줄을 나눈다 (12/14)
    need = max([text_width(v.strip(), fr, 0) for it in info for v in it["value"].split(",")]
               + [text_width(it["label"], fb, 0) for it in info] + [0])
    w = max(b["w"], min(b["max_w"], round(need + 2 * b["pad_x"])))
    x = b["x"] + b["w"] - w
    inner = w - b["pad_x"] - 8
    rows, top = [], b["y"] + b["first"]
    for i, it in enumerate(info):
        if i:
            top += b["group"] - b["value_pitch"]
        rows.append((fb, it["label"], top))
        top += b["label_value"]
        names = [v.strip() for v in it["value"].split(",")]
        vals = []
        for j, v in enumerate(names):
            vals += wrap(v + ("," if j < len(names) - 1 else ""), fr, 0, inner)
        for ln in vals[:4]:
            rows.append((fr, ln, top))
            top += b["value_pitch"]
    bottom = top - b["value_pitch"] + b["bottom"]
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(layer).rectangle((x, b["y"], x + w, bottom),
                                    fill=(255, 255, 255, 240), outline=(210, 210, 208, 255), width=1)
    cv.alpha_composite(layer)
    d = ImageDraw.Draw(cv)
    for f, s, t in rows:
        put(d, x + b["pad_x"], t, s, f, 0, (13, 13, 13))


def render_page(c, page):
    # 12/22: 담당자가 준 글이 8줄을 넘으면 글씨 크기는 그대로 두고 사진을 줄 수만큼 줄여 글을 위로 올린다 (최대 10줄)
    bs, hs = dict(S["body"]), dict(S["heading"])
    extra = max(0, min(2, len(wrap(page["body"], spec_font(bs), bs["track"], bs["width"])) - bs["max_lines"]))
    dy = extra * bs["leading"]
    bs.update(top=bs["top"] - dy, max_lines=bs["max_lines"] + extra)
    hs["top"] -= dy
    if c.get("text_bottom") or page.get("text_bottom"):
        # 12/23: 글을 아래(마지막 줄 아래끝 1235)에 붙이고, 남는 자리만큼 사진을 아래로 넓힌다 (빈 여백 줄이고 사진 덜 잘리게)
        n = len(wrap(page["body"], spec_font(bs), bs["track"], bs["width"]))
        bs["top"] = round(1235 - (n - 1) * bs["leading"] - bs["size"] * 0.75)
        bs["max_lines"] = max(bs["max_lines"], n)
        hs["top"] = bs["top"] - (S["body"]["top"] - S["heading"]["top"])
        dy = S["heading"]["top"] - hs["top"]           # 음수면 사진이 그만큼 길어진다
    if page.get("style") == "fade":                    # 사진이 아래로 흰 바탕에 녹아드는 장
        cv = Image.new("RGBA", (W, H), (255, 255, 255, 255))
        place(cv, page["image"], (0, 0, W, 700 - dy))
        gradient(cv, 420 - dy, 690 - dy, 1.0, color=(255, 255, 255))
    else:                                              # 위 사진 + 아래 종이 바탕
        cv = paper()
        place(cv, page["image"], (0, 0, W, S["photo_h"] - dy))
    if page.get("info"):            # 가이드: 내지에는 로고 없음
        info_box(cv, page["info"])
    d = ImageDraw.Draw(cv)
    block(d, page["heading"], hs, INK)
    block(d, page["body"], bs, (30, 30, 30))
    who = credit_label(page) or credit_label(c)        # 이 장만 출처가 다를 수 있다
    if who:
        cs = S["credit"]
        fc = spec_font(cs)
        s = f"©{who}"
        put(d, cs["right"] - text_width(s, fc), cs["top"], s, fc, 0, (140, 140, 140))
    return cv


# ── 전문가 픽 내지 ───────────────────────────────────────────
def rich_lines(text, spec):
    """'**굵게**' 표시가 섞인 글을 줄로 나눈다. 줄 = [(조각, 굵게?)]."""
    fr, fb = spec_font(spec), font("Bold", spec["size"])
    tr, width = spec["track"], spec["width"]
    lines = []
    for para in text.split("\n"):
        words, bold = [[]], False
        for k, run in enumerate(para.split("**")):
            bold = k % 2 == 1
            for j, piece in enumerate(run.split(" ")):
                if j:
                    words.append([])
                if piece:
                    words[-1].append((piece, bold))
        words = [w for w in words if w]
        cur, cur_w = [], 0
        sp = text_width(" ", fr, tr)
        for w in words:
            ww = sum(text_width(t, fb if b else fr, tr) for t, b in w)
            if cur and cur_w + sp + ww > width:
                lines.append(cur)
                cur, cur_w = [], 0
            if cur:
                cur.append((" ", False))
                cur_w += sp
            cur += w
            cur_w += ww
        lines.append(cur)
    return lines


def dotted(d, y, x0, x1, color):
    for x in range(x0, x1, 7):
        d.line([(x, y), (min(x + 3, x1), y)], fill=color, width=1)


def render_expert_page(c, page):
    cv = paper()
    d = ImageDraw.Draw(cv)
    b, r = S["ex_body"], S["ex_rule"]
    fr, fb = spec_font(b), font("Bold", b["size"])
    top = b["top"]
    for ln in rich_lines(page["body"], b)[:b["max_lines"]]:
        x = b["x"]
        for t, bold in ln:
            f = fb if bold else fr
            put(d, x, round(top), t, f, b["track"], INK)
            x += text_width(t, f, b["track"])
        dotted(d, round(top + r["dy"]), r["x0"], r["x1"], r["color"])
        top += b["leading"]
    # 사진 1~2장 + 아래 캡션 (사진 비율 그대로, 가는 테두리)
    g = S["ex_img"]
    imgs = page.get("images", [])[:2]
    if imgs:
        fc = font("Regular", g["cap_size"])
        cap_h = g["cap_gap"] + 2 * g["cap_pitch"]
        y0 = round(top - b["leading"] + r["dy"] + g["below_text"])
        max_h = g["bottom"] - cap_h - y0
        ims = [Image.open(ROOT / im["file"]).convert("RGB") for im in imgs]
        ars = [im.width / im.height for im in ims]
        avail = g["x1"] - g["x0"] - g["gap"] * (len(ims) - 1)
        h = max(120, min(max_h, avail / sum(ars)))
        ws = [round(h * a) for a in ars]
        if len(ims) == 1:
            xs = [(W - ws[0]) // 2]
        else:
            xs = [g["x0"], g["x1"] - ws[1]]
        d = ImageDraw.Draw(cv)
        for k, (im, spec, x, w) in enumerate(zip(ims, imgs, xs, ws)):
            hh = round(h)
            cv.paste(im.resize((w, hh), Image.LANCZOS), (x, y0))
            d.rectangle((x, y0, x + w - 1, y0 + hh - 1), outline=(70, 70, 70), width=1)
            caps = [t for t in (spec.get("caption_title", ""), spec.get("caption_sub", "")) if t]
            for j, t in enumerate(caps):
                ty = y0 + hh + g["cap_gap"] + j * g["cap_pitch"]
                tx = x if (len(ims) == 1 or k == 0) else x + w - text_width(t, fc)
                put(d, tx, ty, t, fc, 0, (88, 88, 88))
    who = credit_label(page) or credit_label(c)        # 이 장만 출처가 다를 수 있다
    if who:
        cs = S["credit"]
        fc = spec_font(cs)
        s_ = f"©{who}"
        put(d, cs["right"] - text_width(s_, fc), cs["top"], s_, fc, 0, (140, 140, 140))
    return cv


def render_experts(c):
    """전문가 픽 마지막 장: 필진 소개. 배경 사진(장마다 바뀜) + 짙은 음영 위에 반투명 패널, 이름 / 한 줄 소개."""
    cv = Image.new("RGBA", (W, H), (0, 0, 0, 255))
    place(cv, c.get("end_image") or c["cover_image"], (0, 0, W, H))
    shade(cv, 0.55)
    gradient(cv, 0, H, 0.55)
    experts = [e for e in c.get("experts", []) if (e.get("name") or "").strip()][:7]
    f_lab, f_head = font("SemiBold", 24), font("Bold", 50)
    f_name, f_intro = font("Bold", 34), font("Regular", 25)
    px0, px1, pad, row = 110, 970, 44, 96
    n = max(1, len(experts))
    panel_h = pad * 2 + row * n - (row - 52)
    block_h = 40 + 34 + 64 + 56 + panel_h
    top = max(150, (H - 170 - block_h) // 2)
    d = ImageDraw.Draw(cv)
    lab = "S E L E C T E D   B Y"
    put(d, (W - text_width(lab, f_lab)) / 2, top, lab, f_lab, 0, (255, 255, 255, 190))
    head = "이번 픽을 고른 사람들"
    with_shadow(cv, lambda dd, fill: put(dd, (W - text_width(head, f_head, -0.02)) / 2, top + 58, head, f_head, -0.02, fill),
                radius=8, alpha=90)
    y0 = top + 58 + 64 + 56
    box = (px0, y0, px1, y0 + panel_h)                 # 패널 뒤 사진은 흐리게 (유리 느낌), 글씨가 사진에 묻히지 않게
    m = Image.new("L", (W, H), 0)
    ImageDraw.Draw(m).rounded_rectangle(box, radius=28, fill=255)
    cv.paste(cv.filter(ImageFilter.GaussianBlur(22)), (0, 0), m)
    panel = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(panel).rounded_rectangle(box, radius=28, fill=(12, 12, 12, 120), outline=(255, 255, 255, 60), width=1)
    cv.alpha_composite(panel)
    d = ImageDraw.Draw(cv)
    y = y0 + pad
    for k, e in enumerate(experts):
        name, intro = e["name"].strip(), (e.get("intro") or "").strip()
        put(d, px0 + 48, y, name, f_name, -0.01, WHITE)
        if intro:
            while text_width(intro, f_intro) > (px1 - px0) - 96 - text_width(name, f_name) - 40 and len(intro) > 4:
                intro = intro[:-2] + "…"
            put(d, px1 - 48 - text_width(intro, f_intro), y + 7, intro, f_intro, 0, (255, 255, 255, 175))
        if k < len(experts) - 1:
            ly = y + 52 + (row - 52) // 2
            d.line([(px0 + 48, ly), (px1 - 48, ly)], fill=(255, 255, 255, 55), width=1)
        y += row
    if not experts:
        t = "LIFEPLUS TV 필진"
        put(d, (W - text_width(t, f_name)) / 2, y, t, f_name, 0, WHITE)
    logo(cv, 0, S["cover_logo_y"], center=True)
    return cv


def render_curator(cur):
    k = S["curator"]
    cv = paper()
    x0, y0, x1, y1 = k["photo"]
    ph = Image.new("RGBA", (W, H))
    place(ph, cur["photo"], (x0, y0, x1, y1))
    big = Image.new("L", (W * 2, H * 2), 0)            # 원 가장자리를 매끄럽게
    ImageDraw.Draw(big).ellipse((x0 * 2, y0 * 2, x1 * 2, y1 * 2), fill=255)
    cv.paste(ph, (0, 0), big.resize((W, H), Image.LANCZOS))
    d = ImageDraw.Draw(cv)
    lf = font("Bold", k["label_size"])
    lx0, ly0, lx1, ly1 = k["label_box"]
    d.rectangle((lx0, ly0, lx1, ly1), fill=(0, 0, 0))
    d.text(((lx0 + lx1) / 2, (ly0 + ly1) / 2), "Curated by", font=lf, fill=WHITE, anchor="mm")
    put(d, k["x"], k["name_top"], cur["name"], font("Bold", k["name_size"]), -0.01, (0, 0, 0))
    tag, bullets = (cur["bio"].split("\n\n", 1) + [""])[:2]
    top = k["tag_top"]
    for ln in tag.split("\n"):
        put(d, k["x"], top, ln.strip(), font("SemiBold", k["tag_size"]), -0.01, (0, 0, 0))
        top += k["tag_pitch"]
    top = max(top + 52, k["bullet_top"])
    for ln in [x for x in bullets.split("\n") if x.strip()]:
        put(d, k["x"], top, ln.rstrip(), font("Regular", k["bullet_size"]), -0.01, (20, 20, 20))
        top += k["bullet_pitch"]
    nf = font("Regular", k["notice_size"])
    top = k["notice_top"]
    for ln in cur["notice"].split("\n"):
        put(d, k["notice_x"], top, ln, nf, -0.01, (138, 138, 136))
        top += k["notice_pitch"]
    d.line((39, k["rule_y"], W - 42, k["rule_y"]), fill=(154, 154, 152), width=1)
    return cv


# ── 전체 ─────────────────────────────────────────────────────
# 12/23: 사진 여러 장 한 장에 (담당자 요청: 사진 1장, 여러 장을 장마다 리듬감 있게)
# page = {"layout": "full"|"duo"|"trio", "images": [spec, ...], "heading", "body"}
GALLERY = {
    "duo": [(0, 0, 535, 900), (545, 0, W, 900)],
    "trio": [(0, 0, 640, 900), (650, 0, W, 445), (650, 455, W, 900)],
}


def render_spots(c, page):
    """12/23 명소 모음 장: 제목 + 2×2 타일 (사진, 번호, 이름, 한 줄 설명, 타일마다 출처)."""
    cv = paper()
    d = ImageDraw.Draw(cv)
    x0, gap, top = 46, 24, 70
    put(d, x0, top, page["heading"], font("Bold", 56), -0.03, INK)
    if page.get("sub"):
        put(d, x0, top + 84, page["sub"], font("Medium", 32), -0.02, (110, 110, 110))
    tw = (W - 2 * x0 - gap) // 2
    has_addr = any(s.get("addr") for s in page["spots"])
    ih, th, y0 = (350, 150, 238) if has_addr else (372, 118, 238)
    fc, fn, fd, fb = font("Regular", 18), font("Bold", 36), font("Regular", 28), font("Bold", 22)
    for k, s in enumerate(page["spots"][:4]):
        x, y = x0 + (k % 2) * (tw + gap), y0 + (k // 2) * (ih + th + 34)
        place(cv, s["image"], (x, y, x + tw, y + ih))
        d = ImageDraw.Draw(cv)
        num = f"{k + 1:02d}"                           # 번호 배지 (왼쪽 위, 검은 바탕 흰 글씨)
        d.rectangle((x, y, x + 58, y + 44), fill=(20, 20, 20))
        put(d, x + 29 - text_width(num, fb) // 2, y + 13, num, fb, 0, WHITE)
        if s.get("credit"):                            # 출처: 사진 오른쪽 아래, 옅은 그림자
            t = f"©{s['credit']}"
            tx, ty = x + tw - 14 - text_width(t, fc), y + ih - 30
            sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            put(ImageDraw.Draw(sh), tx, ty, t, fc, 0, (0, 0, 0, 210))
            cv.alpha_composite(sh.filter(ImageFilter.GaussianBlur(3)))
            d = ImageDraw.Draw(cv)
            put(d, tx, ty, t, fc, 0, (245, 245, 245))
        put(d, x, y + ih + 26, s["name"], fn, -0.02, INK)
        put(d, x, y + ih + 76, s.get("desc", ""), fd, -0.02, (70, 70, 70))
        if s.get("addr"):                              # 주소: 설명 아래 작게
            put(d, x, y + ih + 118, s["addr"], font("Regular", 22), -0.01, (135, 135, 135))
    return cv


def render_gallery(c, page):
    lay = page["layout"]
    if lay == "spots":
        return render_spots(c, page)
    if lay == "plain":                                 # 12/23: 사진만 1080×1350 으로 꽉 채워 크롭 (글·출처 없음)
        cv = Image.new("RGBA", (W, H), (0, 0, 0, 255))
        place(cv, page["images"][0], (0, 0, W, H))
        who = credit_label(page) or credit_label(c)
        if who:                                        # 출처는 다른 장과 같은 자리 (밝은 사진에서도 보이게 옅은 그림자)
            cs = S["credit"]
            fc = spec_font(cs)
            t = f"©{who}"
            x = cs["right"] - text_width(t, fc)
            sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            put(ImageDraw.Draw(sh), x, cs["top"], t, fc, 0, (0, 0, 0, 200))
            cv.alpha_composite(sh.filter(ImageFilter.GaussianBlur(3)))
            put(ImageDraw.Draw(cv), x, cs["top"], t, fc, 0, (245, 245, 245))
        return cv
    hs, bs = dict(S["heading"]), dict(S["body"], max_lines=3)
    if lay == "full":                                  # 사진 한 장을 꽉 차게, 글은 아래 어둡게 깐 자리에 흰 글씨
        cv = Image.new("RGBA", (W, H), (0, 0, 0, 255))
        place(cv, page["images"][0], (0, 0, W, H))
        n = len(wrap(page.get("body", ""), spec_font(bs), bs["track"], bs["width"])) if page.get("body") else 0
        hs["top"] = 1210 - bs["leading"] * n - 30
        bs["top"] = hs["top"] + 91
        gradient(cv, hs["top"] - 300, hs["top"] - 20, 0.82)
        ink, body_ink, credit_ink = WHITE, (235, 235, 235), (210, 210, 210)
    else:
        cv = paper()
        for spec, box in zip(page["images"], GALLERY[lay]):
            place(cv, spec, box)
        hs["top"], bs["top"] = 948, 1039
        ink, body_ink, credit_ink = INK, (30, 30, 30), (140, 140, 140)
    d = ImageDraw.Draw(cv)
    if page.get("heading"):
        block(d, page["heading"], hs, ink)
    if page.get("body"):
        block(d, page["body"], bs, body_ink)
    who = credit_label(page) or credit_label(c)
    if who:
        cs = S["credit"]
        fc = spec_font(cs)
        t = f"©{who}"
        put(d, cs["right"] - text_width(t, fc), cs["top"], t, fc, 0, credit_ink)
    return cv


def render(content_path, out_dir):
    global BRAND
    c = json.loads(Path(content_path).read_text(encoding="utf-8"))
    BRAND = str(ROOT / c["brand_logo"]) if c.get("brand_logo") else None
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    if c.get("template") == "new":
        slides = [render_cover(c)] + [render_work(c, w) for w in c["works"]]
        if (c.get("design") or {}).get("summary"):     # 12/21: 마지막 작품 다음에 한눈에 보기 장
            slides.append(render_summary(c, c["design"]["summary"]))
        slides.append(render_follow(c))
    elif c.get("template") == "expert":                # 전문가 픽: 커버 + 해설 장 + 마지막 고정 장(배경 사진만 바뀜)
        slides = [render_cover(c)] + [render_expert_page(c, p) for p in c["pages"]]
        slides.append(render_experts(c))
    else:
        slides = [render_cover(c)] + [render_gallery(c, p) if p.get("layout") else render_page(c, p) for p in c["pages"]]
        if c.get("curator"):
            slides.append(render_curator(c["curator"]))
        elif c.get("follow"):                          # 12/11: 보도자료·행사 시안은 PLUS 트라이브 앱 안내 장으로 마무리
            slides.append(render_app_end(c))
    paths = []
    for i, s in enumerate(slides, 1):
        p = out / f"slide_{i:02d}.jpg"
        s.convert("RGB").save(p, quality=93)
        paths.append(p)
    return paths


if __name__ == "__main__":
    for p in render(sys.argv[1], sys.argv[2]):
        print(p)
