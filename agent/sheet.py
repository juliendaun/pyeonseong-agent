"""구글 시트 「LIFEPLUS TV 취재·소재」 연동 (인수인계 시스템과 합침)

시트가 팀의 공용 기록이다.
- 소재 탭: 채점한 보도자료를 한 행씩 추가. 사람이 '상태'를 바꾼다 (후보 → 취재/제작/보류 → 촬영/검수 → 발행).
- 제작 탭: 카드를 만든 건이 한 행씩. '수정 요청' + 메모를 적으면 다음 실행 때 다시 만든다.

시트 주소와 인증 토큰은 공개 저장소에 두지 않는다 (~/.config/pyeonseong-agent/ 에만 있음).
  처음 한 번:  .venv/bin/python agent/sheet.py auth <client_secret.json> <시트 ID>
"""
import json
import sys
from pathlib import Path

CONF = Path.home() / ".config" / "pyeonseong-agent"
TOKEN = CONF / "google_token.json"
CLIENT = CONF / "google_credentials.json"
META = CONF / "sheet.json"
SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]

# 인수인계 시트의 소재 탭 열 순서 (A~W) + 12/2 추가 열 (X)
SOURCE_COLS = ["ID", "수신일", "출처", "라벨", "분류", "기관", "행사명", "행사 시작", "행사 종료", "마감(RSVP·엠바고)", "장소",
               "시의성", "브랜드 적합", "연계", "자료 확보", "총점", "AI 사유", "상태", "형식", "담당", "기획자 사유", "메일 링크", "첨부",
               "저장/공유"]
PROD_COLS = ["ID", "행사명", "형식", "상태", "초안 링크", "검수 결과", "발행 예정일", "발행일", "게시물 링크", "메모"]


def configured():
    return TOKEN.exists() and META.exists()


def _creds():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    creds = Credentials.from_authorized_user_file(str(TOKEN), SCOPES)
    if not creds.valid:
        creds.refresh(Request())
        TOKEN.write_text(creds.to_json())
    return creds


def _svc():
    from googleapiclient.discovery import build
    return build("sheets", "v4", credentials=_creds(), cache_discovery=False).spreadsheets()


def _sid():
    return json.loads(META.read_text())["id"]


def _get(rng):
    return _svc().values().get(spreadsheetId=_sid(), range=rng).execute().get("values", [])


def _rows_as_dicts(tab, cols):
    values = _get(f"'{tab}'!A1:{chr(64 + len(cols))}")
    if not values:
        return [], []
    header = values[0]
    return header, [dict(zip(header, r + [""] * (len(header) - len(r)))) for r in values[1:]]


# ── 소재 탭 ────────────────────────────────────────────────────
def ensure_save_share_header():
    """소재 탭 X1 에 '저장/공유' 열 머리글이 없으면 붙인다 (기존 열과 수식은 건드리지 않음)."""
    if _get("'소재'!X1") != [["저장/공유"]]:
        _svc().values().update(spreadsheetId=_sid(), range="'소재'!X1", valueInputOption="RAW",
                               body={"values": [["저장/공유"]]}).execute()


def append_sources(items):
    """새로 채점한 항목을 소재 탭에 추가. 이미 있는 ID 는 건너뛴다."""
    ensure_save_share_header()
    existing = {r[0] for r in _get("'소재'!A2:A") if r}
    rows = []
    for it in items:
        if it["id"] in existing:
            continue
        sc = it["scores"]
        rows.append([
            it["id"], (it["received_at"] or "")[:10], "메일", "", it["category"], it["publisher"], it["title"],
            it["key_date"], it["end_date"], it.get("deadline", ""), it["venue"],
            sc["timeliness"]["score"], sc["brand_fit"]["score"], sc["link"]["score"], sc["assets"]["score"],
            it["total"], it["reason"], it["status"], it["format"], "", "",
            f"https://mail.google.com/mail/u/0/#all/{it['id']}", f"이미지 {it['n_images']}장",
            sc["save_share"]["score"],
        ])
    if rows:
        _svc().values().append(spreadsheetId=_sid(), range="'소재'!A1", valueInputOption="USER_ENTERED",
                               insertDataOption="INSERT_ROWS", body={"values": rows}).execute()
    return len(rows)


def read_sources():
    """{ID: {상태, 담당, 기획자 사유}} — 사람이 시트에서 바꾼 값."""
    _, rows = _rows_as_dicts("소재", SOURCE_COLS)
    return {r["ID"]: {"상태": r.get("상태", ""), "담당": r.get("담당", ""), "기획자 사유": r.get("기획자 사유", "")}
            for r in rows if r.get("ID")}


def set_source_status(item_id, status):
    ids = [r[0] if r else "" for r in _get("'소재'!A1:A")]
    if item_id in ids:
        row = ids.index(item_id) + 1
        _svc().values().update(spreadsheetId=_sid(), range=f"'소재'!R{row}", valueInputOption="RAW",
                               body={"values": [[status]]}).execute()


# ── 제작 탭 ────────────────────────────────────────────────────
def read_production():
    _, rows = _rows_as_dicts("제작", PROD_COLS)
    return {r["ID"]: r for r in rows if r.get("ID")}


def upsert_production(item, page_url):
    """카드를 만든(또는 다시 만든) 건을 제작 탭에 쓴다. 상태는 '검수'로."""
    card = item["card"]
    checks = card.get("checks", [])
    need = [c["item"] for c in checks if c["result"] != "통과"]
    check_txt = "모두 통과" if not need else "확인 필요: " + ", ".join(need)
    ids = [r[0] if r else "" for r in _get("'제작'!A1:A")]
    if item["id"] in ids:
        row = ids.index(item["id"]) + 1
        _svc().values().update(spreadsheetId=_sid(), range=f"'제작'!C{row}:F{row}", valueInputOption="USER_ENTERED",
                               body={"values": [[item["format"], "검수", page_url, check_txt]]}).execute()
    else:
        _svc().values().append(spreadsheetId=_sid(), range="'제작'!A1", valueInputOption="USER_ENTERED",
                               insertDataOption="INSERT_ROWS",
                               body={"values": [[item["id"], item["title"], item["format"], "검수", page_url,
                                                 check_txt, "", "", "", ""]]}).execute()
    set_source_status(item["id"], "검수")


# ── 처음 한 번: 인증 ─────────────────────────────────────────────
def auth(client_json, sheet_id):
    import shutil
    from google_auth_oauthlib.flow import InstalledAppFlow
    CONF.mkdir(parents=True, exist_ok=True)
    shutil.copy(Path(client_json).expanduser(), CLIENT)
    flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT), SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent", access_type="offline",
                                  authorization_prompt_message="브라우저에서 버킷 계정으로 로그인하고 '허용'을 눌러 주세요.\n",
                                  success_message="허용 완료. 이 창을 닫고 터미널로 돌아가세요.")
    TOKEN.write_text(creds.to_json())
    META.write_text(json.dumps({"id": sheet_id}))
    title = _svc().get(spreadsheetId=sheet_id, fields="properties.title").execute()["properties"]["title"]
    print(f"시트 연결 완료: {title}")


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "auth":
        auth(sys.argv[2], sys.argv[3])
    else:
        print(__doc__)
