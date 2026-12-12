"""配信・動画の告知を決めるロジック。Discord には依存せず、DB と入力だけで動く。

流れ:
  予約枠 (upcoming) を見つけた  → 予告を1回投稿。タイトル/予定時刻が変われば投稿を書き換える
  配信中 (live) になった        → 一定時間 (待機時間) 続いたら、開始を1回投稿
  新しい動画を公開した          → 公開から一定時間以内なら、1回投稿
いずれも video_id ごとに記録するので、再起動しても二重に投稿しない。
"""
from dataclasses import dataclass
from datetime import datetime

from . import db, flavor


@dataclass
class Options:
    teaser: bool = True
    debounce_seconds: int = 60
    video_window_hours: int = 48


@dataclass
class Action:
    op: str  # teaser / teaser_edit / live / video
    video_id: str
    title: str
    scheduled_start: str | None = None
    message_id: int | None = None  # teaser_edit のとき、書き換える投稿


def url(video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}"


def _when(iso: str | None) -> str:
    if not iso:
        return "(時刻未定)"
    ts = int(datetime.fromisoformat(iso).timestamp())
    return f"<t:{ts}:F> (<t:{ts}:R>)"  # Discord が閲覧者の時刻表示に変換する


def render(a: Action) -> str:
    template = {
        "teaser": flavor.ANNOUNCE_TEASER,
        "teaser_edit": flavor.ANNOUNCE_TEASER,
        "live": flavor.ANNOUNCE_LIVE,
        "video": flavor.ANNOUNCE_VIDEO,
    }[a.op]
    return template.format(title=a.title, url=url(a.video_id), when=_when(a.scheduled_start))


def _is_recent(published_at: str | None, now: datetime, hours: int) -> bool:
    if not published_at:
        return False
    return (now - datetime.fromisoformat(published_at)).total_seconds() <= hours * 3600


def bootstrap(conn, details: list[dict], now: datetime) -> None:
    """初回だけ: 既存の動画を「通知済み」として取り込み、過去分が一斉に流れるのを防ぐ。

    予約枠・配信中のものは取り込まない (通常どおり告知の対象にする)。
    """
    for d in details:
        if d["live_state"] == "none":
            db.announce_insert(conn, d["video_id"], state="none", title=d["title"],
                               scheduled_start=d["scheduled_start"], first_seen=now.isoformat(),
                               sent=True)
    db.setting_set(conn, "announce_bootstrapped", "1")


def plan(conn, details: list[dict], now: datetime, opts: Options) -> list[Action]:
    """今回の確認結果から、投稿すべきものを返す。状態の更新もここで行う。

    投稿の成功後に record() を呼ぶまで、投稿済みとは記録しない (失敗したら次回やり直す)。
    """
    enabled = db.setting_get(conn, "notify_enabled", "1") == "1"
    now_iso = now.isoformat()
    actions: list[Action] = []

    for d in details:
        if d["privacy"] != "public":
            continue
        vid, state = d["video_id"], d["live_state"]

        row = db.announce_get(conn, vid)
        if row is None:
            db.announce_insert(conn, vid, state=state, title=d["title"],
                               scheduled_start=d["scheduled_start"], first_seen=now_iso)
            row = db.announce_get(conn, vid)
            # 初めて見たのに既に終わっている配信や、古い動画は通知しない
            if state == "none" and (
                d["is_live_type"] or not _is_recent(d["published_at"], now, opts.video_window_hours)
            ):
                db.announce_update(conn, vid, teaser_sent=1, live_sent=1, video_sent=1)
                continue

        if state == "none":
            db.announce_update(conn, vid, state="none", live_since=None)
            if not d["is_live_type"] and not row["video_sent"]:
                if enabled:
                    actions.append(Action("video", vid, d["title"]))
                else:
                    db.announce_update(conn, vid, video_sent=1)

        elif state == "upcoming":
            db.announce_update(conn, vid, state="upcoming", live_since=None)
            if not row["teaser_sent"]:
                if not opts.teaser:
                    continue
                if enabled:
                    actions.append(Action("teaser", vid, d["title"], d["scheduled_start"]))
                else:
                    db.announce_update(conn, vid, teaser_sent=1)
            elif (enabled and row["teaser_message_id"]
                  and (row["title"] != d["title"] or row["scheduled_start"] != d["scheduled_start"])):
                actions.append(Action("teaser_edit", vid, d["title"], d["scheduled_start"],
                                      message_id=row["teaser_message_id"]))

        elif state == "live":
            if row["live_sent"]:
                db.announce_update(conn, vid, state="live")
                continue
            since = row["live_since"] if row["state"] == "live" and row["live_since"] else now_iso
            db.announce_update(conn, vid, state="live", live_since=since)
            waited = (now - datetime.fromisoformat(since)).total_seconds()
            if waited >= opts.debounce_seconds:
                if enabled:
                    actions.append(Action("live", vid, d["title"]))
                else:
                    db.announce_update(conn, vid, live_sent=1)

    return actions


def record(conn, a: Action, message_id: int | None) -> None:
    """投稿に成功したあとに呼ぶ。"""
    if a.op == "teaser":
        db.announce_update(conn, a.video_id, teaser_sent=1, teaser_message_id=message_id,
                           title=a.title, scheduled_start=a.scheduled_start)
    elif a.op == "teaser_edit":
        db.announce_update(conn, a.video_id, title=a.title, scheduled_start=a.scheduled_start)
    elif a.op == "live":
        db.announce_update(conn, a.video_id, live_sent=1)
    elif a.op == "video":
        db.announce_update(conn, a.video_id, video_sent=1)
