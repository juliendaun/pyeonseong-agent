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
    mails = gmail_fetch.fetch(SETTINGS["gmail"]["query"], SETTINGS["gmail"]["max_messages"],
                              set(state["processed"]) | set(inbox["pending"]), DATA / "sources")
    for m in mails:
        m["images"] = sorted(str(Path(p).relative_to(ROOT)) for p in m["images"])
        save(DATA / "sources" / m["id"] / "mail.json", m)
        inbox["pending"].append(m["id"])
        state["processed"].append(m["id"])
    state["processed"] = state["processed"][-3000:]
    save(DATA / "inbox.json", inbox)
    save(DATA / "state.json", state)
    print(f"새 메일 {len(mails)}통 수집, 평가 대기 {len(inbox['pending'])}통")


if __name__ == "__main__":
    main()
