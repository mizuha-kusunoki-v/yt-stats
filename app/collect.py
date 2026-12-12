"""1回分の収集。単体実行: python -m app.collect"""
from datetime import datetime

from . import config, db, youtube


def collect_once(cfg: config.Config, today: str | None = None) -> dict:
    now = datetime.now(cfg.tz)
    date_str = today or now.date().isoformat()

    # 先に全部取得してから書き込む (途中で失敗しても中途半端なデータを残さない)
    ch = youtube.fetch_channel(cfg.youtube_api_key, cfg.channel_id)
    ids = youtube.fetch_video_ids(cfg.youtube_api_key, ch["uploads_playlist"])
    videos = youtube.fetch_videos(cfg.youtube_api_key, ids)

    with db.session(cfg.db_path) as conn:
        db.save_channel(conn, date_str, ch, now.isoformat(timespec="seconds"))
        db.save_videos(conn, date_str, videos)

    return {
        "date": date_str,
        "subscribers": ch["subscribers"],
        "views": ch["views"],
        "videos": ch["videos"],
        "videos_collected": len(videos),
    }


if __name__ == "__main__":
    print(collect_once(config.load(require_discord=False)))
