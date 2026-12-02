"""Gmail 읽기 권한 리프레시 토큰을 한 번 발급받는 도구 (로컬에서 1회 실행).

1. Google Cloud 콘솔에서 'OAuth 클라이언트 ID(데스크톱 앱)'를 만들고 JSON을 내려받는다.
2. python agent/get_gmail_token.py client_secret.json
3. 열리는 브라우저에서 팀 계정으로 로그인 → '허용'
4. 출력되는 세 값을 GitHub 저장소 Settings → Secrets 에 등록한다.
   (비밀번호는 어디에도 저장되지 않는다)
"""
import json
import sys

from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]

flow = InstalledAppFlow.from_client_secrets_file(sys.argv[1], SCOPES)
creds = flow.run_local_server(port=0, prompt="consent", access_type="offline")
info = json.load(open(sys.argv[1]))
client = info.get("installed") or info.get("web")
print("\nGitHub Secrets 에 아래 세 값을 등록하세요:\n")
print("GMAIL_CLIENT_ID     =", client["client_id"])
print("GMAIL_CLIENT_SECRET =", client["client_secret"])
print("GMAIL_REFRESH_TOKEN =", creds.refresh_token)
