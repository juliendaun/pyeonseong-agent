"""코치 평가 켜기: 코치 비밀번호를 정하고, 교체할 Apps Script 코드를 클립보드에 넣는다.

.venv/bin/python agent/setup_coach.py
1) 코치에게 나눠 줄 비밀번호를 두 번 입력 (팀 비밀번호와 다르게. 화면에 안 보임)
2) 코드가 클립보드에 들어간다 → script.google.com 프로젝트에서 전체 선택 후 붙여넣기 → 저장
3) 배포 → 배포 관리 → 연필(수정) → 버전: 새 버전 → 배포   (주소는 그대로)
"""
import getpass
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CFG = ROOT / "site-config.js"
PRIV = Path.home() / ".config/pyeonseong-agent"

cur = json.loads(re.search(r"window\.SITE\s*=\s*(\{.*\})", CFG.read_text(encoding="utf-8"), re.S).group(1))
token = json.loads((PRIV / "decisions.json").read_text(encoding="utf-8"))["token"]
pw = getpass.getpass("코치 비밀번호 (6자 이상): ").strip()
if len(pw) < 6:
    sys.exit("6자 이상으로 정해 주세요.")
if pw != getpass.getpass("한 번 더: ").strip():
    sys.exit("두 비밀번호가 다릅니다.")
h = hashlib.sha256(pw.encode()).hexdigest()
if h == cur["passwordHash"]:
    sys.exit("팀 비밀번호와 다르게 정해 주세요. (코치는 평가만 할 수 있어야 해요)")

code = (ROOT / "apps_script/Code.gs").read_text(encoding="utf-8")
for k, v in (("__PAGE_HASH__", cur["passwordHash"]), ("__AGENT_TOKEN__", token), ("__COACH_HASH__", h)):
    code = code.replace(k, v)
subprocess.run(["pbcopy"], input=code.encode("utf-8"), check=True, env={"LANG": "en_US.UTF-8", "PATH": "/usr/bin:/bin"})

cur["coachHash"] = h
CFG.write_text("// agent/set_password.py 로 생성\nwindow.SITE = " + json.dumps(cur, ensure_ascii=False, indent=2) + ";\n", encoding="utf-8")
git = lambda *a: subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True)
git("add", "site-config.js")
git("commit", "-q", "-m", "코치 비밀번호 설정", "--", "site-config.js")
ok = git("pull", "--rebase", "--autostash", "-q").returncode == 0 and git("push", "-q").returncode == 0
print("\n✅ 새 코드를 클립보드에 넣었어요." + ("" if ok else "\n⚠️ 페이지에 올리지 못했어요. 에이전트가 다음에 올릴 때 같이 올라갑니다."))
print("이제 script.google.com 프로젝트에서 코드를 전부 지우고 붙여넣기 → 저장")
print("→ 배포 → 배포 관리 → 연필 → 버전 '새 버전' → 배포")
