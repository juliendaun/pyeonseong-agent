"""Gmail 읽기 권한을 한 번 허용받아 GitHub Secrets 에 바로 등록하는 도구 (로컬에서 1회 실행).

  python agent/get_gmail_token.py ~/Downloads/client_secret_xxx.json --repo 계정/저장소

1. 브라우저가 열리면 보도자료를 받는 팀 Gmail 계정으로 로그인 → '허용'
2. 발급된 값 3개(GMAIL_CLIENT_ID, GMAIL_CLIENT_SECRET, GMAIL_REFRESH_TOKEN)를
   gh CLI 로 저장소 Secrets 에 바로 넣는다. 화면에는 출력하지 않는다.
   (--repo 없이 실행하면 화면에 출력만 한다)
"""
import argparse
import json
import os
import shutil
import subprocess

from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]

ap = argparse.ArgumentParser()
ap.add_argument("client_json")
ap.add_argument("--repo")
args = ap.parse_args()

info = json.load(open(os.path.expanduser(args.client_json)))
client = info.get("installed") or info.get("web")
flow = InstalledAppFlow.from_client_secrets_file(os.path.expanduser(args.client_json), SCOPES)
creds = flow.run_local_server(port=0, prompt="consent", access_type="offline",
                              authorization_prompt_message="브라우저에서 팀 Gmail 계정으로 로그인하고 '허용'을 눌러 주세요.\n",
                              success_message="허용 완료. 이 창을 닫고 터미널로 돌아가세요.")
if not creds.refresh_token:
    raise SystemExit("리프레시 토큰을 받지 못했습니다. 다시 실행해 주세요.")

values = {
    "GMAIL_CLIENT_ID": client["client_id"],
    "GMAIL_CLIENT_SECRET": client["client_secret"],
    "GMAIL_REFRESH_TOKEN": creds.refresh_token,
}
if args.repo:
    gh = shutil.which("gh") or os.path.expanduser("~/.local/bin/gh")
    for name, value in values.items():
        subprocess.run([gh, "secret", "set", name, "-R", args.repo], input=value.encode(), check=True)
    print("\nGitHub Secrets 등록 완료:", ", ".join(values))
else:
    print("\nGitHub Secrets 에 아래 세 값을 등록하세요:\n")
    for name, value in values.items():
        print(f"{name} = {value}")
