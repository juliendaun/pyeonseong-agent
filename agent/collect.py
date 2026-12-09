"""01 수집 (GitHub Actions, 무료, AI 없음)

Gmail 에서 새 보도자료를 가져와 data/sources/<id>/ 에 저장하고
data/inbox.json 의 'pending' 에 올려 둔다. 평가는 맥의 run_agent.sh 가 한다.
"""
import json
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gmail_fetch  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
SETTINGS = yaml.safe_load((ROOT / "config/settings.yaml").read_text(encoding="utf-8"))


def load(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def save(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")


def main():
    state = load(DATA / "state.json", {"processed": []})
    inbox = load(DATA / "inbox.json", {"pending": []})
    # 파일 나눠 쓰기: inbox.json·state.json 은 여기(GitHub)만, scored.json·items.json 은 맥만 쓴다
    scored = set(load(DATA / "scored.json", {"ids": []})["ids"])     # 맥이 채점을 끝낸 메일
    inbox["pending"] = [x for x in inbox["pending"] if x not in scored]
    skip = set(state["processed"]) | set(inbox["pending"])
    mails = gmail_fetch.fetch(SETTINGS["gmail"]["query"], SETTINGS["gmail"]["max_messages"], skip, DATA / "sources")
    for q in SETTINGS["gmail"].get("extra_queries") or []:      # 오래된 메일 따로 찾기
        skip |= {m["id"] for m in mails}
        mails += gmail_fetch.fetch(q, 30, skip, DATA / "sources")
    for m in mails:
        m["images"] = sorted(str(Path(p).relative_to(ROOT)) for p in m["images"])
        save(DATA / "sources" / m["id"] / "mail.json", m)
        inbox["pending"].append(m["id"])
        state["processed"].append(m["id"])
    # 예전에 받은 메일은 본문 이미지 주소·링크가 없으니 채워 넣는다 (한 번에 80통씩)
    filled = 0
    for f in sorted((DATA / "sources").glob("*/mail.json"), reverse=True):
        m = load(f, None)
        if not m or "links" in m or filled >= 80:
            continue
        try:
            m.update(gmail_fetch.refs_only(m["id"]))
        except Exception as e:
            print("링크 보충 실패:", m["id"], e)
            m.update({"image_urls": [], "links": []})
        save(f, m)
        filled += 1
    if filled:
        print(f"예전 메일 {filled}통에 본문 이미지·링크 보충")
    state["processed"] = state["processed"][-3000:]
    save(DATA / "inbox.json", inbox)
    save(DATA / "state.json", state)
    print(f"새 메일 {len(mails)}통 수집, 평가 대기 {len(inbox['pending'])}통")


if __name__ == "__main__":
    main()
