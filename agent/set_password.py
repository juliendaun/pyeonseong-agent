"""페이지 입장 비밀번호와 버튼 기록(Apps Script) 주소를 site-config.js 에 쓴다.

python agent/set_password.py                    → 비밀번호 바꾸기 (입력창에서 입력, 화면에 안 보임)
                                                  바꾸면 apps_script/Code.gs 의 PAGE_HASH 도 새 값으로 다시 배포해야 한다
python agent/set_password.py --decisions URL    → 버튼 기록 웹 앱 주소 저장

비밀번호는 SHA-256 해시로만 저장된다. 페이지를 가볍게 가리는 용도이며,
공개 저장소의 데이터 파일 자체를 숨기지는 않는다.
"""
import getpass
import hashlib
import json
import re
import sys
from pathlib import Path

CFG = Path(__file__).resolve().parent.parent / "site-config.js"
cur = {}
if CFG.exists():
    m = re.search(r"window\.SITE\s*=\s*(\{.*\})", CFG.read_text(encoding="utf-8"), re.S)
    cur = json.loads(m.group(1)) if m else {}

if "--decisions" in sys.argv:
    cur["decisionsUrl"] = sys.argv[sys.argv.index("--decisions") + 1]
else:
    pw = getpass.getpass("새 비밀번호: ")
    if pw != getpass.getpass("한 번 더: "):
        sys.exit("두 비밀번호가 다릅니다.")
    cur["passwordHash"] = hashlib.sha256(pw.encode()).hexdigest()

cur.pop("sheetUrl", None)
cur.pop("sheetSecret", None)
cur.setdefault("decisionsUrl", "")
CFG.write_text("// agent/set_password.py 로 생성\nwindow.SITE = " +
               json.dumps(cur, ensure_ascii=False, indent=2) + ";\n", encoding="utf-8")
print("site-config.js 저장 완료")
