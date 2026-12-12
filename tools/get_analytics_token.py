#!/usr/bin/env python3
"""YouTube Analytics の認証 (1回だけ、ブラウザのあるPCで実行する)。

使い方:
    python get_analytics_token.py client_secret_xxxx.json

ブラウザが開くので、チャンネル所有者のGoogleアカウントでログインして許可する。
成功すると、同じフォルダに analytics_token.json ができる。これをミニPCの
~/services/yt-stats/data/ に置けば、bot が使えるようになる。

標準ライブラリだけで動く (pip install は不要)。トークンは画面に表示しない。
"""
import base64
import hashlib
import http.server
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from datetime import date, timedelta

SCOPE = "https://www.googleapis.com/auth/yt-analytics.readonly"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REPORTS_URL = "https://youtubeanalytics.googleapis.com/v2/reports"
OUT_NAME = "analytics_token.json"
WAIT_SECONDS = 300


def die(msg: str) -> None:
    print(f"エラー: {msg}", file=sys.stderr)
    sys.exit(1)


def load_client(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        die(f"{path} を読み込めません。ダウンロードした client_secret_*.json を指定してください。")
    client = data.get("installed")
    if not client:
        die("このJSONは「デスクトップ アプリ」用ではありません。クライアントの種類を確認してください。")
    for k in ("client_id", "client_secret"):
        if not client.get(k):
            die(f"JSONに {k} がありません。")
    return client


class Handler(http.server.BaseHTTPRequestHandler):
    result: dict = {}
    expected_state = ""

    def do_GET(self):  # noqa: N802
        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        if "code" not in q and "error" not in q:
            self.send_response(404)
            self.end_headers()
            return
        ok = False
        if q.get("state", [""])[0] != self.expected_state:
            Handler.result = {"error": "state が一致しません"}
        elif "error" in q:
            Handler.result = {"error": q["error"][0]}
        else:
            Handler.result = {"code": q["code"][0]}
            ok = True
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        text = "認証が完了しました。このタブは閉じて構いません。" if ok else "認証に失敗しました。ターミナルを確認してください。"
        self.wfile.write(f"<!doctype html><meta charset=utf-8><p>{text}</p>".encode())

    def log_message(self, *args):  # URLに認可コードが含まれるので、ログを出さない
        pass


def post_form(url: str, fields: dict) -> dict:
    req = urllib.request.Request(url, data=urllib.parse.urlencode(fields).encode(), method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            err = json.load(e).get("error", "")
        except ValueError:
            err = ""
        die(f"トークンの取得に失敗しました (HTTP {e.code} {err})")
    except urllib.error.URLError as e:
        die(f"通信エラー: {type(e.reason).__name__}")


def check(access_token: str) -> None:
    """取れたトークンで、実際にデータが読めるか確かめる。"""
    end = date.today() - timedelta(days=1)
    start = end - timedelta(days=6)
    qs = urllib.parse.urlencode(
        {"ids": "channel==MINE", "startDate": start.isoformat(), "endDate": end.isoformat(), "metrics": "views"}
    )
    req = urllib.request.Request(f"{REPORTS_URL}?{qs}", headers={"Authorization": f"Bearer {access_token}"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            body = json.load(r)
    except urllib.error.HTTPError as e:
        print(f"! 動作確認に失敗しました (HTTP {e.code})。")
        if e.code == 403:
            print("  チャンネル所有者のアカウントで認証したか、確認してください。")
        print("  トークンは保存しますが、bot で /analytics を試して確認してください。")
        return
    rows = body.get("rows") or [[0]]
    print(f"動作確認OK: 直近7日の視聴回数 = {rows[0][0]:,}")


def main() -> None:
    if len(sys.argv) != 2:
        die("使い方: python get_analytics_token.py client_secret_xxxx.json")
    client = load_client(sys.argv[1])

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    server.timeout = 5
    redirect_uri = f"http://127.0.0.1:{server.server_port}"
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    Handler.expected_state = secrets.token_urlsafe(16)

    url = AUTH_URL + "?" + urllib.parse.urlencode(
        {
            "client_id": client["client_id"],
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": SCOPE,
            "access_type": "offline",
            "prompt": "consent",  # 毎回リフレッシュトークンを発行させる
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": Handler.expected_state,
        }
    )
    print("ブラウザを開きます。チャンネル所有者のGoogleアカウントでログインして、許可してください。")
    print("(「このアプリは Google で確認されていません」と出たら、「詳細」→「yt-stats に移動」で進みます)")
    print("開かない場合は、次のURLをブラウザに貼ってください:\n")
    print(url + "\n")
    webbrowser.open(url)

    deadline = time.time() + WAIT_SECONDS
    while not Handler.result and time.time() < deadline:
        server.handle_request()
    server.server_close()
    if not Handler.result:
        die("時間切れです。もう一度実行してください。")
    if "error" in Handler.result:
        die(f"認証に失敗しました: {Handler.result['error']}")

    tok = post_form(
        TOKEN_URL,
        {
            "code": Handler.result["code"],
            "client_id": client["client_id"],
            "client_secret": client["client_secret"],
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
            "code_verifier": verifier,
        },
    )
    if not tok.get("refresh_token"):
        die(
            "リフレッシュトークンが返りませんでした。https://myaccount.google.com/permissions で "
            "yt-stats のアクセスを削除してから、もう一度実行してください。"
        )

    out = {
        "client_id": client["client_id"],
        "client_secret": client["client_secret"],
        "refresh_token": tok["refresh_token"],
        "scope": tok.get("scope", SCOPE),
    }
    fd = os.open(OUT_NAME, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(out, f)
    print(f"\n{OUT_NAME} を保存しました ({os.path.abspath(OUT_NAME)})。")
    check(tok["access_token"])
    print("\nこのファイルは秘密情報です。チャットやGitに載せず、ミニPCの data/ に置いてください。")


if __name__ == "__main__":
    main()
