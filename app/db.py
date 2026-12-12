"""SQLite への保存と集計クエリ。"""
import os
import sqlite3
from contextlib import contextmanager

SCHEMA = """
CREATE TABLE IF NOT EXISTS channel_daily (
    date        TEXT PRIMARY KEY,   -- 収集日 (YYYY-MM-DD, 設定タイムゾーン)
    subscribers INTEGER,            -- 非公開設定の場合は NULL
    views       INTEGER,
    videos      INTEGER,
    fetched_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS videos (
    video_id     TEXT PRIMARY KEY,
    title        TEXT NOT NULL,
    published_at TEXT
);
CREATE TABLE IF NOT EXISTS video_daily (
    date     TEXT NOT NULL,
    video_id TEXT NOT NULL,
    views    INTEGER,
    likes    INTEGER,
    comments INTEGER,
    PRIMARY KEY (date, video_id)
);
-- 告知の状態管理 (二重投稿を防ぐ)
CREATE TABLE IF NOT EXISTS announce (
    video_id          TEXT PRIMARY KEY,
    state             TEXT,      -- 最後に見た状態: upcoming / live / none
    title             TEXT,
    scheduled_start   TEXT,
    teaser_sent       INTEGER NOT NULL DEFAULT 0,
    teaser_message_id INTEGER,
    live_sent         INTEGER NOT NULL DEFAULT 0,
    video_sent        INTEGER NOT NULL DEFAULT 0,
    live_since        TEXT,      -- 「配信中」を最初に見た時刻 (待機時間の起点)
    first_seen        TEXT
);
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT
);
"""


@contextmanager
def session(path: str):
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript(SCHEMA)
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def save_channel(conn, date: str, ch: dict, fetched_at: str) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO channel_daily(date, subscribers, views, videos, fetched_at)"
        " VALUES (?, ?, ?, ?, ?)",
        (date, ch["subscribers"], ch["views"], ch["videos"], fetched_at),
    )


def save_videos(conn, date: str, videos: list[dict]) -> None:
    for v in videos:
        conn.execute(
            "INSERT INTO videos(video_id, title, published_at) VALUES (?, ?, ?)"
            " ON CONFLICT(video_id) DO UPDATE SET"
            " title = excluded.title, published_at = excluded.published_at",
            (v["video_id"], v["title"], v["published_at"]),
        )
        conn.execute(
            "INSERT OR REPLACE INTO video_daily(date, video_id, views, likes, comments)"
            " VALUES (?, ?, ?, ?, ?)",
            (date, v["video_id"], v["views"], v["likes"], v["comments"]),
        )


def channel_latest(conn):
    return conn.execute(
        "SELECT * FROM channel_daily ORDER BY date DESC LIMIT 1"
    ).fetchone()


def channel_earliest(conn):
    return conn.execute(
        "SELECT * FROM channel_daily ORDER BY date ASC LIMIT 1"
    ).fetchone()


def channel_on_or_before(conn, date: str):
    return conn.execute(
        "SELECT * FROM channel_daily WHERE date <= ? ORDER BY date DESC LIMIT 1",
        (date,),
    ).fetchone()


def channel_series(conn, since: str):
    return conn.execute(
        "SELECT date, subscribers, views, videos FROM channel_daily"
        " WHERE date >= ? ORDER BY date",
        (since,),
    ).fetchall()


def video_growth(conn, latest: str, base: str, limit: int):
    """base 日から latest 日までの再生数の伸びが大きい動画。

    base 日に記録が無い動画 (期間中に公開されたもの) は 0 からの増加として扱う。
    """
    return conn.execute(
        """
        SELECT v.title AS title,
               cur.views AS views,
               cur.views - COALESCE(
                   (SELECT b.views FROM video_daily b
                     WHERE b.video_id = cur.video_id AND b.date <= ?
                     ORDER BY b.date DESC LIMIT 1), 0) AS delta
          FROM video_daily cur
          JOIN videos v ON v.video_id = cur.video_id
         WHERE cur.date = ? AND cur.views IS NOT NULL
         ORDER BY delta DESC, cur.views DESC
         LIMIT ?
        """,
        (base, latest, limit),
    ).fetchall()


# ---- 設定 / 告知状態 -------------------------------------------------------

def setting_get(conn, key: str, default: str | None = None):
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def setting_set(conn, key: str, value: str) -> None:
    conn.execute("INSERT OR REPLACE INTO settings(key, value) VALUES (?, ?)", (key, value))


_ANNOUNCE_COLS = {
    "state", "title", "scheduled_start", "teaser_sent", "teaser_message_id",
    "live_sent", "video_sent", "live_since",
}


def announce_get(conn, video_id: str):
    return conn.execute("SELECT * FROM announce WHERE video_id = ?", (video_id,)).fetchone()


def announce_insert(conn, video_id: str, *, state, title, scheduled_start, first_seen, sent: bool = False):
    """sent=True なら、通知済み扱いで登録する (既存動画の取り込み用)。"""
    flag = 1 if sent else 0
    conn.execute(
        "INSERT OR IGNORE INTO announce(video_id, state, title, scheduled_start, teaser_sent,"
        " live_sent, video_sent, first_seen) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (video_id, state, title, scheduled_start, flag, flag, flag, first_seen),
    )


def announce_update(conn, video_id: str, **fields) -> None:
    unknown = set(fields) - _ANNOUNCE_COLS
    if unknown:
        raise ValueError(f"unknown announce columns: {unknown}")
    sets = ", ".join(f"{k} = ?" for k in fields)
    conn.execute(f"UPDATE announce SET {sets} WHERE video_id = ?", (*fields.values(), video_id))


def announce_recent(conn, limit: int = 5):
    return conn.execute(
        "SELECT * FROM announce ORDER BY first_seen DESC LIMIT ?", (limit,)
    ).fetchall()
