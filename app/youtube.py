"""YouTube Data API v3 (APIキーのみで読める公開統計) の取得。"""
import requests

API = "https://www.googleapis.com/youtube/v3"


class YouTubeError(Exception):
    """取得失敗。メッセージにAPIキーが含まれないようにしてある。"""


def _get(key: str, path: str, **params) -> dict:
    try:
        r = requests.get(f"{API}/{path}", params={**params, "key": key}, timeout=20)
    except requests.RequestException as e:
        # 例外メッセージにはURL(=APIキー)が入るので、型名だけ残す
        raise YouTubeError(f"{path}: 通信エラー ({type(e).__name__})") from None
    if r.status_code != 200:
        try:
            msg = r.json()["error"]["message"]
        except Exception:
            msg = r.text[:200]
        raise YouTubeError(f"{path}: HTTP {r.status_code} {msg}")
    return r.json()


def _int(value):
    return int(value) if value is not None else None


def fetch_channel(key: str, channel_id: str) -> dict:
    data = _get(key, "channels", part="statistics,contentDetails", id=channel_id)
    items = data.get("items") or []
    if not items:
        raise YouTubeError("チャンネルが見つかりません。YOUTUBE_CHANNEL_ID を確認してください。")
    item = items[0]
    st = item["statistics"]
    return {
        "subscribers": None if st.get("hiddenSubscriberCount") else _int(st.get("subscriberCount")),
        "views": _int(st.get("viewCount")),
        "videos": _int(st.get("videoCount")),
        "uploads_playlist": item["contentDetails"]["relatedPlaylists"]["uploads"],
    }


def fetch_video_ids(key: str, uploads_playlist: str) -> list[str]:
    ids: list[str] = []
    token = None
    while True:
        params = dict(part="contentDetails", playlistId=uploads_playlist, maxResults=50)
        if token:
            params["pageToken"] = token
        data = _get(key, "playlistItems", **params)
        ids += [i["contentDetails"]["videoId"] for i in data.get("items", [])]
        token = data.get("nextPageToken")
        if not token:
            return ids


def fetch_videos(key: str, ids: list[str]) -> list[dict]:
    videos: list[dict] = []
    for i in range(0, len(ids), 50):
        chunk = ids[i : i + 50]
        data = _get(key, "videos", part="snippet,statistics", id=",".join(chunk))
        for item in data.get("items", []):
            st = item.get("statistics", {})
            videos.append(
                {
                    "video_id": item["id"],
                    "title": item["snippet"]["title"],
                    "published_at": item["snippet"].get("publishedAt"),
                    "views": _int(st.get("viewCount")),
                    "likes": _int(st.get("likeCount")),
                    "comments": _int(st.get("commentCount")),
                }
            )
    return videos


def uploads_playlist_id(channel_id: str) -> str:
    """チャンネルID (UC...) からアップロード一覧のプレイリストID (UU...) を作る。"""
    if not channel_id.startswith("UC"):
        raise YouTubeError("チャンネルIDは UC から始まる形式で指定してください。")
    return "UU" + channel_id[2:]


def fetch_recent_upload_ids(key: str, uploads_playlist: str, limit: int = 15) -> list[str]:
    data = _get(key, "playlistItems", part="contentDetails",
                playlistId=uploads_playlist, maxResults=min(limit, 50))
    return [i["contentDetails"]["videoId"] for i in data.get("items", [])]


def fetch_video_details(key: str, ids: list[str]) -> list[dict]:
    """告知判定用: 公開設定・配信状態・予定時刻を含む詳細。"""
    out: list[dict] = []
    for i in range(0, len(ids), 50):
        data = _get(key, "videos", part="snippet,status,liveStreamingDetails",
                    id=",".join(ids[i : i + 50]))
        for item in data.get("items", []):
            sn = item["snippet"]
            ls = item.get("liveStreamingDetails") or {}
            out.append(
                {
                    "video_id": item["id"],
                    "title": sn["title"],
                    "published_at": sn.get("publishedAt"),
                    "privacy": (item.get("status") or {}).get("privacyStatus"),
                    "live_state": sn.get("liveBroadcastContent", "none"),  # upcoming/live/none
                    "is_live_type": bool(ls),  # 配信・プレミア (終了後のアーカイブも True)
                    "scheduled_start": ls.get("scheduledStartTime"),
                }
            )
    return out
