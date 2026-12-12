"""YouTube Analytics API (OAuth) から、視聴時間・維持率・流入元などを取得する。

認証は tools/get_analytics_token.py で1回だけ行い、できた analytics_token.json を
データフォルダ (既定: DB と同じフォルダ) に置く。この中のリフレッシュトークンで、
アクセストークンを必要なときに取り直す。
"""
import json
import os
import threading
import time
from datetime import date, timedelta

import requests

TOKEN_URL = "https://oauth2.googleapis.com/token"
REPORTS_URL = "https://youtubeanalytics.googleapis.com/v2/reports"
TOKEN_FILE = "analytics_token.json"

TOTAL_METRICS = "views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,subscribersGained,subscribersLost"
TOTAL_KEYS = TOTAL_METRICS.split(",")

# insightTrafficSourceType の表示名 (未知の値はそのまま出す)
TRAFFIC_LABELS = {
    "ADVERTISING": "広告",
    "CAMPAIGN_CARD": "カード",
    "END_SCREEN": "終了画面",
    "EXT_URL": "外部サイト・SNS",
    "HASHTAGS": "ハッシュタグ",
    "LIVE_REDIRECT": "ライブリダイレクト",
    "NOTIFICATION": "通知",
    "NO_LINK_EMBEDDED": "埋め込み",
    "NO_LINK_OTHER": "不明・直接",
    "PLAYLIST": "再生リスト",
    "PROMOTED": "プロモーション",
    "RELATED_VIDEO": "関連動画",
    "SHORTS": "ショート動画フィード",
    "SUBSCRIBER": "登録チャンネル(ホーム等)",
    "YT_CHANNEL": "チャンネルページ",
    "YT_OTHER_PAGE": "YouTubeのその他のページ",
    "YT_PLAYLIST_PAGE": "再生リストページ",
    "YT_SEARCH": "YouTube検索",
    "VIDEO_REMIXES": "リミックス",
    "SOUND_PAGE": "サウンドページ",
    "STORIES": "ストーリー",
}

SUBSCRIBED_LABELS = {"SUBSCRIBED": "登録者", "UNSUBSCRIBED": "未登録の視聴者"}


class AnalyticsError(Exception):
    """取得失敗。メッセージに秘密情報が含まれないようにしてある。"""


class NotConfigured(AnalyticsError):
    """トークンファイルが無い。"""


class AuthExpired(AnalyticsError):
    """リフレッシュトークンが無効になった。認証のやり直しが必要。"""


_lock = threading.Lock()
_cache: dict = {"token": None, "expires": 0.0}


def token_path(db_path: str) -> str:
    return os.environ.get("ANALYTICS_TOKEN_PATH") or os.path.join(os.path.dirname(db_path) or ".", TOKEN_FILE)


def _load_creds(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            creds = json.load(f)
    except FileNotFoundError:
        raise NotConfigured(f"{path} がありません") from None
    except (OSError, ValueError):
        raise AnalyticsError("トークンファイルを読み込めません (壊れている可能性があります)") from None
    for k in ("client_id", "client_secret", "refresh_token"):
        if not creds.get(k):
            raise AnalyticsError(f"トークンファイルに {k} がありません。認証をやり直してください")
    return creds


def _access_token(path: str) -> str:
    with _lock:
        if _cache["token"] and time.time() < _cache["expires"] - 60:
            return _cache["token"]
        creds = _load_creds(path)
        try:
            r = requests.post(
                TOKEN_URL,
                data={
                    "client_id": creds["client_id"],
                    "client_secret": creds["client_secret"],
                    "refresh_token": creds["refresh_token"],
                    "grant_type": "refresh_token",
                },
                timeout=20,
            )
        except requests.RequestException as e:
            raise AnalyticsError(f"トークン更新: 通信エラー ({type(e).__name__})") from None
        if r.status_code != 200:
            try:
                err = r.json().get("error", "")
            except ValueError:
                err = ""
            if err == "invalid_grant":
                raise AuthExpired("リフレッシュトークンが無効になっています")
            raise AnalyticsError(f"トークン更新: HTTP {r.status_code} {err}".strip())
        body = r.json()
        _cache["token"] = body["access_token"]
        _cache["expires"] = time.time() + int(body.get("expires_in", 3600))
        return _cache["token"]


def reset_cache() -> None:
    with _lock:
        _cache.update(token=None, expires=0.0)


def _query(path: str, **params) -> list[dict]:
    """レポートを取得し、行を {列名: 値} の辞書のリストにして返す。"""
    token = _access_token(path)
    try:
        r = requests.get(
            REPORTS_URL,
            params={"ids": "channel==MINE", **params},
            headers={"Authorization": f"Bearer {token}"},
            timeout=30,
        )
    except requests.RequestException as e:
        raise AnalyticsError(f"通信エラー ({type(e).__name__})") from None
    if r.status_code == 401:
        reset_cache()
        raise AuthExpired("認可が拒否されました (HTTP 401)")
    if r.status_code != 200:
        try:
            msg = r.json()["error"]["message"]
        except Exception:  # noqa: BLE001
            msg = r.text[:200]
        hint = ""
        if r.status_code == 403:
            hint = " (チャンネル所有者のアカウントで認証したか、確認してください)"
        raise AnalyticsError(f"HTTP {r.status_code} {msg}{hint}")
    body = r.json()
    names = [h["name"] for h in body.get("columnHeaders", [])]
    return [dict(zip(names, row)) for row in body.get("rows") or []]


def _totals(path: str, start: date, end: date) -> dict:
    rows = _query(
        path, startDate=start.isoformat(), endDate=end.isoformat(), metrics=TOTAL_METRICS
    )
    row = rows[0] if rows else {}
    return {k: row.get(k) for k in TOTAL_KEYS}


def fetch_brief(db_path: str, today: date, days: int = 7, lag: int = 2, top_sources: int = 3) -> dict:
    """日次レポート用の軽量版。終わりを lag 日前にずらして、未確定分の影響を減らす。

    クエリは 合計(今期・前期) と 流入元 の3本だけ。
    """
    path = token_path(db_path)
    end = today - timedelta(days=lag)
    start = end - timedelta(days=days - 1)
    prev_end = start - timedelta(days=1)
    prev_start = prev_end - timedelta(days=days - 1)
    cur = _totals(path, start, end)
    prev = _totals(path, prev_start, prev_end)
    sources = _query(
        path, dimensions="insightTrafficSourceType", metrics="views,estimatedMinutesWatched",
        sort="-views", maxResults=top_sources, startDate=start.isoformat(), endDate=end.isoformat(),
    )
    return {
        "start": start, "end": end, "days": days,
        "prev_start": prev_start, "prev_end": prev_end,
        "cur": cur, "prev": prev, "sources": sources,
    }


def fetch(db_path: str, days: int, today: date, top_sources: int = 6) -> dict:
    """直近 days 日 (昨日まで) と、その1つ前の同じ長さの期間を比較できる形で返す。

    Analytics は直近1〜3日が確定前のことがあるので、最新の数日は少なめに出る場合がある。
    """
    path = token_path(db_path)
    end = today - timedelta(days=1)
    start = end - timedelta(days=days - 1)
    prev_end = start - timedelta(days=1)
    prev_start = prev_end - timedelta(days=days - 1)

    cur = _totals(path, start, end)
    prev = _totals(path, prev_start, prev_end)
    span = dict(startDate=start.isoformat(), endDate=end.isoformat())
    sources = _query(
        path, dimensions="insightTrafficSourceType", metrics="views,estimatedMinutesWatched",
        sort="-views", maxResults=top_sources, **span,
    )
    subscribed = _query(
        path, dimensions="subscribedStatus", metrics="views,estimatedMinutesWatched", **span
    )
    return {
        "start": start, "end": end, "days": days,
        "prev_start": prev_start, "prev_end": prev_end,
        "cur": cur, "prev": prev, "sources": sources, "subscribed": subscribed,
    }
