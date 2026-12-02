"""편성 에이전트 평가·카드 제작 (맥에서 run_agent.sh 가 실행, Claude 구독 사용)

  01 Gmail 수집 (GitHub, collect.py) → 02 롱리스트 → 03 AI 1차 평가(시의성, 저장/공유)
  → 04 사람 확인(승인/보류, 페이지에서) → 05 승인된 것만 카드 제작
  → 06 발행 대기열(날짜 빠른 순, 같은 발행처 2일 연속 X) → 07 담당자가 발행
"""
import json
import os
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
        status = "후보" if (total >= sel["candidate_total"] or hot_new) else "보류"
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
def check_lengths(d):
    L, problems = render_cards.L, []
    def lines(text, spec):
        f = render_cards.font(spec["font"], spec["size"])
        return len(render_cards.wrap(text, f, spec["track"], spec.get("width", render_cards.W)))
    if lines(d["cover_title"], L["cover_title"]) > 2:
        problems.append(f"cover_title '{d['cover_title']}' 이 2줄을 넘습니다. 더 짧게.")
    if len(d["badge"]) > 16:
        problems.append("badge 가 너무 깁니다. 14자 이내로.")
    for i, p in enumerate(d["pages"]):
        if lines(p["heading"], dict(L["heading"], width=990)) > 1:
            problems.append(f"pages[{i}].heading 이 한 줄을 넘습니다. 20자 이내로.")
        if lines(p["body"], L["body"]) > 6:
            problems.append(f"pages[{i}].body 가 6줄을 넘습니다. 110자 안팎으로 줄이세요.")
    if not 4 <= len(d["pages"]) <= 6:
        problems.append(f"pages 는 4~6개여야 합니다 (현재 {len(d['pages'])}개, 전체 6~8장).")
    return problems


def to_render_content(d, images):
    def img(i, focus):
        f = (list(focus) + [0.5, 0.4])[:2]
        return {"file": images[i % len(images)], "focus": [min(max(v, 0), 1) for v in f], "zoom": 1.0}
    return {
        "badge": d["badge"], "work_title": d["work_title"], "cover_title": d["cover_title"],
        "credit": d["credit"], "cover_image": img(d["cover_image"], d["cover_focus"]),
        "info": [[x["label"], x["value"]] for x in d["info"]],
        "pages": [{"heading": p["heading"], "body": p["body"],
                   "style": "dark" if p["dark"] else "paper",
                   "image": img(p["image"], p["focus"])} for p in d["pages"]],
        "info_page": {"heading": d["info_page"]["heading"], "rows": d["info_page"]["rows"],
                      "image": img(d["info_page"]["image"], d["info_page"]["focus"])},
    }


def make_card(llm, item, feedback=None):
    mail = load(DATA / "sources" / item["id"] / "mail.json", None)
    images = sorted(mail["images"])               # 파일명 번호 순 = 장 순서
    if not images:
        item["card_error"] = "첨부 이미지가 없어 카드를 만들 수 없습니다"
        return
    paths = [ROOT / p for p in images]
    d = llm.draft(SETTINGS["model"], mail, item, paths, feedback)
    problems = check_lengths(d)
    if problems:   # 넘치는 글은 한 번 고쳐 쓰게 한다
        d = llm.draft(SETTINGS["model"], mail, item, paths,
                      "\n".join(([feedback] if feedback else []) + problems))
    out = DATA / "drafts" / item["id"]
    for old in out.glob("slide_*.jpg"):
        old.unlink()
    save(out / "content.json", to_render_content(d, images))
    slides = render_cards.render(out / "content.json", out)
    item["card"] = {
        "slides": [str(Path("data") / p.relative_to(DATA)) for p in slides],
        "caption": d["caption"], "hashtags": d["hashtags"],
        "outside_facts": d["outside_facts"],
        "checks": d["checks"],
        "warnings": check_lengths(d),
        "created_at": datetime.now(TZ).isoformat(timespec="minutes"),
    }
    item.pop("card_error", None)


# ── 메인 ───────────────────────────────────────────────────────
BATCH = 5   # 한 번의 Claude 호출로 평가할 메일 수 (구독 사용량 절약)


def main():
    import llm

    now = datetime.now(TZ)
    today = now.date()
    db = load(DATA / "items.json", {"items": []})
    items = {it["id"]: it for it in db["items"]}
    inbox = load(DATA / "inbox.json", {"pending": []})

    import sheet
    use_sheet = sheet.configured()
    src_state = sheet.read_sources() if use_sheet else {}
    prod_state = sheet.read_production() if use_sheet else {}
    holds = [{"title": items.get(i, {}).get("title", i), "reason": v["기획자 사유"]}
             for i, v in src_state.items() if v["상태"] == "보류" and v["기획자 사유"]]
    new_items = []

    # 02~03) 수집된 메일(inbox) → AI 1차 평가 → 롱리스트
    pending = list(inbox["pending"])
    print(f"평가 대기 {len(pending)}통")
    failed, stop = 0, False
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
            inbox["pending"].remove(m["id"])          # 평가가 끝난 것만 대기열에서 뺀다
            if not s["is_culture_news"]:
                continue
            for v in s["scores"].values():
                v["score"] = max(0, min(25, int(v["score"])))
            dd = d_day(s["key_date"], today)
            total, status, fmt, hot_new, miss = judge(s["scores"], s["category"], s["bonus"], dd)
            items[m["id"]] = {
                "id": m["id"], "source": "gmail", "subject": m["subject"], "sender": m["sender"],
                "received_at": m["received_at"] or now.isoformat(),
                "category": s["category"], "kind": s["kind"], "title": s["title"], "publisher": s["publisher"],
                "key_date": s["key_date"], "key_date_type": s["key_date_type"], "end_date": s["end_date"],
                "deadline": s["deadline"], "venue": s["venue"], "summary": s["summary"], "reason": s["reason"],
                "scores": s["scores"], "bonus": s["bonus"], "total": total, "ai_status": status,
                "status": status, "format": fmt, "hot_new": hot_new, "miss": miss,
                "n_images": len(m["images"]), "scored_at": now.isoformat(timespec="minutes"),
            }
            new_items.append(items[m["id"]])
        print(f"  평가 {min(i + BATCH, len(pending))}/{len(pending)}")
        save(DATA / "inbox.json", inbox)              # 중간에 멈춰도 진행분은 남긴다

    # 시트에 새 행 추가, 사람이 바꾼 상태를 가져온다
    if use_sheet and new_items:
        print(f"시트 소재 탭에 {sheet.append_sources(new_items)}행 추가")
    for it in items.values():
        if it["id"] in src_state and src_state[it["id"]]["상태"]:
            it["status"] = src_state[it["id"]]["상태"]
            it["owner"] = src_state[it["id"]]["담당"]
            it["planner_note"] = src_state[it["id"]]["기획자 사유"]
        if it["id"] in prod_state:
            it["prod"] = {k: prod_state[it["id"]].get(k, "") for k in ("상태", "발행 예정일", "발행일", "게시물 링크", "메모")}

    # 05) 시트에서 상태를 '제작'으로 바꾼 것만 카드 제작 / 제작 탭 '수정 요청'이면 메모 반영해 다시 제작
    page_url = SETTINGS.get("page_url", "")
    for it in items.values():
        if stop:
            break
        prod = it.get("prod", {})
        if it.get("status") == "제작" and not it.get("card") and not it.get("card_error"):
            fb = None
        elif prod.get("상태") == "수정 요청":
            fb = prod.get("메모") or "전체적으로 다시 써 주세요"
            it.pop("card_error", None)
        else:
            continue
        print("카드 제작:", it["title"])
        try:
            make_card(llm, it, fb)
            if use_sheet and it.get("card"):
                sheet.upsert_production(it, f"{page_url}#{it['id']}")
                it["status"] = "검수"
                it["prod"] = dict(prod, **{"상태": "검수"})
        except llm.UsageLimit:
            print("Claude 사용량 한도: 카드는 다음 실행 때 만듭니다.")
            break
        except Exception as e:
            traceback.print_exc()
            it["card_error"] = f"카드 제작 실패: {e}"

    # 저장 (오래된 항목 정리, 날짜 빠른 순)
    cutoff = (now - timedelta(days=SETTINGS["keep_days"])).isoformat()
    keep = [it for it in items.values() if it["received_at"] >= cutoff]
    for it in keep:
        it["d_day"] = d_day(it["key_date"], today)
    keep.sort(key=lambda x: (x["key_date"] or "9999", -x["total"]))
    save(DATA / "items.json", {
        "generated_at": now.isoformat(timespec="minutes"),
        "content_type": SCORING["content_type"],
        "scoring": {k: {"key": v["key"]} for k, v in SCORING["axes"].items()},
        "axis_pass": SCORING["selection"]["hot_new_pass"],
        "scale_max": SCORING["scale"]["max"],
        "same_publisher_gap_days": SCORING["selection"]["same_publisher_gap_days"],
        "hold_reasons": SCORING["feedback"]["hold_reasons"],
        "items": keep,
    })
    save(DATA / "inbox.json", inbox)
    print(f"완료: 롱리스트 {len(keep)}개, 평가 대기 {len(inbox['pending'])}통, 실패 {failed}통")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
