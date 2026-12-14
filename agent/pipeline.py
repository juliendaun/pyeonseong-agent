"""편성 에이전트 평가·카드 제작 (맥에서 run_agent.sh 가 실행, Claude 구독 사용)

  01 Gmail 수집 (GitHub, collect.py, 15분마다) → 02 AI 채점(채점 규칙 v0.2)
  → 03 사람 확인: 페이지 버튼(시안 만들기·보류) → 04 '시안 만들기' 누른 것만 카드 제작
  → 05 수정 요청이면 메모 반영해 다시 제작 → 06 담당자가 발행 후 '발행 완료'
맥에서 5분마다 자동 실행된다 (run_agent.sh, launchd). 할 일이 없으면 아무것도 바꾸지 않는다.
"""
import json
import os
import urllib.parse
import re
import sys
import traceback
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import render_cards  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
SETTINGS = yaml.safe_load((ROOT / "config/settings.yaml").read_text(encoding="utf-8"))
SCORING = yaml.safe_load((ROOT / "config/scoring.yaml").read_text(encoding="utf-8"))
TZ = ZoneInfo(SETTINGS["timezone"])


def load(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def save(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")


# ── 판정 (코드에서 결정적으로) ─────────────────────────────────────
def judge(scores, category, bonus, dday):
    """채점 규칙 v0.2 → (총점, 상태, 형식, HOT & NEW 발행 후보 여부, 부족한 축)."""
    sel = SCORING["selection"]
    raw = sum(v["score"] for v in scores.values())
    total = round(raw * SCORING["total_factor"] + sum(b["points"] for b in bonus))
    total = max(0, min(100, total))
    t, s = scores["timeliness"]["score"], scores["save_share"]["score"]
    hot_new = category in ("프리뷰", "알림") and t >= sel["hot_new_pass"] and s >= sel["hot_new_pass"]
    miss = None
    if category in ("프리뷰", "알림") and not hot_new:
        miss = "시의성 부족" if t < sel["hot_new_pass"] else "저장/공유 부족"
    if category in ("회신", "제외"):
        status = "보류"
    else:
        status = "후보" if total >= sel["candidate_total"] else "보류"   # 12/3: 총점 70점 이상만 추천 (화제성만 높은 예외 없음)
    if category in ("회신", "제외"):
        fmt = ""
    elif total >= sel["post_and_story"] or (category == "현장" and dday is not None and 0 <= dday <= 3):
        fmt = "게시물+스토리"
    elif category == "알림" and dday is not None and dday <= 1:
        fmt = "스토리"
    else:
        fmt = "게시물"
    return total, status, fmt, hot_new, miss


def d_day(key_date, today):
    try:
        return (date.fromisoformat(key_date) - today).days
    except (TypeError, ValueError):
        return None


# ── 카드 제작 ─────────────────────────────────────────────────
def check_lengths(d, template="person"):
    """글이 카드 칸을 넘치는지 검사한다. 문제 목록(비어 있으면 통과)."""
    rc, problems = render_cards, []
    if rc.title_lines(d["cover_title"]) > 2:
        problems.append(f"cover_title '{d['cover_title']}' 이 두 줄을 넘습니다. 18자 이내로, 나눌 곳에 쉼표.")
    sb = rc.S["cover_sub"]
    if rc.text_width(sub_line(d, template), rc.spec_font(sb), sb["track"]) > sb["width"]:
        problems.append("cover_sub(커버 아랫줄)가 한 줄을 넘습니다. 더 짧게.")
    if template == "new":
        works = d["works"]
        if not 1 <= len(works) <= 9:
            problems.append(f"works 는 1~9개여야 합니다 (현재 {len(works)}개).")
        for i, w in enumerate(works):
            if rc.n_lines(w["synopsis"], "new_body") > 3:
                problems.append(f"works[{i}].synopsis('{w['title']}')가 3줄을 넘습니다. 110자 안팎으로 줄이세요.")
            if rc.text_width(w["title"], rc.font("Bold", rc.S["new_title"]["min_size"]), -0.035) > 1000:
                problems.append(f"works[{i}].title 이 너무 깁니다.")
        used = [w["image"] for w in works]
    elif template == "expert":
        pages = d["pages"]
        if not 3 <= len(pages) <= 7:
            problems.append(f"pages 는 3~7개여야 합니다 (현재 {len(pages)}개).")
        for i, p in enumerate(pages):
            n, k = len(rc.rich_lines(p["body"], rc.S["ex_body"])), len(p["images"])
            limit = 8 if k >= 2 else 10
            if n > limit:
                problems.append(f"pages[{i}].body 가 {limit}줄을 넘습니다({n}줄). {'230' if k >= 2 else '260'}자 이내로 줄이세요.")
            if not 1 <= k <= 2:
                problems.append(f"pages[{i}].images 는 1~2장이어야 합니다.")
        used = [im["image"] for p in pages for im in p["images"]]
    else:
        pages = d["pages"]
        for i, p in enumerate(pages):
            if rc.n_lines(p["heading"], "heading") > 1:
                problems.append(f"pages[{i}].heading 이 한 줄을 넘습니다. 24자 이내로.")
            if rc.n_lines(p["body"], "body") > 8:
                problems.append(f"pages[{i}].body 가 8줄을 넘습니다. 200자 안팎으로 줄이세요.")
            if i and p["info"]:
                problems.append(f"pages[{i}].info 정보 박스는 첫 장에만 넣습니다.")
        if not 4 <= len(pages) <= 6:
            problems.append(f"pages 는 4~6개여야 합니다 (현재 {len(pages)}개).")
        used = [p["image"] for p in pages]
        if d["cover_image"] in used:
            problems.append(f"커버 사진({d['cover_image']}번)을 내지에 다시 썼습니다. 내지에는 다른 사진을 쓰세요.")
    if len(set(used)) < len(used) and len(used) <= 12:
        problems.append("여러 장에 같은 사진을 썼습니다. 장마다 다른 사진을 쓰세요.")
    return problems


def sub_line(d, template):
    """커버 제목 아래 한 줄: 화제작은 '소개말 《작품명》', 신작 소개는 소개말만."""
    if template in ("new", "expert"):
        return d["cover_sub"]
    return f"{d['cover_sub']} 《{d['work_title']}》" if d["cover_sub"] else f"《{d['work_title']}》"


LOGOS = DATA / "logos"


def logo_file(w, images):
    """작품 장 제목 위 로고: 첨부한 로고면 로고 보관함(data/logos/이름.png)에 저장하고 그 파일을, 이름만 있으면 보관함 파일을 쓴다."""
    from PIL import Image
    label = re.sub(r"[\\/:*?\"<>|]", "", (w.get("logo_label") or "").strip())[:40]
    i = w.get("logo", -1)
    if isinstance(i, int) and 0 <= i < len(images):
        if not label:
            return images[i]
        LOGOS.mkdir(parents=True, exist_ok=True)
        Image.open(ROOT / images[i]).convert("RGBA").save(LOGOS / f"{label}.png")
        return str((LOGOS / f"{label}.png").relative_to(ROOT))
    if label and (LOGOS / f"{label}.png").exists():
        return str((LOGOS / f"{label}.png").relative_to(ROOT))
    return None


def to_render_content(d, images, template="person", curator=True):
    def img(i, focus, zoom=1.0):
        f = (list(focus) + [0.5, 0.4])[:2]
        return {"file": images[i % len(images)], "focus": [min(max(v, 0), 1) for v in f],
                "zoom": min(max(float(zoom or 1.0), 1.0), 2.0)}
    c = {"template": template, "credit": d["credit"], "cover_sub_line": sub_line(d, template),
         "cover_title": d["cover_title"], "cover_image": img(d["cover_image"], d["cover_focus"], d.get("cover_zoom"))}
    if d.get("brand_logo"):
        c["brand_logo"] = d["brand_logo"]
    if template == "expert":
        c["work_title"] = d["work_title"]
        c["end_image"] = img(d["end_image"], d["end_focus"])
        c["experts"] = d.get("experts", [])
        c["pages"] = [{"body": p["body"], "images": [dict(img(im["image"], [0.5, 0.5]), caption_title=im["caption_title"],
                                                           caption_sub=im["caption_sub"]) for im in p["images"][:2]]}
                      for p in d["pages"]]
        return c
    if template == "new":
        works = []
        for w in d["works"]:
            x = {k: w[k] for k in ("title", "kind", "date_text", "platform", "people", "synopsis")}
            x["credit"] = w.get("credit", "")
            lg = logo_file(w, images)
            if lg:
                x["logo"] = {"file": lg}
            x["image"] = img(w["image"], w["focus"], w.get("zoom"))
            if w["image2"] >= 0 and len(images) > 1 and w["image2"] % len(images) != w["image"] % len(images):
                x["image2"] = img(w["image2"], w["focus2"], w.get("zoom2"))
            works.append(x)
        c["works"] = works
    else:
        c["work_title"] = d["work_title"]
        c["pages"] = [{"heading": p["heading"], "body": p["body"], "style": p["style"],
                       "image": img(p["image"], p["focus"], p.get("zoom")), "info": p["info"] if i == 0 else []}
                      for i, p in enumerate(d["pages"])]
        cur = SETTINGS.get("curator")
        if curator and cur and cur.get("name"):            # 12/11: 뉴스레터 시안에는 Curated by(기자) 장을 넣지 않는다
            c["curator"] = dict(cur, photo={"file": cur["photo"], "focus": [0.5, 0.4]})
        else:
            c["follow"] = True                             # 대신 커버 사진 위 '팔로우' 장으로 마무리
    return c


def slides_text(content):
    """본문 다시 쓰기용: 시안에 들어간 글."""
    rows = [content.get("cover_title", ""), content.get("cover_sub_line", "")]
    rows += [f"{p['heading']}: {p['body']}" if p.get("heading") else p["body"] for p in content.get("pages", [])]
    rows += [f"{w['title']} ({w['kind']} | {w['date_text']}): {w['synopsis']}" for w in content.get("works", [])]
    return "\n".join(r for r in rows if r)


def gather(item, siblings):
    """카드 재료: 이 메일과 같은 작품으로 온 다른 메일의 첨부·본문 이미지·링크를 모두 모은다."""
    import web_assets
    mail = load(DATA / "sources" / item["id"] / "mail.json", None)
    mails = [mail] + [m for m in (load(DATA / "sources" / x / "mail.json", None) for x in siblings) if m]
    images = [p for m in mails for p in sorted(m["images"])]           # 1) 첨부 사진
    link_texts = []
    for m in mails:                                                     # 2) 본문 이미지·링크
        if len(images) >= 20:
            break
        got, text = web_assets.collect(m, DATA / "sources" / m["id"], have=len(images), want=20)
        images += [str(Path(p).resolve().relative_to(ROOT)) for p in got]
        if text:
            link_texts.append(text)
    # 가로 사진(스틸 컷)을 앞에, 세로 사진(포스터)을 뒤에 둔다. AI에게는 앞의 12장을 보여 준다.
    from PIL import Image
    def landscape(p):
        try:
            w, h = Image.open(ROOT / p).size
            return w >= h
        except Exception:
            return False
    if item.get("source") == "manual":      # 직접 만들기: 올린 순서 그대로 (신작 소개는 작품 순서), 로고는 뒤에
        images = images[:20] + (mail.get("logos") or [])
    else:
        images = sorted(images, key=lambda p: not landscape(p))[:12]
    # 수정 요청에 첨부한 사진(attach_01.jpg ...)은 항상 맨 뒤에 붙인다 (앞 번호가 바뀌지 않게)
    images += [str(p.relative_to(ROOT)) for p in sorted((DATA / "sources" / item["id"]).glob("attach_*.*"))
               if p.suffix in (".jpg", ".png")]
    if len(mails) > 1:   # 같은 작품의 다른 보도자료 글도 참고로
        link_texts += [f"[같은 작품 다른 메일: {m['subject']}]\n{m['text'][:3000]}" for m in mails[1:3]]
    return mail, images, "\n\n".join(link_texts)


FIXED_TAGS = ["라이프플러스TV", "plus"]


EXPERT_TAGS = ["플러스", "PLUS", "라이프플러스티비", "lifeplustv", "콘텐츠큐레이션"]


def post_text(caption, hashtags, template="person", selected="", curator=True):
    """인스타 본문 완성본: 본문 + Curated by + 해시태그 (샘플 형식).
    전문가 픽: 문단 사이 빈 줄 그대로 + Selected by 전문가들 + 고정 태그 5개 뒤에 주제 태그 (12/10 발행본 형식)."""
    tags = [t.lstrip("#").replace(" ", "") for t in hashtags if t.strip()]
    if template == "expert":
        body = re.sub(r"\n{3,}", "\n\n", caption.strip())
        tags = EXPERT_TAGS + [t for t in tags if t not in EXPERT_TAGS][:16]
        return body + (f"\n\nSelected by {selected}" if selected else "") + "\n\n" + " ".join("#" + t for t in tags)
    tags = [t for t in tags if t not in FIXED_TAGS][:5] + FIXED_TAGS
    cur = SETTINGS.get("curator", {}).get("name", "") if curator else ""
    body = re.sub(r"\n\s*\n+", "\n", caption.strip())     # 문단 사이 빈 줄 없이 줄바꿈 한 번만
    return body + (f"\n🖋️ Curated by {cur}" if cur else "") + "\n" + " ".join("#" + t for t in tags)


def set_caption(card, d, llm, selected="", curator=True):
    card.update({"caption": d["caption"], "hashtags": d["hashtags"], "comment": d["comment"],
                 "post_text": post_text(d["caption"], d["hashtags"], card.get("template", "person"), selected, curator),
                 "caption_v": llm.CAPTION_VERSION})


def fix_curator(item):
    """기본 기자가 아닌 사람이 쓴 칼럼(item['curator_name'])이면 본문의 Curated by 이름을 그 사람으로 쓴다."""
    if item.get("curator_name"):
        item["card"]["post_text"] = re.sub(r"Curated by [^\n]+", "Curated by " + item["curator_name"], item["card"]["post_text"])


def refresh_caption(llm, item):
    """본문 가이드가 바뀌면 시안 사진은 그대로 두고 본문·댓글만 다시 쓴다."""
    mail = load(DATA / "sources" / item["id"] / "mail.json", None)
    content = load(DATA / "drafts" / item["id"] / "content.json", {})
    set_caption(item["card"], llm.caption_only(SETTINGS["model"], mail, item, slides_text(content),
                                               content.get("template", "person")), llm, (mail or {}).get("selected_by", ""),
                wants_curator(item))
    fix_curator(item)


def save_attachments(item, files):
    """수정 요청에 첨부한 사진을 받아 data/sources/<id>/attach_NN.jpg 로 저장. 이번 요청의 첨부 번호 목록을 돌려준다."""
    import decisions
    from io import BytesIO
    from PIL import Image
    src = DATA / "sources" / item["id"]
    src.mkdir(parents=True, exist_ok=True)
    n = len(list(src.glob("attach_*.*")))
    got = []
    for fid in files:
        try:
            im = Image.open(BytesIO(decisions.file(fid)))
            im.load()
        except Exception as e:
            print("  첨부 사진을 받지 못함:", e)
            continue
        n += 1
        if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):   # 로고·아이콘: 투명 배경 그대로
            name = f"attach_{n:02d}.png"
            im.convert("RGBA").save(src / name)
        else:
            name = f"attach_{n:02d}.jpg"
            im.convert("RGB").save(src / name, quality=95)
        got.append(name)
    return got


COVER_KEYS = ("cover_title", "cover_sub", "cover_image", "cover_focus", "cover_zoom", "credit", "end_image", "end_focus",
              "experts")
CAPTION_KEYS = ("caption", "hashtags", "comment")


def content_to_draft(c, images, card=None):
    """draft.json 이 없는 옛 시안: 그림용 content.json 을 AI 초안 형식으로 되돌린다 (수정 요청 때 이전 시안으로 쓰려고).
    없으면 '[N장 수정]' 이 그림용 장을 그대로 섞어 'focus' 오류가 났다 (12/11 듄: 파트 3)."""
    idx = {str(p): i for i, p in enumerate(images)}
    def back(im):
        im = im or {}
        return idx.get(im.get("file"), 0), (im.get("focus") or [0.5, 0.4])[:2], im.get("zoom", 1.0)
    d = {"credit": c.get("credit", ""), "cover_title": c.get("cover_title", ""), "work_title": c.get("work_title", "")}
    sub = c.get("cover_sub_line", "")
    d["cover_sub"] = sub.split(" 《")[0] if " 《" in sub else ("" if sub.startswith("《") else sub)
    d["cover_image"], d["cover_focus"], d["cover_zoom"] = back(c.get("cover_image"))
    if c.get("template", "person") == "person":
        d["pages"] = []
        for p in c.get("pages", []):
            i, f, z = back(p.get("image"))
            d["pages"].append({"heading": p.get("heading", ""), "body": p.get("body", ""), "style": p.get("style", "light"),
                               "image": i, "focus": f, "zoom": z, "info": p.get("info", [])})
    for k in CAPTION_KEYS:
        if card and card.get(k) is not None:
            d[k] = card[k]
    return d


def keep_other_slides(d, prev, template, feedback):
    """'[N장 수정]' 요청이면 요청한 장 말고는 이전 시안 그대로 되돌린다 (AI가 다른 장을 건드려도)."""
    want = {int(n) for n in re.findall(r"\[(\d+)장 수정\]", feedback or "")}
    if not want:
        return
    key = "works" if template == "new" else "pages"
    old, new = prev.get(key) or [], d.get(key) or []
    last = len(old) + 2                                   # 신작 마지막 팔로우 장 (커버 사진을 같이 씀)
    cover_hit = 1 in want or (template in ("new", "expert") and last in want)
    if not re.search(r"본문|캡션|댓글|해시태그|태그", feedback):   # 장만 고칠 때 인스타 본문, 댓글도 그대로
        for k in CAPTION_KEYS:
            if k in prev:
                d[k] = prev[k]
    if not cover_hit:
        for k in COVER_KEYS:
            if k in prev:
                d[k] = prev[k]
    if len(old) == len(new):
        for j in range(len(new)):
            if j + 2 not in want:
                new[j] = old[j]


def apply_cards(d, cards, images):
    """직접 만들기에서 작품별로 지정한 사진, 로고, 출처, 제목은 AI 선택보다 우선한다 (처음 만들 때만)."""
    ix = {p: i for i, p in enumerate(images)}
    for w, c in zip(d.get("works", []), cards):
        ph = [ix[p] for p in c.get("photos", []) if p in ix]
        if len(ph) >= 2:
            w["image2"], w["image"] = ph[0], ph[1]          # 위 / 아래
        elif ph:
            w["image"], w["image2"] = ph[0], -1
        if c.get("logo") in ix:
            w["logo"], w["logo_label"] = ix[c["logo"]], c.get("logo_label", "")
        elif c.get("logo_label"):
            w["logo_label"] = c["logo_label"]
        if c.get("credit"):
            w["credit"] = c["credit"]
        if c.get("title"):
            w["title"] = c["title"]


KEEP_NOTE = "[보관]"      # 페이지의 '보관' 버튼: 보류 + 이 표시 (보류 사유가 아니라 보관함으로 옮긴 것)


def keep_version(item, why=""):
    """수정으로 다시 그리기 직전에 지금 시안을 data/drafts/<id>/versions/<n>/ 에 남긴다 (페이지 '이전 버전')."""
    import shutil
    card, out = item.get("card"), DATA / "drafts" / item["id"]
    slides = sorted(out.glob("slide_*.jpg"))
    olds = item.setdefault("card_versions", [])
    if not card or not slides or any(v["created_at"] == card.get("created_at") for v in olds):
        return                                   # 다시 시도할 때 같은 버전을 두 번 남기지 않는다
    n = max([v["n"] for v in olds], default=0) + 1
    dst = out / "versions" / str(n)
    dst.mkdir(parents=True, exist_ok=True)
    for f in slides + [out / "content.json", out / "draft.json"]:
        if f.exists():
            shutil.copy2(f, dst / f.name)
    olds.append({"n": n, "created_at": card.get("created_at"),
                 "slides": [str(Path("data") / (dst / f.name).relative_to(DATA)) for f in slides],
                 "post_text": card.get("post_text", ""), "comment": card.get("comment", ""),
                 "why": why.split("\n[이번 요청에 첨부한 사진 파일]")[0][:300]})
    print(f"이전 버전 {n} 보관:", item["title"])


def make_card(llm, item, feedback=None, siblings=(), files=()):
    got = []
    if feedback and files:
        got = save_attachments(item, files)
        if got:
            feedback += ("\n[이번 요청에 첨부한 사진 파일] " + ", ".join(got)
                         + " (요청 글의 '첨부 1번'이 맨 앞 파일. 요청한 자리에 반드시 이 사진을 쓰세요)")
    mail, images, link_text = gather(item, siblings)
    if not images:
        item["card_error"] = ("메일 첨부, 본문 이미지, 링크된 페이지 어디에서도 쓸 수 있는 사진(가로·세로 600px 이상)을 찾지 못했습니다. "
                              "사진이 로그인해야 받는 다운로드 사이트에만 있으면 받아서 메일함에 다시 보내 주세요.")
        return
    paths = [ROOT / p for p in images]
    template = item.get("template") or "person"
    out = DATA / "drafts" / item["id"]
    # 수정 요청이면 이전 시안을 같이 주어, 요청한 부분만 고치고 나머지는 그대로 두게 한다
    prev = load(out / "draft.json", None) if feedback else None
    if feedback and prev is None and (out / "content.json").exists():
        old = load(out / "content.json", None)
        prev = content_to_draft(old, images, item.get("card")) if old and old.get("template", "person") == "person" else old
    d = llm.draft(SETTINGS["model"], mail, item, paths, feedback, link_text, template, prev)
    problems = check_lengths(d, template)
    if problems:   # 넘치는 글은 한 번 고쳐 쓰게 한다
        reply = d.get("feedback_reply", [])
        d = llm.draft(SETTINGS["model"], mail, item, paths,
                      "\n".join(([feedback] if feedback else []) + problems), link_text, template, d)
        if feedback and not d.get("feedback_reply"):
            d["feedback_reply"] = reply
    if feedback and prev:
        keep_other_slides(d, prev, template, feedback)
    if template == "new" and not feedback and mail.get("cards"):
        apply_cards(d, mail["cards"], images)
    # 하단 로고(LIFEPLUS TV 자리)를 바꾸는 요청: AI를 거치지 않고 첨부 파일을 그대로 쓴다. 한 번 바꾸면 다음 수정에도 유지
    # 완성본 이미지로 통째로 바꾼 장의 로고 요청은 그 장에만 (커버 로고는 건드리지 않는다)
    d["slide_logo"] = dict((prev or {}).get("slide_logo") or {})
    m = re.search(r"\[하단 로고\] 첨부 (\d+)번", feedback or "")
    sn = re.search(r"\[(\d+)장 수정\]", feedback or "")
    sn = sn.group(1) if sn else ""
    if sn in ((prev or {}).get("slide_images") or {}) and "로고" in feedback and "[장 통째로]" not in feedback:
        ok = m and 0 < int(m.group(1)) <= len(got)
        d["slide_logo"][sn] = f"data/sources/{item['id']}/{got[int(m.group(1)) - 1]}" if ok else "default"
        d["feedback_reply"] = [{"request": f"{sn}장 하단 로고 바꾸기", "done": True,
                                "how": "원래 로고를 지우고 커버와 같은 크기, 같은 자리에 넣었습니다."}]
        m = None
    if m and 0 < int(m.group(1)) <= len(got):
        d["brand_logo"] = f"data/sources/{item['id']}/{got[int(m.group(1)) - 1]}"
    elif prev and prev.get("brand_logo"):
        d["brand_logo"] = prev["brand_logo"]
    # 장 통째로 바꾸기: 담당자가 완성본 이미지를 주면 그 장은 그리지 않고 그 이미지를 그대로 쓴다. 다음 수정에도 유지
    d["slide_images"] = dict((prev or {}).get("slide_images") or {})
    m = re.search(r"\[(\d+)장 수정\][\s\S]*?\[장 통째로\] 첨부 (\d+)번", feedback or "")
    if m and 0 < int(m.group(2)) <= len(got):
        d["slide_images"][m.group(1)] = f"data/sources/{item['id']}/{got[int(m.group(2)) - 1]}"
        d["slide_logo"].pop(m.group(1), None)
    keep_version(item, feedback or "")
    for old in out.glob("slide_*.jpg"):
        old.unlink()
    save(out / "content.json", to_render_content(d, images, template, wants_curator(item)))
    save(out / "draft.json", d)
    slides = render_cards.render(out / "content.json", out)
    apply_slide_images(out, slides)
    item["card"] = {
        "template": template,
        "template_v": llm.TEMPLATE_VERSION,
        "slides": [str(Path("data") / p.relative_to(DATA)) for p in slides],
        "outside_facts": d["outside_facts"],
        "checks": d["checks"],
        "warnings": check_lengths(d, template),
        "feedback": feedback or "",
        "feedback_reply": d.get("feedback_reply", []) if feedback else [],
        "n_photos": len(images),
        "created_at": datetime.now(TZ).isoformat(timespec="seconds"),
    }
    selected = mail.get("selected_by") or ", ".join(e["name"] for e in d.get("experts", []) if e.get("name"))
    set_caption(item["card"], d, llm, selected, wants_curator(item))
    fix_curator(item)
    if item.get("source") == "manual":   # 직접 만들기는 제목 칸이 없다: AI가 지은 이름으로 목록 제목을 바꾼다
        item["title"] = d.get("work_title") or d["cover_title"].replace(",", "").strip()
    item.pop("card_error", None)
    item.pop("card_error_at", None)


def apply_slide_images(out, slides):
    """draft.json 의 slide_images {장 번호: 이미지}: 그 장을 완성본 이미지로 바꿔 끼운다 (1080×1350 에 꽉 차게)."""
    from PIL import Image, ImageOps
    dr = load(out / "draft.json", None) or {}
    over, logos = dr.get("slide_images") or {}, dr.get("slide_logo") or {}
    for n, src in over.items():
        i = int(n) - 1
        if not (0 <= i < len(slides)) or not (ROOT / src).exists():
            continue
        im = Image.open(ROOT / src).convert("RGBA")
        bg = Image.new("RGBA", im.size, (255, 255, 255, 255)); bg.alpha_composite(im)
        im = ImageOps.fit(bg.convert("RGB"), (1080, 1350), Image.LANCZOS)
        if n in logos:
            im = render_cards.swap_bottom_logo(im, None if logos[n] == "default" else ROOT / logos[n])
        im.save(slides[i], quality=95)
        print(f"{n}장은 담당자가 준 완성본 이미지로 바꿔 끼움")


def rerender(item):
    """템플릿(그림 틀)이 바뀌었을 때: AI를 다시 부르지 않고 저장된 content.json 으로 장만 다시 그린다."""
    import llm
    out = DATA / "drafts" / item["id"]
    if not (out / "content.json").exists():
        return
    try:
        for old in out.glob("slide_*.jpg"):
            old.unlink()
        slides = render_cards.render(out / "content.json", out)
        apply_slide_images(out, slides)
        item["card"].update({"template_v": llm.TEMPLATE_VERSION,
                             "slides": [str(Path("data") / p.relative_to(DATA)) for p in slides],
                             "created_at": datetime.now(TZ).isoformat(timespec="seconds")})
        print("새 그림 틀로 다시 그림:", item["title"])
    except Exception:
        traceback.print_exc()


def drop_slide(item, n):
    """[N장 삭제]: AI를 부르지 않고 그 장(내지)만 빼고 다시 그린다. 커버, 마지막 고정 장은 빼지 않는다."""
    out = DATA / "drafts" / item["id"]
    content, draft = load(out / "content.json", None), load(out / "draft.json", None)
    if not content:
        return False
    key = "works" if content.get("template") == "new" else "pages"
    j = n - 2                                           # 1장=커버, 2장=첫 내지
    lst = content.get(key) or []
    if not (0 <= j < len(lst)) or len(lst) <= 1:
        return False
    keep_version(item, f"{n}장 빼기")
    lst.pop(j)
    save(out / "content.json", content)
    if draft and len(draft.get(key) or []) == len(lst) + 1:
        draft[key].pop(j)
        save(out / "draft.json", draft)
    for old in out.glob("slide_*.jpg"):
        old.unlink()
    slides = render_cards.render(out / "content.json", out)
    apply_slide_images(out, slides)
    item["card"].update({"slides": [str(Path("data") / p.relative_to(DATA)) for p in slides],
                         "created_at": datetime.now(TZ).isoformat(timespec="seconds"), "card_error": ""})
    item.pop("card_error", None)
    print(f"{n}장 빼고 다시 그림:", item["title"])
    return True


def wants_curator(item):
    """기자(Curated by) 장은 트라이브 시안에만. 뉴스레터, 행사 시안에는 넣지 않는다 (12/11)."""
    return item.get("source") == "manual" and item.get("kind") != "행사"


def strip_curator(item):
    """12/11: 이미 만든 뉴스레터 시안에서 Curated by(기자) 장과 본문 끝 Curated by 줄을 뺀다.
    만든 시각(created_at)은 그대로 둬서 PO 컨펌 상태가 흔들리지 않게 하고, 이미지 새로고침용 v 만 바꾼다."""
    out = DATA / "drafts" / item["id"]
    content = load(out / "content.json", None)
    card = item["card"]
    try:
        if content and content.get("template", "person") == "person":
            content.pop("curator", None)
            content["follow"] = True
            save(out / "content.json", content)
            for old in out.glob("slide_*.jpg"):
                old.unlink()
            slides = render_cards.render(out / "content.json", out)
            apply_slide_images(out, slides)
            card["slides"] = [str(Path("data") / p.relative_to(DATA)) for p in slides]
        if card.get("caption"):
            card["post_text"] = post_text(card["caption"], card.get("hashtags", []), card.get("template", "person"), "", False)
        card.update({"no_curator": True, "follow_end": True, "app_end": 5, "v": datetime.now(TZ).isoformat(timespec="seconds")})
        print("기자 장 대신 팔로우 장으로 다시 그림:", item["title"])
    except Exception:
        traceback.print_exc()


# ── 메인 ───────────────────────────────────────────────────────
BATCH = 5   # 한 번의 Claude 호출로 평가할 메일 수 (구독 사용량 절약)


def ts(s):
    """ISO 시각 문자열 → 비교 가능한 datetime (버튼 기록은 UTC 'Z', 카드는 한국 시각)."""
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return datetime.min.replace(tzinfo=TZ)


def is_kept(it):
    d = it.get("decision") or {}
    return d.get("action") == "hold" and d.get("note") == KEEP_NOTE


def coach_ready(it):
    """코치가 평가할 시안: 완성된 뉴스레터, 행사 시안. 엠바고가 확인되지 않은 것은 뺀다."""
    if not it.get("card") or it.get("status") != "검수":
        return False
    if it.get("source") == "manual" and not (it.get("kind") == "행사" or (it.get("title") or "").startswith("행사 /")):
        return False
    return not any(k.get("item") == "엠바고" and k.get("result") != "통과" for k in it["card"].get("checks") or [])


def apply_decision(it, hist):
    """페이지 버튼 기록 → 상태. 카드를 (다시) 만들어야 하면 (True, 피드백) 을 돌려준다."""
    if not hist and is_kept(it):                 # 버튼 기록은 180일 뒤 정리되지만 보관함은 그대로 둔다
        hist = [it["decision"]]
    it["decision"] = hist[-1] if hist else None
    # 되돌리기: 되돌린 기록과 짝을 지워, 그 앞의 상태로 돌아간다 (되돌리기를 연달아 눌러도 한 단계씩)
    i = len(hist) - 1
    while i >= 0 and hist[i]["action"] == "undo":
        i -= 2
    last = hist[i] if i >= 0 else None
    a = last["action"] if last else None
    card = it.get("card")
    it.pop("planner_note", None)
    it.pop("prod", None)
    if a in ("make", "redo"):
        it["status"] = "검수" if card else "제작"
        retry_ok = not it.get("card_error") or ts(it.get("card_error_at")) < ts(last["at"])
        if a == "make" and not card and retry_ok:
            return True, None
        if a == "redo" and (not card or ts(card["created_at"]) < ts(last["at"])) and retry_ok:
            it["status"] = "제작"
            return True, last["note"] or "전체적으로 다시 써 주세요"
    elif a == "hold":
        it["status"] = "보류"
        it["planner_note"] = last["note"]
    elif a == "published":
        it["status"] = "발행"
        ig = (card or {}).get("ig") or {}
        it["prod"] = {"발행일": ts(last["at"]).astimezone(TZ).date().isoformat(),
                      "게시물 링크": last["link"] or ig.get("permalink", "")}
    elif card and it.get("source") == "manual":   # 직접 만든 시안은 되돌려도 시안 탭에 남는다
        it["status"] = "검수"
    else:
        it["status"] = it["ai_status"]
    return False, None


def ingest_manual(decisions, meta, now):
    """직접 만들기 자료 → data/sources/<id>/mail.json (뉴스레터 메일과 같은 모양) + 소재 한 건."""
    import web_assets
    mid = meta["id"]
    src = DATA / "sources" / mid
    text = decisions.file(meta["text_file"]).decode("utf-8", "ignore") if meta.get("text_file") else ""
    # 전문가 픽: 앱스 스크립트가 아는 템플릿이 아니라서 글 끝 표시로 받는다 (<<TEMPLATE>>expert, <<SELECTED>>이름들)
    selected, tpl = "", meta.get("template")
    # 자료 파일(PDF, 한글, 워드): 페이지가 글 맨 끝에 <<DOCS>>{"파일 번호": "파일 이름"} 으로 적어 보낸다
    docs = {}
    if "<<DOCS>>" in text:
        text, raw = text.rsplit("<<DOCS>>", 1)
        try:
            docs = {int(k): v for k, v in json.loads(raw).items()}
        except ValueError:
            docs = {}
    for tag in ("<<TEMPLATE>>", "<<SELECTED>>"):          # 페이지가 글 맨 끝에 '…<<SELECTED>>이름<<TEMPLATE>>expert' 순서로 붙인다
        if tag in text:
            text, val = text.rsplit(tag, 1)
            val = val.strip()
            if tag == "<<SELECTED>>":
                selected = val
            elif val == "expert":
                tpl = "expert"
    # 신작 '작품별로 나눠 넣기': 글 끝 <<CARDS>> 에 작품마다 몇 번째 파일이 사진, 로고인지 적혀 온다
    cards = []
    if "<<CARDS>>" in text:
        text, raw = text.split("<<CARDS>>", 1)
        try:
            cards = json.loads(raw)
        except ValueError:
            cards = []
    logo_idx = {c["logo"] for c in cards if isinstance(c.get("logo"), int)}
    images, logos, seen, by_idx = [], [], set(), {}
    from io import BytesIO
    from PIL import Image
    doc_texts, doc_imgs = [], []
    for k, fid in enumerate(meta.get("files", [])):
        data = decisions.file(fid)
        if k in docs:                           # 문서: 글은 본문에 붙이고, 안에 든 사진은 올린 사진 뒤에 쓴다
            import docs_extract
            t, ims = docs_extract.extract(data, docs[k])
            print(f"자료 파일 {docs[k]}: 글 {len(t)}자, 사진 {len(ims)}장")
            if t.strip():
                doc_texts.append(f"[첨부 자료: {docs[k]}]\n{t.strip()}")
            doc_imgs += ims
            continue
        if k in logo_idx:                       # 로고·앱 아이콘: 작아도, 투명 배경이어도 그대로
            try:
                im = Image.open(BytesIO(data))
                im.load()
            except Exception:
                continue
            p = src / f"logo_{len(logos) + 1:02d}.png"
            src.mkdir(parents=True, exist_ok=True)
            im.convert("RGBA").save(p)
            logos.append(str(p.relative_to(ROOT)))
            by_idx[k] = logos[-1]
            continue
        p = web_assets._save(data, src, len(images) + 1, seen)
        if p:
            p = p.rename(src / f"img_{len(images) + 1:02d}.jpg")
            images.append(str(p.relative_to(ROOT)))
            by_idx[k] = images[-1]
    for data in doc_imgs:
        p = web_assets._save(data, src, len(images) + 1, seen)
        if p:
            p = p.rename(src / f"img_{len(images) + 1:02d}.jpg")
            images.append(str(p.relative_to(ROOT)))
    if doc_texts:
        text = (text.strip() + "\n\n" + "\n\n".join(doc_texts)).strip()
    cards = [{"title": c.get("title", ""), "text": c.get("text", ""), "credit": c.get("credit", ""),
              "logo_label": c.get("logo_label", ""), "photos": [by_idx[i] for i in c.get("photos", []) if i in by_idx],
              "logo": by_idx.get(c.get("logo"))} for c in cards]
    if cards:
        rows = ["[작품별 구성: works 는 이 순서와 개수 그대로 만듭니다. 사진, 로고, 출처는 적힌 대로 씁니다]"]
        for j, c in enumerate(cards, 1):
            rows.append(f"작품 {j}: {c['title'] or '(제목은 글에서 찾기)'}"
                        + (f" / 사진 {', '.join(Path(p).name for p in c['photos'])}" if c["photos"] else "")
                        + (f" / 로고 {Path(c['logo']).name} (이름 {c['logo_label'] or '없음'})" if c["logo"] else
                           (f" / 로고 이름 {c['logo_label']}" if c["logo_label"] else ""))
                        + (f" / 출처 {c['credit']}" if c["credit"] else "")
                        + (f"\n  글: {c['text']}" if c["text"] else ""))
        text = "\n".join(rows) + "\n\n" + text.strip()
    if meta.get("note"):
        text = f"[담당자 요청] {meta['note']}\n\n{text}"
    save(src / "mail.json", {
        "id": mid, "subject": meta["title"], "sender": "직접 만들기" + (f" ({meta['who']})" if meta.get("who") else ""),
        "received_at": meta["at"], "text": text[:30000], "images": images, "image_urls": [],
        "logos": logos, "cards": cards, "selected_by": selected,
        "links": [{"url": u, "text": "직접 넣은 자료 링크"} for u in meta.get("links", []) if u.startswith("http")],
    })
    return {
        "id": mid, "source": "manual", "subject": meta["title"], "sender": "직접 만들기",
        "received_at": meta["at"], "n_images": len(images), "n_web": len(meta.get("links", [])),
        "scored_at": now.isoformat(timespec="minutes"), "rules_version": SCORING["version"],
        "category": "직접", "kind": meta.get("kind") or "기타", "title": meta["title"],
        "publisher": meta.get("credit") or "", "key_date": meta.get("date") or "",
        "key_date_type": meta.get("date_type") or ("행사" if meta.get("date") else "없음"),
        "end_date": "", "deadline": "", "venue": "", "summary": meta.get("note") or "",
        "reason": "직접 넣은 자료", "scores": {}, "bonus": [], "total": 0,
        "ai_status": "직접", "status": "제작", "format": "", "hot_new": False, "miss": None,
        "template": tpl if tpl in ("new", "person", "expert") else "person",
    }


IG_NOTE = "[인스타 발행]"      # 페이지 '발행하기'를 링크 없이 누르면 이 메모로 기록된다


def ig_todo(items):
    """'발행하기'를 눌렀는데 아직 인스타에 안 올린 시안 (실패 뒤 같은 요청은 다시 시도하지 않는다)."""
    out = []
    for it in items.values():
        d, c = it.get("decision") or {}, it.get("card")
        if (it.get("status") == "발행" and c and not c.get("ig") and d.get("note") == IG_NOTE
                and ts(c.get("ig_error_at")) < ts(d["at"])):
            out.append(it)
    return out


def post_instagram(it, now):
    """시안을 인스타그램에 올린다. 같은 요청으로 두 번 올라가지 않도록 시도 기록(logs/ig_<id>.json)을 먼저 남긴다.
    올렸으면 True, 아직 페이지에 사진이 안 올라가 다음 실행에 할 것이면 None, 실패면 False."""
    import instagram
    import urllib.request
    c, d = it["card"], it["decision"]
    def fail(msg):
        c["ig_error"], c["ig_error_at"] = msg, now.isoformat(timespec="seconds")
        print("  인스타 발행 실패:", msg)
        return False
    if not instagram.configured():
        return fail("인스타그램 연결 전이에요 (토큰 설정 필요)")
    mark = ROOT / "logs" / f"ig_{it['id']}.json"
    if mark.exists() and load(mark, {}).get("at") == d["at"]:
        return fail("지난번 올리기가 중간에 끊겼어요. 인스타그램에 올라갔는지 먼저 확인해 주세요")
    # 페이지(GitHub Pages)에 지금 시안 사진이 올라가 있어야 인스타가 가져갈 수 있다
    base = SETTINGS["page_url"].rstrip("/") + "/"
    v = urllib.parse.quote(c["created_at"])
    urls = [f"{base}{p}?v={v}" for p in c["slides"]]
    for p, u in zip(c["slides"], urls):
        try:
            with urllib.request.urlopen(urllib.request.Request(u, method="HEAD"), timeout=20) as r:
                ok = int(r.headers.get("Content-Length") or -1) == (ROOT / p).stat().st_size
        except Exception:
            ok = False
        if not ok:
            if now - ts(d["at"]) > timedelta(minutes=15):
                return fail("페이지에 시안 사진이 올라가지 않아 인스타로 보낼 수 없어요")
            print("  페이지에 사진이 아직 안 올라감, 다음 실행에 올림:", it["title"])
            return None
    mark.parent.mkdir(exist_ok=True)
    save(mark, {"at": d["at"]})
    try:
        res = instagram.publish(urls, c.get("post_text") or c.get("caption", ""), c.get("comment", ""))
    except instagram.IGError as e:      # 게시 전 단계에서 멈춘 것이라 올라가지 않았다
        mark.unlink(missing_ok=True)
        return fail(str(e)[:200])
    c["ig"] = dict(res, at=now.isoformat(timespec="seconds"))
    c.pop("ig_error", None)
    c.pop("ig_error_at", None)
    it.setdefault("prod", {})["게시물 링크"] = res.get("permalink", "")
    mark.unlink(missing_ok=True)
    print("  인스타 발행 완료:", it["title"], res.get("permalink", ""))
    return True


def build_out(items, now, today):
    """페이지가 읽는 items.json 내용 (오래된 항목 정리, 날짜 빠른 순)."""
    cutoff = (now - timedelta(days=SETTINGS["keep_days"])).isoformat()
    keep = [it for it in items.values() if it["received_at"] >= cutoff or is_kept(it)]   # 보관함은 기간이 지나도 남긴다
    for it in keep:
        it["d_day"] = d_day(it["key_date"], today)
    keep.sort(key=lambda x: (x["key_date"] or "9999", -x["total"]))
    return keep, {
        "content_type": "취재·소재",
        "scoring": {k: {"key": v["key"]} for k, v in SCORING["axes"].items()},
        "axis_pass": SCORING["selection"]["hot_new_pass"],
        "scale_max": SCORING["scale"]["max"],
        "same_publisher_gap_days": SCORING["selection"]["same_publisher_gap_days"],
        "hold_reasons": SCORING["feedback"]["hold_reasons"],
        "items": keep,
    }


def publish_now(items, now, today, msg):
    """시안 하나가 끝날 때마다 바로 페이지에 올린다 (여러 건을 요청해도 하나씩 먼저 보이게)."""
    import subprocess
    _, out = build_out(items, now, today)
    save(DATA / "items.json", dict({"generated_at": datetime.now(TZ).isoformat(timespec="minutes")}, **out))
    git = lambda *a: subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True)
    git("add", "data/items.json", "data/drafts")
    if git("diff", "--cached", "--quiet").returncode:
        git("commit", "-q", "-m", f"시안 완성: {msg}")
        if git("pull", "--rebase", "--autostash", "-q").returncode == 0 and git("push", "-q").returncode == 0:
            print("  페이지에 먼저 올림:", msg)


def main():
    import decisions
    import llm

    now = datetime.now(TZ)
    today = now.date()
    db = load(DATA / "items.json", {"items": []})
    before = json.dumps({k: v for k, v in db.items() if k != "generated_at"}, ensure_ascii=False, sort_keys=True)
    items = {it["id"]: it for it in db["items"]}
    inbox = load(DATA / "inbox.json", {"pending": []})      # GitHub(수집)만 쓰는 파일
    scored = load(DATA / "scored.json", {"ids": []})         # 맥(채점)만 쓰는 파일
    done = set(scored["ids"])

    try:
        dec, manual = decisions.fetch_all()
    except Exception as e:
        print("버튼 기록을 읽지 못함(이번에는 건너뜀):", e)
        dec, manual = None, {}
    # 직접 만들기: 페이지에서 넣은 글·사진·링크를 소재로 만든다 (채점 없이 바로 시안)
    for mid, meta in manual.items():
        # 보관 기간이 지나 정리된 자료는 다시 받지 않는다 (버튼 기록에는 남아 있어서 매번 새 자료로 보인다)
        if mid not in items and ts(meta.get("at")) >= now - timedelta(days=SETTINGS["keep_days"]):
            try:
                items[mid] = ingest_manual(decisions, meta, now)
                print("직접 자료 받음:", meta["title"])
            except Exception:
                traceback.print_exc()
    # 12/3 기준: 추천은 총점만 본다. 이미 채점한 소재도 저장된 총점으로 다시 판정 (AI 재채점 없음)
    for it in items.values():
        if it.get("scores") and not it.get("not_news") and it.get("category") not in ("회신", "제외", "직접"):
            it["ai_status"] = "후보" if it["total"] >= SCORING["selection"]["candidate_total"] else "보류"
    holds = [{"title": items[i]["title"], "reason": h[-1]["note"]}
             for i, h in (dec or {}).items() if i in items and h and h[-1]["action"] == "hold" and h[-1]["note"]
             and h[-1]["note"] not in ("[삭제]", KEEP_NOTE)]       # 페이지의 '시안 삭제', '보관'은 보류 사유가 아니다

    # 03~05) 페이지 버튼 → 상태, '시안 만들기'·'수정 요청'이면 카드 제작 (사람이 기다리므로 채점보다 먼저)
    failed, stop, made = 0, False, 0
    if dec is not None:
        todo = []
        for it in items.values():
            if "'focus'" in (it.get("card_error") or ""):    # 12/11: draft.json 없던 옛 시안 수정 실패 → 고쳤으니 한 번 다시
                it.pop("card_error", None); it.pop("card_error_at", None)
            need, fb = apply_decision(it, dec.get(it["id"], []))
            if need:
                todo.append((it, fb))
            elif (it.get("card") and it["status"] == "검수" and not it.get("card_error")
                  and it["card"].get("template_v") != llm.TEMPLATE_VERSION):
                rerender(it)                 # 그림 틀만 바뀌었으면 글과 사진 선택은 그대로 두고 다시 그리기만 한다
            elif (it.get("card") and it["status"] == "검수" and not it.get("card_error")
                  and (it.get("source") != "manual" or it.get("kind") == "행사")
                  and it["card"].get("app_end") != 5):
                strip_curator(it)
        todo.sort(key=lambda x: x[0].get("card") is not None and x[1] is None and
                  x[0]["status"] == "검수")      # 사람이 누른 요청(시안 만들기·수정 요청)을 먼저
        for it, fb in todo:
            if stop:
                break
            print("카드 제작:", it["title"], "(수정 요청 반영)" if fb else "")
            decisions.heartbeat(f"카드 시안 만드는 중: {it['title']}")
            key = (re.sub(r"[\W_]+", "", it["title"]).lower(), it["kind"])
            sibs = [x["id"] for x in items.values() if x["id"] != it["id"] and not x.get("not_news")
                    and (re.sub(r"[\W_]+", "", x["title"]).lower(), x["kind"]) == key]
            try:
                m = re.fullmatch(r"\[(\d+)장 삭제\]", (fb or "").strip())
                if m and it.get("card"):                 # 장 하나 빼기는 AI 없이 바로
                    if not drop_slide(it, int(m.group(1))):   # 뺄 수 없는 장이면 다시 시도하지 않게 표시만
                        it["card_error"], it["card_error_at"] = "그 장은 뺄 수 없어요 (커버, 마지막 장, 남은 내지 1장)", now.isoformat(timespec="seconds")
                    it["status"] = "검수"
                    made += 1
                    continue
                files = ((it.get("decision") or {}).get("files") or []) if fb else []
                make_card(llm, it, fb, sibs, files)
                made += 1
                if it.get("card"):
                    it["status"] = "검수"
                    if made < len(todo):          # 뒤에 더 만들 것이 있으면 이것부터 페이지에 올린다
                        publish_now(items, now, today, it["title"])
                else:
                    it["card_error_at"] = now.isoformat(timespec="seconds")
            except llm.UsageLimit:
                print("Claude 사용량 한도: 카드는 다음 실행 때 만듭니다.")
                stop = True
                break
            except Exception as e:
                traceback.print_exc()
                it["card_error"] = f"카드 제작 실패: {e}"
                it["card_error_at"] = datetime.now(TZ).isoformat(timespec="seconds")

    # '발행하기' → 인스타그램에 바로 올리기 (올리면 곧바로 페이지에 반영)
    if dec is not None:
        for it in ig_todo(items):
            print("인스타 발행:", it["title"])
            decisions.heartbeat(f"인스타에 올리는 중: {it['title']}")
            try:
                if post_instagram(it, now) is not None:
                    publish_now(items, now, today, f"인스타 발행 {it['title']}")
            except Exception as e:
                traceback.print_exc()
                it["card"]["ig_error"] = f"인스타 발행 중 오류 (인스타그램에 올라갔는지 먼저 확인해 주세요): {e}"[:200]
                it["card"]["ig_error_at"] = now.isoformat(timespec="seconds")

    # 01~02) 수집된 메일 → AI 채점
    pending = [x for x in inbox["pending"] if x not in done]
    # 채점 기준이 바뀌면 이미 채점한 소재도 새 기준으로 다시 채점한다 (시안·버튼 기록은 그대로)
    redo = [i for i, it in items.items() if it.get("rules_version") != SCORING["version"]
            and it.get("source") != "manual"
            and (DATA / "sources" / i / "mail.json").exists() and i not in pending]
    pending += redo
    if made or stop:     # 사람이 기다리는 시안을 먼저 페이지에 올리고, 채점은 다음 실행(1분 뒤)에 한다
        pending = []
    if pending:
        print(f"평가 대기 {len(pending)}통")
        decisions.heartbeat(f"메일 {len(pending)}통 채점 중")
    for i in range(0, len(pending), BATCH):
        ids = pending[i:i + BATCH]
        mails = [m for m in (load(DATA / "sources" / x / "mail.json", None) for x in ids) if m]
        try:
            results = llm.score_batch(SETTINGS["model"], SCORING, today.isoformat(), mails, holds)
        except llm.UsageLimit as e:
            print("Claude 사용량 한도: 남은 메일은 다음 실행 때 평가합니다.", str(e)[:200])
            stop = True
            break
        except Exception:
            traceback.print_exc()
            failed += len(ids)
            continue
        for m in mails:
            s = results.get(m["id"])
            if s is None:
                failed += 1
                continue
            done.add(m["id"])
            prev = items.get(m["id"], {})
            base = {"id": m["id"], "source": "gmail", "subject": m["subject"], "sender": m["sender"],
                    "received_at": m["received_at"] or now.isoformat(), "n_images": len(m["images"]),
                    "n_web": len(m.get("image_urls", [])) + len(m.get("links", [])),
                    "scored_at": now.isoformat(timespec="minutes"), "rules_version": SCORING["version"],
                    **{k: prev[k] for k in ("card", "card_versions", "card_error", "card_error_at", "decision") if k in prev}}
            if not s["is_culture_news"]:      # 보도자료가 아닌 메일도 '제외'로 남겨 메일함과 맞춰 본다
                items[m["id"]] = dict(base, category="제외", kind="기타", title=m["subject"][:60],
                                      publisher=s["publisher"], key_date="", key_date_type="없음", end_date="",
                                      deadline="", venue="", summary=s["summary"],
                                      reason=s["reason"] or "보도자료가 아닌 메일",
                                      scores={}, bonus=[], total=0, ai_status="보류", status="보류",
                                      format="", hot_new=False, miss=None, not_news=True)
                continue
            for v in s["scores"].values():
                v["score"] = max(0, min(25, int(v["score"])))
            dd = d_day(s["key_date"], today)
            total, status, fmt, hot_new, miss = judge(s["scores"], s["category"], s["bonus"], dd)
            items[m["id"]] = dict(base,
                category=s["category"], kind=s["kind"], title=s["title"], publisher=s["publisher"],
                key_date=s["key_date"], key_date_type=s["key_date_type"], end_date=s["end_date"],
                deadline=s["deadline"], venue=s["venue"], summary=s["summary"], reason=s["reason"],
                scores=s["scores"], bonus=s["bonus"], total=total, ai_status=status,
                status=status, format=fmt, hot_new=hot_new, miss=miss)
        print(f"  평가 {min(i + BATCH, len(pending))}/{len(pending)}")
        scored["ids"] = sorted(done)
        save(DATA / "scored.json", scored)            # 중간에 멈춰도 진행분은 남긴다

    # 날짜·D-day·쉼표가 들어가거나 긴 옛 '이유' 는 핵심만 짚은 한 문장으로 다시 쓴다 (한 번에 40건씩)
    old = [it for it in items.values() if not stop and not it.get("not_news") and it.get("reason")
           and ((it.get("reason_v") != llm.REASON_VERSION
                 and (re.search(r"D[-+]\d|D-?DAY|오늘|내일|\d{1,2}/\d{1,2}|[,·]", it["reason"], re.I) or len(it["reason"]) > 40))
                or (it.get("reason_v") == llm.REASON_VERSION and not it.get("reason_fix")      # 다시 써도 쉼표가 남았으면 한 번 더
                    and re.search(r"[,·]", re.sub(r"《[^》]*》|〈[^〉]*〉", "", it["reason"]))))]
    old.sort(key=lambda it: it.get("received_at", ""), reverse=True)   # 최근 받은 것부터
    old.sort(key=lambda it: it.get("ai_status") != "후보")                 # AI 추천 먼저 (정렬 순서 유지)
    old = old[:320]                                                       # 40건씩 나눠 한 번에 최대 320건
    for k in range(0, len(old), 40):
        part = old[k:k + 40]
        try:
            new = llm.rewrite_reasons(SETTINGS["model"], [{kk: it.get(kk, "") for kk in
                    ("id", "title", "kind", "key_date_type", "key_date", "end_date", "reason", "summary")} for it in part],
                today.isoformat())
            for it in part:
                if it.get("reason_v") == llm.REASON_VERSION:
                    it["reason_fix"] = 1
                if new.get(it["id"]):
                    it["reason"] = new[it["id"]]
                it["reason_v"] = llm.REASON_VERSION
            print(f"이유 다시 쓰기 {len(new)}건")
        except llm.UsageLimit:
            break
        except Exception:
            traceback.print_exc()
            break

    # 본문 가이드가 바뀐 시안은 본문·댓글만 다시 쓴다
    for it in items.values():
        if stop:
            break
        if it.get("card") and it["card"].get("caption_v") != llm.CAPTION_VERSION:
            print("본문·댓글 다시 쓰기:", it["title"])
            try:
                refresh_caption(llm, it)
            except llm.UsageLimit:
                break
            except Exception:
                traceback.print_exc()

    # 저장 (오래된 항목 정리, 날짜 빠른 순). 내용이 그대로면 파일을 건드리지 않는다.
    keep, out = build_out(items, now, today)
    # 채점 기준 탭용: config/scoring.yaml 을 그대로 내보낸다 (바뀌었을 때만)
    rules = {k: SCORING[k] for k in ("version", "categories", "scale", "axes", "bonus", "total_factor", "selection")}
    if load(DATA / "rules.json", None) != json.loads(json.dumps(rules, ensure_ascii=False)):
        save(DATA / "rules.json", rules)
    if json.dumps(out, ensure_ascii=False, sort_keys=True) != before:
        save(DATA / "items.json", dict({"generated_at": now.isoformat(timespec="minutes")}, **out))
        print(f"완료: 소재 {len(keep)}개, 평가 대기 {len(pending) - len([x for x in pending if x in done])}통, 실패 {failed}통")
    # 완성된 뉴스레터, 행사 시안은 코치 화면에 자동으로 연다 (트라이브는 평가 없음, 엠바고 확인이 필요한 시안은 담당자가 직접 연다)
    if dec is not None:
        try:
            n = decisions.open_to_coaches([it["id"] for it in items.values() if coach_ready(it)])
            if n:
                print(f"코치 화면에 시안 {n}건 열림")
        except Exception as e:
            print("코치 화면에 열지 못함(다음에 다시):", e)
    decisions.heartbeat("대기 중" if not failed else f"대기 중 (채점 실패 {failed}통은 다음에 다시)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
