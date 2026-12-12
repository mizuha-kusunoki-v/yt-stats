"""環境変数から設定を読み込む。"""
import os
from dataclasses import dataclass
from zoneinfo import ZoneInfo


def _get(name: str, required: bool = True, default: str = "") -> str:
    value = os.environ.get(name, default).strip()
    if required and not value:
        raise SystemExit(f"環境変数 {name} が未設定です。.env を確認してください。")
    return value


def _get_int(name: str, default: int | None = None) -> int:
    if default is None:
        raw = _get(name)
    else:
        raw = _get(name, required=False, default=str(default))
    try:
        return int(raw)
    except ValueError:
        raise SystemExit(f"環境変数 {name} は数値で指定してください。") from None


@dataclass(frozen=True)
class Config:
    youtube_api_key: str
    channel_id: str
    db_path: str
    tz: ZoneInfo
    discord_token: str = ""
    guild_id: int = 0
    owner_id: int = 0
    report_channel_id: int = 0
    report_hour: int = 6
    report_minute: int = 0
    # 告知機能 (announce_channel_id が 0 のときは無効)
    announce_channel_id: int = 0
    poll_seconds: int = 90
    live_debounce_seconds: int = 60
    video_window_hours: int = 48
    announce_teaser: bool = True
    # X用の下書き (空なら report_channel_id に出す / events が空なら無効)
    x_draft_channel_id: int = 0
    x_draft_events: tuple = ()
    x_hashtags: str = ""
    # 日次レポートの Analytics 欄 (既定はオフ)
    analytics_in_report: bool = False
    analytics_report_days: int = 7
    analytics_lag_days: int = 3


def load(require_discord: bool = True) -> Config:
    base = dict(
        youtube_api_key=_get("YOUTUBE_API_KEY"),
        channel_id=_get("YOUTUBE_CHANNEL_ID"),
        db_path=_get("DB_PATH", required=False, default="/data/stats.db"),
        tz=ZoneInfo(_get("TZ", required=False, default="Asia/Tokyo")),
    )
    if not require_discord:
        return Config(**base)
    return Config(
        **base,
        discord_token=_get("DISCORD_TOKEN"),
        guild_id=_get_int("DISCORD_GUILD_ID"),
        owner_id=_get_int("DISCORD_OWNER_ID"),
        report_channel_id=_get_int("DISCORD_REPORT_CHANNEL_ID"),
        report_hour=_get_int("REPORT_HOUR", 6),
        report_minute=_get_int("REPORT_MINUTE", 0),
        announce_channel_id=_get_int("ANNOUNCE_CHANNEL_ID", 0),
        poll_seconds=max(30, _get_int("POLL_SECONDS", 90)),
        live_debounce_seconds=_get_int("LIVE_DEBOUNCE_SECONDS", 60),
        video_window_hours=_get_int("VIDEO_WINDOW_HOURS", 48),
        announce_teaser=_get_int("ANNOUNCE_TEASER", 1) != 0,
        x_draft_channel_id=_get_int("X_DRAFT_CHANNEL_ID", 0),
        x_draft_events=tuple(
            e.strip()
            for e in _get("X_DRAFT_EVENTS", required=False, default="teaser,live,video").split(",")
            if e.strip() in ("teaser", "live", "video")
        ),
        x_hashtags=_get("X_HASHTAGS", required=False),
        analytics_in_report=_get_int("ANALYTICS_IN_REPORT", 0) == 1,
        analytics_report_days=max(1, _get_int("ANALYTICS_REPORT_DAYS", 7)),
        analytics_lag_days=max(1, _get_int("ANALYTICS_LAG_DAYS", 3)),
    )
