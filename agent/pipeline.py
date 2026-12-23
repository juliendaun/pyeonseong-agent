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
def judge(scores, category, duplicate, dday):
    """채점 규칙 v0.2 → (총점, 상태, 형식, HOT & NEW 발행 후보 여부, 부족한 축)."""
    sel = SCORING["selection"]
    raw = sum(v["score"] for v in scores.values())
    total = round(raw * SCORING["total_factor"])          # 12/21 v0.6: 가점·감점 없음
    total = max(0, min(100, total))
    t, s = scores["timeliness"]["score"], scores["save_share"]["score"]
    hot_new = category in ("프리뷰", "알림") and t >= sel["hot_new_pass"] and s >= sel["hot_new_pass"]
    miss = None
    if category in ("프리뷰", "알림") and not hot_new:
        miss = "시의성 부족" if t < sel["hot_new_pass"] else "저장/공유 부족"
    if category in ("회신", "제외") or duplicate:       # 12/21: 재발송(중복)은 점수와 상관없이 보류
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
            if p.get("layout") or "heading" not in p:  # 12/23: 손으로 짠 장(명소 타일 등)은 길이 검사 밖
                continue
            if rc.n_lines(p["heading"], "heading") > 1:
                problems.append(f"pages[{i}].heading 이 한 줄을 넘습니다. 24자 이내로.")
            if rc.n_lines(p["body"], "body") > 8:
                problems.append(f"pages[{i}].body 가 8줄을 넘습니다. 200자 안팎으로 줄이세요.")
            if i and p["info"]:
                problems.append(f"pages[{i}].info 정보 박스는 첫 장에만 넣습니다.")
        if not 4 <= len(pages) <= 6:
            problems.append(f"pages 는 4~6개여야 합니다 (현재 {len(pages)}개).")
        used = [p["image"] for p in pages if p.get("image")]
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
    if d.get("design"):                                  # 12/21: 담당자 요청으로 켠 디자인 (누끼 커버, 작은 포스터, 한눈에 보기 장)
        c["design"] = d["design"]
    if d.get("cover_credit"):
        c["cover_credit"] = d["cover_credit"]
    if template == "expert":
        c["work_title"] = d["work_title"]
        c["end_image"] = img(d["end_image"], d["end_focus"])
        c["experts"] = d.get("experts", [])
        c["pages"] = [{"body": p["body"], "images": [dict(img(im["image"], [0.5, 0.5]), caption_title=im["caption_title"],
                                                           caption_sub=im["caption_sub"]) for im in p["images"][:2]],
                       **({"credit": p["credit"]} if p.get("credit") else {})}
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
        c["text_bottom"] = True                            # 12/23 보도자료 표준(보신각종 시안): 글은 아래에 붙이고 사진을 넓게
        c["pages"] = [{"heading": p["heading"], "body": p["body"], "style": p["style"],
                       "image": img(p["image"], p["focus"], p.get("zoom")), "info": p["info"] if i == 0 else [],
                       **({"credit": p["credit"]} if p.get("credit") else {})}
                      for i, p in enumerate(d["pages"])]
        cur = SETTINGS.get("curator")
        if curator and cur and cur.get("name"):            # 12/11: 보도자료 시안에는 Curated by(기자) 장을 넣지 않는다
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
    images += [str(p.relative_to(ROOT)) for p in sorted((DATA / "sources" / item["id"]).glob("attach_*.*")) if "_cutout" not in p.name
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
    d = llm.caption_only(SETTINGS["model"], mail, item, slides_text(content), content.get("template", "person"))
    set_caption(item["card"], d, llm, (mail or {}).get("selected_by", ""), wants_curator(item))
    fix_curator(item)
    # 12/21: draft.json 에도 새 본문을 남긴다. 안 그러면 다음 수정 요청이 옛 본문에서 시작해 옛 글로 되돌아간다 (와일드우드)
    dj = DATA / "drafts" / item["id"] / "draft.json"
    draft = load(dj, None)
    if draft:
        draft.update({k: d[k] for k in ("caption", "hashtags", "comment") if k in d})
        save(dj, draft)


def desk_pass(llm, item, notes=(), avoid=()):
    """데스크 검수 (12/21c): 카드 안 글(제목·본문·줄거리)과 본문·댓글을 에디터 목소리로 다듬고 다시 그린다.
    칸을 넘는 글, 금지어가 남은 글은 한 번 더 고치게 하고, 그래도 넘치는 장은 원래 글을 둔다."""
    rc = render_cards
    out = DATA / "drafts" / item["id"]
    content, draft = load(out / "content.json", None), load(out / "draft.json", None)
    if not content:
        return False
    template = content.get("template", "person")
    key = "works" if template == "new" else "pages"
    rows = content.get(key) or []
    fixed = set((draft or {}).get("slide_images") or {})
    def limit(r):
        if template == "new":
            return "줄거리 100~130자, 카드에서 3줄 이내"
        if template == "expert":
            return "본문 " + ("230자 이내(8줄)" if len(r.get("images") or []) >= 2 else "260자 이내(10줄)")
        return "heading 24자 이내 한 줄, body 180~230자(8줄 이내)"
    def fits(r, heading, text):
        if template == "new":
            return rc.n_lines(text, "new_body") <= 3
        if template == "expert":
            return len(rc.rich_lines(text, rc.S["ex_body"])) <= (8 if len(r.get("images") or []) >= 2 else 10)
        return rc.n_lines(heading, "heading") <= 1 and rc.n_lines(text, "body") <= 8
    slides = [{"n": i + 2, "heading": r.get("heading", ""), "text": r["synopsis"] if template == "new" else r.get("body", ""),
               "limit": limit(r)} for i, r in enumerate(rows) if str(i + 2) not in fixed]
    card = {k: item["card"].get(k) for k in ("caption", "hashtags", "comment")}
    mail = load(DATA / "sources" / item["id"] / "mail.json", None)
    problems, res = [], None
    for _ in range(2):
        res = llm.desk_edit(SETTINGS["model"], mail, item, template, slides, card, avoid, notes, problems)
        got = {s["n"]: s for s in res["slides"]}
        problems = [f"{n}장: 칸을 넘습니다 ({limit(rows[n - 2])})" for n, s in got.items()
                    if 2 <= n <= len(rows) + 1 and not fits(rows[n - 2], s["heading"], s["text"])]
        problems += llm.lint({"caption": res["caption"], "comment": res["comment"],
                              **{f"{n}장": s["heading"] + " " + s["text"] for n, s in got.items()}})
        if not problems:
            break
    keep_version(item, "데스크 검수")
    for n, sl in {s["n"]: s for s in res["slides"]}.items():
        i = n - 2
        if not (0 <= i < len(rows)) or str(n) in fixed or not sl["text"].strip() or not fits(rows[i], sl["heading"], sl["text"]):
            continue
        tgt = [rows[i]] + ([draft[key][i]] if draft and len(draft.get(key) or []) == len(rows) else [])
        for t in tgt:
            if template == "new":
                t["synopsis"] = sl["text"].strip()
            else:
                t["body"] = sl["text"].strip()
                if template == "person" and sl["heading"].strip():
                    t["heading"] = sl["heading"].strip()
    save(out / "content.json", content)
    d = {k: res[k] for k in ("caption", "hashtags", "comment")}
    llm.polish_caption(d, template, item, mail, slides_text(content))
    if draft:
        draft.update(d)
        save(out / "draft.json", draft)
    selected = (mail or {}).get("selected_by", "") or ", ".join(e["name"] for e in (draft or {}).get("experts", []) if e.get("name"))
    rerender(item)
    set_caption(item["card"], d, llm, selected, wants_curator(item))
    fix_curator(item)
    item["card"]["voice_v"] = llm.VOICE_VERSION
    item["card"]["v"] = item["card"]["created_at"]
    item["card"]["desk_review"] = res.get("review", [])[:8]
    print("데스크 검수 완료:", item["title"], f"(고친 점 {len(res.get('review', []))}개)")
    return True


def save_attachments(item, files):
    """수정 요청에 첨부한 사진을 받아 data/sources/<id>/attach_NN.jpg 로 저장. 이번 요청의 첨부 번호 목록을 돌려준다."""
    import decisions
    from io import BytesIO
    from PIL import Image
    src = DATA / "sources" / item["id"]
    src.mkdir(parents=True, exist_ok=True)
    n = len([p for p in src.glob("attach_*.*") if "_cutout" not in p.name])
    got = []
    for fid in files:
        for again in (True, False):
            try:
                im = Image.open(BytesIO(decisions.file(fid)))
                im.load()
                break
            except Exception as e:                      # 하나를 건너뛰면 '첨부 2번'이 다른 사진이 된다 → 멈추고 알린다
                print("  첨부 사진을 받지 못함:", e)
                if not again:
                    raise RuntimeError("첨부한 사진을 받지 못했어요. 사진을 다시 첨부해 수정 요청을 보내 주세요") from e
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
    last = len(old) + 2 + bool((prev.get("design") or {}).get("summary"))   # 신작 마지막 팔로우 장 (커버 사진을 같이 씀)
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


NOTE_FILE = "[요청 글 파일]"      # 페이지: 요청 글이 길면(800자에서 잘린다) 글을 파일로 올리고 files 의 맨 끝에 붙인다


def full_request(fb, files):
    """수정 요청 글 전체와 사진 파일 목록. 긴 요청은 files 의 마지막 파일에 글이 들어 있다."""
    import decisions
    if NOTE_FILE in (fb or "") and files:
        return decisions.file(files[-1]).decode("utf-8"), files[:-1]
    return fb, files


SEC = re.compile(r"\[(?:(\d+)장|(전체)) 수정\]")


def split_feedback(fb):
    """'[2장 수정] … [4장 수정] … [전체 수정] …' → ({2: 글, 4: 글}, 전체 요청 글)."""
    fb = re.sub(r"\n\[(?:첨부 사진 \d+장:|이번 요청에 첨부한 사진 파일\])[\s\S]*$", "", fb or "")
    parts, out = SEC.split(fb), {}
    rest = [parts[0].strip()]
    for k in range(1, len(parts), 3):
        text = parts[k + 2].strip()
        if parts[k]:
            n = int(parts[k])
            out[n] = (out[n] + "\n" + text) if n in out else text
        else:
            rest.append(text)
    return out, "\n".join(x for x in rest if x)


def same_images(prev, content, images, src):
    """이전 시안이 쓰던 사진 번호를 지킨다. 웹에서 다시 모은 목록은 순서가 달라질 수 있어, 그때 엉뚱한 사진으로 바뀌었다.
    draft.json 에 목록(images)이 있으면 그대로, 없으면 content.json 에 실제로 쓰인 파일에 맞춰 번호를 고친다."""
    saved = prev.get("images")
    if saved and all((ROOT / p).exists() for p in saved):
        images = list(saved)
    else:
        images = list(images() if callable(images) else images)
        def fix(holder, key, im):
            f = (im or {}).get("file")
            i = holder.get(key)
            if not f or not isinstance(i, int) or i < 0 or (images and images[i % len(images)] == f):
                return
            if f not in images:
                images.append(f)
            holder[key] = images.index(f)
        fix(prev, "cover_image", content.get("cover_image"))
        fix(prev, "end_image", content.get("end_image"))
        for a, b in zip(prev.get("works") or [], content.get("works") or []):
            fix(a, "image", b.get("image")); fix(a, "image2", b.get("image2"))
        for a, b in zip(prev.get("pages") or [], content.get("pages") or []):
            if "images" in a:
                for x, y in zip(a["images"], b.get("images") or []):
                    fix(x, "image", y)
            else:
                fix(a, "image", b.get("image"))
    new = [str(p.relative_to(ROOT)) for p in sorted(src.glob("attach_*.*")) if p.suffix in (".jpg", ".png") and "_cutout" not in p.name]
    return images + [p for p in new if p not in images]


def edit_card(llm, item, feedback, got, siblings):
    """요청한 장만 고친다 (12/14). 시안 전체를 다시 쓰지 않아 빠르고, 지금 그려진 장을 AI가 직접 보고 고친 뒤 결과도 확인한다.
    돌려주는 값: (초안, 사진 목록, 메일). 이 방법으로 안 되는 요청이면 None → 전체를 다시 만든다."""
    import copy
    import tempfile
    out, src = DATA / "drafts" / item["id"], DATA / "sources" / item["id"]
    template = item.get("template") or "person"
    key = "works" if template == "new" else "pages"
    content, prev, card = load(out / "content.json", None), load(out / "draft.json", None), item.get("card") or {}
    mail = load(src / "mail.json", None)
    if not content or not card or not mail:
        return None
    if prev is None:
        if template != "person":
            return None
        images0 = gather(item, siblings)[1]
        prev = content_to_draft(content, images0, card)
    else:
        images0 = lambda: gather(item, siblings)[1]
    if len(prev.get(key) or []) != len(content.get(key) or []):
        return None
    images = same_images(prev, content, images0, src)
    for k in CAPTION_KEYS:                               # 본문은 시안을 만든 뒤 따로 다시 썼을 수 있다
        if card.get(k) is not None:
            prev[k] = card[k]
    d = copy.deepcopy(prev)
    d["images"], d["feedback_reply"] = images, []
    reply = d["feedback_reply"]
    d["slide_logo"], d["slide_images"] = dict(d.get("slide_logo") or {}), dict(d.get("slide_images") or {})
    secs, general = split_feedback(feedback)
    inner = len(d[key])
    last = inner + 2
    if (d.get("design") or {}).get("summary"):          # 한눈에 보기 장(작품 다음 장): 그 장 요청은 전체 요청으로 넘긴다
        last += 1
        if inner + 2 in secs:
            general = "\n".join(x for x in (general, f"[{inner + 2}장 = 한눈에 보기 장] " + secs.pop(inner + 2)) if x)
    if any(n < 1 or n > last for n in secs):
        return None
    path = lambda no: f"data/sources/{item['id']}/{got[no - 1]}" if 0 < no <= len(got) else None
    def number(text):                                    # '첨부 2번' → 사진 목록 번호까지 알려 준다
        def f(m):
            p = path(int(m.group(1)))
            return f"{m.group(0)}(원본 사진 목록 {images.index(p)}번)" if p in images else m.group(0)
        return re.sub(r"첨부 (\d+)번", f, text)

    # 1) AI 없이 바로 되는 것: 완성본 이미지, 하단 로고, 출처. 첨부한 배경 사진도 여기서 넣고, AI는 자리만 맞춘다
    ask, forced = {}, {}

    def put_photo(x):
        """담당자가 고른 사진은 AI 판단과 상관없이 반드시 그 장에 들어간다."""
        for n, i in forced.items():
            if n in (1, last):
                x["cover_image"] = i
            elif template == "expert":
                x[key][n - 2]["images"][0]["image"] = i
            else:
                x[key][n - 2]["image"] = i

    for n, text in secs.items():
        left = []
        for ln in text.split("\n"):
            m = re.search(r"\[장 통째로\] 첨부 (\d+)번", ln)
            if m and path(int(m.group(1))):
                d["slide_images"][str(n)] = path(int(m.group(1)))
                d["slide_logo"].pop(str(n), None)
                reply.append({"request": f"{n}장 통째로 바꾸기", "done": True, "how": "주신 완성본 이미지를 그대로 넣었습니다."})
                continue
            m = re.search(r"\[하단 로고\] 첨부 (\d+)번", ln)
            if m and path(int(m.group(1))):
                if str(n) in d["slide_images"]:
                    d["slide_logo"][str(n)] = path(int(m.group(1)))
                else:
                    d["brand_logo"] = path(int(m.group(1)))
                reply.append({"request": f"{n}장 하단 로고 바꾸기", "done": True, "how": "주신 로고를 커버 로고와 같은 크기, 같은 자리에 넣었습니다."})
                continue
            m = re.match(r"- 출처 표기: ©(.+?) 로 바꿔 주세요$", ln)
            if m:
                who = m.group(1).strip()
                if 2 <= n <= inner + 1:
                    d[key][n - 2]["credit"] = who
                else:
                    d["cover_credit"] = who
                reply.append({"request": f"{n}장 출처 표기", "done": True, "how": f"©{who} 로 바꿨습니다."})
                continue
            m = re.match(r"- 배경 이미지: 첨부 (\d+)번", ln)
            if m and path(int(m.group(1))) in images and str(n) not in d["slide_images"] and not (n == last and template == "person"):
                forced[n] = images.index(path(int(m.group(1))))
                tgt = d if n in (1, last) else d[key][n - 2]
                pre = "cover_" if n in (1, last) else ""
                if template != "expert" or pre:
                    tgt[pre + "focus"], tgt[pre + "zoom"] = [0.5, 0.35], 1.0
                ln = (f"- 배경 이미지: 원본 사진 목록 {forced[n]}번으로 이미 바꿔 넣었습니다(사진 번호는 바꾸지 마세요, 아직 [지금 그려진 장]에는 안 보입니다). "
                      "그 사진을 열어 보고 얼굴이 잘리거나 글, 박스에 가리지 않게 focus 와 zoom 만 맞추세요")
            left.append(ln)
        text = "\n".join(left).strip()
        if not text:
            continue
        if str(n) in d["slide_images"]:                  # 완성본 이미지로 바꾼 장: 글과 사진이 한 장으로 굳어 있다
            if "로고" in text:
                d["slide_logo"][str(n)] = "default"
                reply.append({"request": f"{n}장 하단 로고 바꾸기", "done": True, "how": "원래 로고를 지우고 커버와 같은 크기, 같은 자리에 넣었습니다."})
            else:
                reply.append({"request": f"{n}장: {text[:60]}", "done": False,
                              "how": "완성본 이미지를 통째로 넣은 장이라 글과 사진을 따로 고칠 수 없어요. 고친 이미지로 '장 통째로 바꾸기'를 해 주세요."})
            continue
        if n == last and template == "person":
            reply.append({"request": f"{n}장: {text[:60]}", "done": False,
                          "how": "마지막 장은 모든 시안에 똑같이 들어가는 고정 장이에요. 바꾸려면 '장 통째로 바꾸기'로 이미지를 넣어 주세요."})
            continue
        ask[n] = text
    put_photo(d)
    if not ask and not general:
        return d, images, mail

    # 2) 나머지는 AI가 지금 그려진 장을 보고 고친다
    shots = sorted(out.glob("slide_*.jpg"))
    see = sorted(ask) if not general else list(range(1, len(shots) + 1))
    request = "\n\n".join([f"[{n}장 수정]\n{number(t)}" for n, t in sorted(ask.items())]
                          + ([f"[전체 수정]\n{number(general)}"] if general else []))
    hide = {"images", "feedback_reply", "slide_logo", "slide_images", "brand_logo", "checks", "outside_facts", "design"}
    cur = lambda x: {k: v for k, v in x.items() if k not in hide}
    paths = [ROOT / p for p in images]
    allowed = set(ask) if not general else set(range(1, last + 1))

    def merge(x, res):
        """AI가 돌려준 장만 바꾼다. 요청하지 않은 장은 돌려줘도 무시한다. 바뀐 장 번호를 돌려준다."""
        hit = set()
        cv = {k: v for k, v in (res.get("cover") or {}).items() if v not in (None, "", [])}
        if not general and not re.search(r"본문|캡션|댓글|해시태그|태그", request):
            cv = {k: v for k, v in cv.items() if k not in CAPTION_KEYS}
        if not (allowed & {1, last}):
            cv = {k: v for k, v in cv.items() if k in CAPTION_KEYS}
        for k, v in cv.items():
            if x.get(k) != v:
                x[k] = v
                if k not in CAPTION_KEYS:
                    hit.add(1)
        for e in res.get("edits") or []:
            n = e.get("slide")
            if n in allowed and 2 <= n <= inner + 1:
                new = {k: v for k, v in e.items() if k != "slide"}
                new["credit"] = new.get("credit") or x[key][n - 2].get("credit", "")
                if not new["credit"]:
                    new.pop("credit")
                if template == "person" and n > 2:
                    new["info"] = []
                if new != x[key][n - 2]:
                    x[key][n - 2] = new
                    hit.add(n)
        put_photo(x)
        return hit

    res = llm.edit_slides(SETTINGS["model"], mail, item, paths, cur(d), request, template, [(n, shots[n - 1]) for n in see])
    if res.get("needs_full"):
        return None
    was = set(check_lengths(d, template))
    before = copy.deepcopy(d)
    hit = merge(d, res)
    said = res.get("feedback_reply") or []
    facts = list(res.get("outside_facts") or [])
    over = [p for p in check_lengths(d, template) if p not in was]
    if over:
        res = llm.edit_slides(SETTINGS["model"], mail, item, paths, cur(d), request, template,
                              [(n, shots[n - 1]) for n in see], problems=over)
        hit |= merge(d, res)
        said = res.get("feedback_reply") or said
        facts += res.get("outside_facts") or []
    # 3) 사진 자리를 건드렸으면 그려진 결과를 한 번 눈으로 확인하고, 덜 됐으면 고친다
    pic = lambda x, n: json.dumps([{k: v for k, v in (x[key][n - 2] if 2 <= n <= inner + 1 else x).items()
                                    if re.search(r"image|focus|zoom", k) and k not in hide}], sort_keys=True)
    looked = sorted({n for n in hit if pic(before, n) != pic(d, n)} | set(forced))
    if looked:
        with tempfile.TemporaryDirectory(dir=out) as tmp:
            tmp = Path(tmp)
            save(tmp / "content.json", to_render_content(d, images, template, wants_curator(item)))
            now = render_cards.render(tmp / "content.json", tmp)
            res = llm.edit_slides(SETTINGS["model"], mail, item, paths, cur(d), request, template,
                                  [(n, now[n - 1]) for n in looked], check=[(n, shots[n - 1]) for n in looked], said=said)
        if merge(d, res):
            print("  결과를 확인하고 한 번 더 고침")
            said = res.get("feedback_reply") or said
            facts += res.get("outside_facts") or []
    reply += said
    d["outside_facts"] = list(dict.fromkeys((d.get("outside_facts") or []) + facts))
    return d, images, mail


def make_card(llm, item, feedback=None, siblings=(), files=()):
    got = []
    if feedback:
        feedback, files = full_request(feedback, list(files))
    if feedback and files:
        got = save_attachments(item, files)
        if got:
            feedback += ("\n[이번 요청에 첨부한 사진 파일] " + ", ".join(got)
                         + " (요청 글의 '첨부 1번'이 맨 앞 파일. 요청한 자리에 반드시 이 사진을 쓰세요)")
    done = edit_card(llm, item, feedback, got, siblings) if feedback else None
    if done:
        d, images, mail = done
        finish_card(llm, item, d, images, mail, feedback)
        return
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
    if prev and prev.get("design"):
        d["design"] = prev["design"]
    # 장 통째로 바꾸기: 담당자가 완성본 이미지를 주면 그 장은 그리지 않고 그 이미지를 그대로 쓴다. 다음 수정에도 유지
    d["slide_images"] = dict((prev or {}).get("slide_images") or {})
    m = re.search(r"\[(\d+)장 수정\][\s\S]*?\[장 통째로\] 첨부 (\d+)번", feedback or "")
    if m and 0 < int(m.group(2)) <= len(got):
        d["slide_images"][m.group(1)] = f"data/sources/{item['id']}/{got[int(m.group(2)) - 1]}"
        d["slide_logo"].pop(m.group(1), None)
    d["images"] = images                                 # 다음 수정 때 사진 번호가 바뀌지 않게 목록을 남긴다
    if prev:
        for a, b in zip(prev.get("pages") or [], d.get("pages") or []):
            if a.get("credit") and len(prev["pages"]) == len(d["pages"]):
                b.setdefault("credit", a["credit"])
        if prev.get("cover_credit"):
            d["cover_credit"] = prev["cover_credit"]
    finish_card(llm, item, d, images, mail, feedback)


def finish_card(llm, item, d, images, mail, feedback):
    """초안 → 그림, 카드 정보. 처음 만들 때와 고칠 때 모두 여기서 끝낸다."""
    template, out = item.get("template") or "person", DATA / "drafts" / item["id"]
    prev_c = load(out / "content.json", None)
    keep_version(item, feedback or "")
    for old in out.glob("slide_*.jpg"):
        old.unlink()
    # 12/23: 사람이 손으로 짠 장(사진 여러 장·사진만 있는 장)이 있는 시안에 장 번호 없는 요청(예: 인스타 본문만 고쳐줘)이 오면
    # 그림은 그대로 두고 글(본문·댓글)만 바꾼다. AI 가 장을 새로 짜서 사진이 바뀌지 않게
    # 12/23 오후: "[1장 수정] 사진 위로 + [2장 수정] 텍스트" 요청에도 AI 가 장을 새로 짜 사진이 바뀌었다.
    # 그래서 장 번호가 있어도 구성을 바꾸라는 말(전체 수정·사진 추가/교체/삭제·장 추가·순서)이 없으면
    # 그림은 이전 그대로 두고, "[N장 수정] - 텍스트: …" 로 준 글만 그 장 본문에 넣는다
    structural = re.search(r"\[전체 수정\]|장\s*추가|순서|사진\S{0,4}\s*(추가|넣어|바꿔|교체|빼|삭제)", feedback or "")
    if feedback and prev_c and any(pg.get("layout") for pg in prev_c.get("pages") or []) and not structural:
        for n, txt in re.findall(r"\[(\d+)장 수정\][^\n]*?\n?-?\s*텍스트:\s*(.+?)(?=\n-\s|\n\[\d+장|\Z)", feedback, re.S):
            i = int(n) - 2                     # 1장 = 커버, 2장 = pages[0]
            pages = prev_c.get("pages") or []
            if 0 <= i < len(pages) and not pages[i].get("layout"):
                t = txt.strip().replace("<", "〈").replace(">", "〉")
                # "제목만 이걸로" 처럼 짧은 한 줄 + 제목 언급이면 본문이 아니라 제목(heading)을 바꾼다
                key = "heading" if ("제목" in feedback and "\n" not in t and len(t) <= 40) else "body"
                pages[i][key] = t
        save(out / "content.json", prev_c)
    else:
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
    llm.polish_caption(d, template, item, mail, slides_text(load(out / "content.json", {})))      # 12/17: GPT 다듬기 (연결돼 있을 때만)
    save(out / "draft.json", d)
    set_caption(item["card"], d, llm, selected, wants_curator(item))
    fix_curator(item)
    if feedback:
        item["card"]["voice_v"] = llm.VOICE_VERSION     # 수정 요청 결과는 담당자 지시 그대로 (데스크가 덮어쓰지 않게)
    else:
        try:
            desk_pass(llm, item)
        except llm.UsageLimit:
            raise
        except Exception:
            traceback.print_exc()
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
        item["card"].pop("v", None)          # 그림 주소 꼬리표(v)가 옛 값이면 브라우저가 옛 그림을 보여 준다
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
        for k in ("slide_images", "slide_logo"):         # 완성본으로 바꾼 장 번호도 한 칸씩 당긴다
            if draft.get(k):
                draft[k] = {str(int(a) - (int(a) > n)): b for a, b in draft[k].items() if int(a) != n}
        save(out / "draft.json", draft)
    for old in out.glob("slide_*.jpg"):
        old.unlink()
    slides = render_cards.render(out / "content.json", out)
    apply_slide_images(out, slides)
    item["card"].update({"slides": [str(Path("data") / p.relative_to(DATA)) for p in slides],
                         "created_at": datetime.now(TZ).isoformat(timespec="seconds"), "card_error": ""})
    item["card"].pop("v", None)              # 그림 주소 꼬리표(v)가 옛 값이면 브라우저가 옛 그림을 보여 준다
    item.pop("card_error", None)
    print(f"{n}장 빼고 다시 그림:", item["title"])
    return True


def wants_curator(item):
    """기자(Curated by) 장은 트라이브 시안에만. 보도자료, 행사 시안에는 넣지 않는다 (12/11)."""
    return item.get("source") == "manual" and item.get("kind") != "행사" and not item.get("no_curator")   # 12/22 담당자가 기자 장을 뺀 시안


def strip_curator(item):
    """12/11: 이미 만든 보도자료 시안에서 Curated by(기자) 장과 본문 끝 Curated by 줄을 뺀다.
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
        # 만드는 사이에 또 들어온 요청도 놓치지 않게, 다 만든 시각이 아니라 '어느 요청까지 반영했나'로 본다 (12/14)
        seen = (card or {}).get("done_at") or (card or {}).get("created_at")
        if a == "redo" and (not card or ts(seen) < ts(last["at"])) and retry_ok:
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
    """직접 만들기 자료 → data/sources/<id>/mail.json (보도자료 메일과 같은 모양) + 소재 한 건."""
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
            import decisions
            decisions.heartbeat("시안을 올렸어요")             # 새 커밋 번호도 함께 가서 페이지가 바로 받아 간다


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
        decisions.mark_seen(dec, manual)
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
    # 12/17 (규칙 v0.4): 예전 25점 만점 축 점수를 20점 만점으로 한 번만 바꾼다 (× 0.8). 총점은 축 합 + 가점·감점으로 다시 맞춘다
    for it in items.values():
        if it.get("scores") and it.get("axis_max", 25) != SCORING["scale"]["max"]:
            k = SCORING["scale"]["max"] / it.get("axis_max", 25)
            for v in it["scores"].values():
                v["score"] = round(v["score"] * k)
            if not it.get("not_news"):
                it["total"] = max(0, min(100, round(sum(v["score"] for v in it["scores"].values()) * SCORING["total_factor"]
                                                    + sum(b["points"] for b in it.get("bonus") or []))))
            it["axis_max"] = SCORING["scale"]["max"]
    # 12/18 (규칙 v0.5): 축 점수를 20/15/10/5/0 다섯 칸으로 한 번만 맞춘다 (가장 가까운 칸, 시의성 12·14 = D-22~30 은 15 칸)
    step = SCORING["scale"].get("step")
    for it in items.values():
        if step and it.get("scores") and it.get("axis_step") != step:
            for k, v in it["scores"].items():
                v["score"] = 15 if (k == "timeliness" and v["score"] in (12, 14)) else step * round(v["score"] / step)
            if not it.get("not_news"):
                it["total"] = max(0, min(100, sum(v["score"] for v in it["scores"].values())
                                         + sum(b["points"] for b in it.get("bonus") or [])))
            it["axis_step"] = step
    # 12/21 (규칙 v0.6): 가점·감점을 없앤다. AI 재채점 없이 한 번만 바꾼다:
    #   재발송(-10) → 중복 표시, 광고 제안(-15) → 분류 '회신', 끝난 행사 결과(-20) → 분류 '제외', 총점 = 다섯 축 합
    for it in items.values():
        if it.get("rules_version") == "0.5" and SCORING["version"] == "0.6":
            for b in it.get("bonus") or []:
                if b["points"] == -10: it["duplicate"] = True
                elif b["points"] == -15 and it.get("category") not in ("제외",): it["category"] = "회신"
                elif b["points"] == -20: it["category"] = "제외"
            it["bonus"] = []
            if it.get("category") in ("회신", "제외"): it["ai_status"] = "보류"
            if it.get("scores") and not it.get("not_news"):
                it["total"] = max(0, min(100, sum(v["score"] for v in it["scores"].values())))
            it["rules_version"] = "0.6"
    # 12/3 기준: 추천은 총점만 본다. 이미 채점한 소재도 저장된 총점으로 다시 판정 (AI 재채점 없음)
    for it in items.values():
        if it.get("scores") and not it.get("not_news") and it.get("category") not in ("회신", "제외", "직접"):
            it["ai_status"] = "후보" if it["total"] >= SCORING["selection"]["candidate_total"] and not it.get("duplicate") else "보류"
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
            elif (it.get("card") and it["status"] in ("검수", "보류") and not it.get("card_error")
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
                    it["card"]["done_at"] = (it.get("decision") or {}).get("at") or it["card"]["created_at"]
                    made += 1
                    publish_now(items, now, today, it["title"])
                    continue
                files = ((it.get("decision") or {}).get("files") or []) if fb else []
                make_card(llm, it, fb, sibs, files)
                made += 1
                if it.get("card"):
                    it["status"] = "검수"
                    if fb:
                        it["card"]["done_at"] = (it.get("decision") or {}).get("at") or it["card"]["created_at"]
                    publish_now(items, now, today, it["title"])     # 뒷일(채점, 이유 다시 쓰기)을 기다리지 않고 바로 올린다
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
    # 12/21: 기준이 바뀌어 수백 통을 다시 채점하면 한 번 실행이 몇 시간 걸려 그동안 들어온 수정 요청을 못 읽는다.
    #        한 번에 20통씩만 다시 채점하고 끝낸다 (1분마다 실행되므로 요청을 먼저 보고 나머지는 이어서)
    pending += redo[:BATCH * 4]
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
                st = SCORING["scale"].get("step") or 1     # 12/18: 5점 단위 칸으로만
                v["score"] = max(0, min(SCORING["scale"]["max"], st * round(float(v["score"]) / st)))
            dd = d_day(s["key_date"], today)
            total, status, fmt, hot_new, miss = judge(s["scores"], s["category"], s.get("duplicate", False), dd)
            items[m["id"]] = dict(base,
                category=s["category"], kind=s["kind"], title=s["title"], publisher=s["publisher"],
                key_date=s["key_date"], key_date_type=s["key_date_type"], end_date=s["end_date"],
                deadline=s["deadline"], venue=s["venue"], summary=s["summary"], reason=s["reason"],
                scores=s["scores"], bonus=[], duplicate=bool(s.get("duplicate")), total=total, ai_status=status, axis_max=SCORING["scale"]["max"], axis_step=SCORING["scale"].get("step"),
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
        if it.get("card") and it["card"].get("caption_v") != llm.CAPTION_VERSION and it["status"] not in ("발행", "보관"):   # 이미 올린 글은 두기
            print("본문·댓글 다시 쓰기:", it["title"])
            try:
                refresh_caption(llm, it)
            except llm.UsageLimit:
                break
            except Exception:
                traceback.print_exc()

    # 12/21c 데스크 검수: 발행 전 시안을 한 번에 한 건씩 (검수 → 보류 순) 다듬고 바로 올린다
    todo = [it for it in items.values() if not stop and it.get("card") and it["card"].get("slides")
            and it["status"] in ("검수", "보류") and it["card"].get("voice_v") != llm.VOICE_VERSION]
    todo.sort(key=lambda x: (x["status"] != "검수", x["card"].get("created_at", "")), reverse=False)
    for it in todo[:1]:
        print("데스크 검수:", it["title"])
        try:
            notes = [h["note"] for h in (dec or {}).get(it["id"], []) if h.get("action") == "redo" and h.get("note")]
            def _sig(cap):   # 여는 줄 · 관점 문단 첫머리 · 끝맺음
                ps = [p for p in (cap or "").split("\n\n") if p.strip()]
                return " / ".join(x[:55] for x in ([ps[0]] + ([ps[2]] if len(ps) > 3 else []) + [ps[-1]])) if ps else ""
            avoid = [_sig(x["card"].get("caption")) for x in items.values()
                     if x is not it and x.get("card") and x["card"].get("voice_v") == llm.VOICE_VERSION][:12]
            if desk_pass(llm, it, notes, avoid):
                publish_now(items, now, today, f"데스크 검수: {it['title']}")
        except llm.UsageLimit:
            break
        except Exception:
            traceback.print_exc()
            it["card"]["voice_v"] = llm.VOICE_VERSION + "-fail"

    # 저장 (오래된 항목 정리, 날짜 빠른 순). 내용이 그대로면 파일을 건드리지 않는다.
    keep, out = build_out(items, now, today)
    # 채점 기준 탭용: config/scoring.yaml 을 그대로 내보낸다 (바뀌었을 때만)
    rules = {k: SCORING[k] for k in ("version", "categories", "scale", "axes", "filters", "total_factor", "selection")}
    if load(DATA / "rules.json", None) != json.loads(json.dumps(rules, ensure_ascii=False)):
        save(DATA / "rules.json", rules)
    if json.dumps(out, ensure_ascii=False, sort_keys=True) != before:
        save(DATA / "items.json", dict({"generated_at": now.isoformat(timespec="minutes")}, **out))
        print(f"완료: 소재 {len(keep)}개, 평가 대기 {len(pending) - len([x for x in pending if x in done])}통, 실패 {failed}통")
    decisions.heartbeat("대기 중" if not failed else f"대기 중 (채점 실패 {failed}통은 다음에 다시)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
