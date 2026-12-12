"""DB の内容から、Discord に出すテキストとグラフを作る。"""
import io
import random
from datetime import date, timedelta

from . import db, flavor

TITLES = {"subscribers": "Subscribers", "views": "Total views"}


def _iso(d: date) -> str:
    return d.isoformat()


def _num(n) -> str:
    return "-" if n is None else f"{n:,}"


def _signed(n) -> str:
    if n is None:
        return "-"
    if n == 0:
        return "±0"
    return f"+{n:,}" if n > 0 else f"{n:,}"


def _short(title: str, limit: int = 40) -> str:
    return title if len(title) <= limit else title[: limit - 1] + "…"


def _prev_row(conn, latest: str, days: int):
    """latest の days 日前以前で最も新しい行。無ければ最古の行 (latest 自身は除く)。

    戻り値は (行, 実際の日数差)。比較できなければ (None, 0)。
    """
    target = _iso(date.fromisoformat(latest) - timedelta(days=days))
    row = db.channel_on_or_before(conn, target)
    if row is None:
        row = db.channel_earliest(conn)
        if row is None or row["date"] >= latest:
            return None, 0
    span = (date.fromisoformat(latest) - date.fromisoformat(row["date"])).days
    return row, span


def _delta(cur, prev, key):
    if prev is None or cur[key] is None or prev[key] is None:
        return None
    return cur[key] - prev[key]


def _day_label(span: int) -> str:
    return "前日比" if span == 1 else f"{span}日前比"


def _week_label(span: int) -> str:
    return "7日間" if span == 7 else f"直近{span}日間"


def _growth_lines(conn, latest: str, base: str, limit: int) -> list[str]:
    rows = [r for r in db.video_growth(conn, latest, base, limit) if r["delta"] > 0]
    if not rows:
        return ["(期間中に再生数が増えた動画はありません)"]
    return [
        f"{i}. {_short(r['title'])}  {_signed(r['delta'])} (累計 {_num(r['views'])})"
        for i, r in enumerate(rows, 1)
    ]


def build_summary(conn, top: int = 5) -> str:
    cur = db.channel_latest(conn)
    if cur is None:
        return "まだデータがありません。/collect で最初の収集を実行してください。"
    latest = cur["date"]
    d1, s1 = _prev_row(conn, latest, 1)
    d7, s7 = _prev_row(conn, latest, 7)

    lines = [f"📊 YouTube統計 ({latest} 時点)"]
    for label, key in (("登録者数", "subscribers"), ("総再生数", "views"), ("公開動画数", "videos")):
        if d1 is None:
            cmp_text = "比較データなし"
        else:
            cmp_text = f"{_day_label(s1)} {_signed(_delta(cur, d1, key))}"
            if d7 is not None and s7 != s1:
                cmp_text += f" / {_week_label(s7)} {_signed(_delta(cur, d7, key))}"
        lines.append(f"{label}: {_num(cur[key])}  ({cmp_text})")

    if d7 is not None:
        lines += ["", f"🔥 {_week_label(s7)}で再生数が伸びた動画 TOP{top}"]
        lines += _growth_lines(conn, latest, d7["date"], top)
    else:
        lines += ["", "履歴が1日分しかないため、比較は明日以降に表示されます。"]

    if cur["subscribers"] is not None and cur["subscribers"] >= 1000:
        lines += ["", "※ 登録者数は1,000人を超えると上位3桁に丸められます (YouTubeの仕様)"]
    return "\n".join(lines)


DISCORD_LIMIT = 2000


def build_daily_report(
    conn, top: int = 5, analytics_data: dict | None = None, analytics_note: str | None = None
) -> str:
    """日次投稿用。数字の部分は build_summary と同じで、前後に使い魔の口上を付ける。

    analytics_data があれば締めの口上の前に Analytics の要点を、analytics_note があれば末尾に1行を足す。
    2,000文字を超えるときは、流入元 → 一言 → 欄全体の順に削る。統計部分は削らない。
    """
    head, tail = _daily_parts(conn, top)
    blocks = [None]
    if analytics_data:
        shown = len(analytics_data["sources"])
        blocks = [build_analytics_brief(analytics_data, n) for n in range(shown, -1, -1)]
        blocks += [build_analytics_brief(analytics_data, 0, comment=False), None]
    for block in blocks:
        text = "\n".join([*head, *(["", block] if block else []), *tail])
        if len(text) + (len(analytics_note) + 2 if analytics_note else 0) <= DISCORD_LIMIT:
            break
    if analytics_note and len(text) + len(analytics_note) + 2 <= DISCORD_LIMIT:
        text += "\n\n" + analytics_note
    return text


def _daily_parts(conn, top: int) -> tuple[list[str], list[str]]:
    """Analytics 欄の前に置く行と、後ろ (締めの口上) の行。"""
    summary = build_summary(conn, top)
    cur = db.channel_latest(conn)
    if cur is None:
        return [summary], []
    rng = random.Random(cur["date"])  # 同じ日なら同じ口上になる
    comments = []
    d1, _ = _prev_row(conn, cur["date"], 1)
    if d1 is not None:
        sub = _delta(cur, d1, "subscribers")
        if sub is not None:
            pool = flavor.SUBS_UP if sub > 0 else flavor.SUBS_DOWN if sub < 0 else flavor.SUBS_FLAT
            comments.append(rng.choice(pool).format(n=f"{abs(sub):,}"))
        new_videos = _delta(cur, d1, "videos")
        if new_videos is not None and new_videos > 0:
            comments.append(rng.choice(flavor.NEW_VIDEO).format(n=new_videos))
    parts = [rng.choice(flavor.INTROS), "", summary]
    if comments:
        parts += ["", *comments]
    return parts, ["", rng.choice(flavor.OUTROS)]


def build_video_ranking(conn, days: int, limit: int = 10) -> str:
    cur = db.channel_latest(conn)
    if cur is None:
        return "まだデータがありません。"
    latest = cur["date"]
    base, span = _prev_row(conn, latest, days)
    if base is None:
        return "履歴が1日分しかないため、比較は明日以降に表示されます。"
    lines = [f"🎬 {_week_label(span) if span != days else f'{days}日間'}で再生数が伸びた動画 TOP{limit}"]
    lines += _growth_lines(conn, latest, base["date"], limit)
    return "\n".join(lines)


def build_chart(conn, metric: str, days: int) -> bytes | None:
    """折れ線グラフ(PNG)。点が2つ未満なら None。ラベルは文字化け回避のため英語。"""
    latest = db.channel_latest(conn)
    if latest is None:
        return None
    since = _iso(date.fromisoformat(latest["date"]) - timedelta(days=days))
    rows = [r for r in db.channel_series(conn, since) if r[metric] is not None]
    if len(rows) < 2:
        return None

    from matplotlib.figure import Figure

    fig = Figure(figsize=(8, 4))
    ax = fig.subplots()
    ax.plot([date.fromisoformat(r["date"]) for r in rows], [r[metric] for r in rows],
            marker="o", linewidth=2)
    ax.set_title(f"{TITLES[metric]} (last {days} days)")
    ax.grid(True, alpha=0.3)
    fig.autofmt_xdate()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=120, bbox_inches="tight")
    return buf.getvalue()


# ---- YouTube Analytics (OAuth) -------------------------------------------

def _pct_change(cur, prev) -> str:
    if cur is None or not prev:
        return "比較なし"
    return f"{(cur - prev) / prev * 100:+.1f}%"


def _dur(seconds) -> str:
    if seconds is None:
        return "-"
    s = int(round(seconds))
    return f"{s // 60}分{s % 60:02d}秒"


def build_analytics_brief(data: dict, max_sources: int = 3, comment: bool = True) -> str:
    """日次レポートに付ける、Analytics の要点 (数行)。"""
    from . import analytics

    cur, prev = data["cur"], data["prev"]
    views = cur["views"]
    lines = [f"📈 Analytics ({data['start']}〜{data['end']:%m-%d} / 前の{data['days']}日間と比較)"]
    lines.append(f"視聴回数: {_num(views)}  ({_pct_change(views, prev['views'])})")
    m, pm = cur["estimatedMinutesWatched"], prev["estimatedMinutesWatched"]
    hours = None if m is None else m / 60
    prev_hours = None if pm is None else pm / 60
    lines.append(
        f"総再生時間: {'-' if hours is None else f'{hours:,.1f}'} 時間  ({_pct_change(hours, prev_hours)})"
    )
    apv, apv_prev = cur["averageViewPercentage"], prev["averageViewPercentage"]
    if apv is not None:
        diff = "比較なし" if apv_prev is None else f"{apv - apv_prev:+.1f}pt"
        lines.append(f"平均視聴率: {apv:.1f}%  ({diff})")
    gained, lost = cur["subscribersGained"], cur["subscribersLost"]
    if gained is not None and lost is not None:
        lines.append(f"登録者の純増: {_signed(gained - lost)}  (+{gained:,} / -{lost:,})")
    if data["sources"][:max_sources] and views:
        tops = []
        for r in data["sources"][:max_sources]:
            name = analytics.TRAFFIC_LABELS.get(r["insightTrafficSourceType"], r["insightTrafficSourceType"])
            tops.append(f"{name} {(r.get('views') or 0) / views * 100:.0f}%")
        lines.append("流入元: " + " / ".join(tops))
    if comment and views is not None and prev["views"] and (views - prev["views"]) / prev["views"] >= 0.2:
        lines.append(flavor.ANALYTICS_VIEWS_SURGE)
    return "\n".join(lines)


def build_analytics(data: dict) -> str:
    """analytics.fetch の結果を、Discord に出す文章にする。"""
    from . import analytics  # 循環import回避と、未使用時の読み込み省略

    cur, prev = data["cur"], data["prev"]
    lines = [
        f"📈 YouTube Analytics ({data['start']}〜{data['end']} / {data['days']}日間)",
        f"前の期間: {data['prev_start']}〜{data['prev_end']} と比較",
        "",
    ]
    views = cur["views"]
    lines.append(f"視聴回数: {_num(views)}  ({_pct_change(views, prev['views'])})")
    m = cur["estimatedMinutesWatched"]
    hours = None if m is None else m / 60
    prev_hours = None if prev["estimatedMinutesWatched"] is None else prev["estimatedMinutesWatched"] / 60
    lines.append(
        f"総再生時間: {'-' if hours is None else f'{hours:,.1f}'} 時間  ({_pct_change(hours, prev_hours)})"
    )
    lines.append(
        f"平均視聴時間: {_dur(cur['averageViewDuration'])}  "
        f"({_pct_change(cur['averageViewDuration'], prev['averageViewDuration'])})"
    )
    apv, apv_prev = cur["averageViewPercentage"], prev["averageViewPercentage"]
    if apv is None:
        lines.append("平均視聴率: -")
    else:
        diff = "比較なし" if apv_prev is None else f"{apv - apv_prev:+.1f}pt"
        lines.append(f"平均視聴率: {apv:.1f}%  ({diff})")
    gained, lost = cur["subscribersGained"], cur["subscribersLost"]
    if gained is not None and lost is not None:
        lines.append(f"登録者: +{gained:,} / -{lost:,}  (純増 {_signed(gained - lost)})")

    total_views = sum(r.get("views") or 0 for r in data["sources"]) or None
    if data["sources"]:
        lines += ["", "🔎 流入元 (視聴回数)"]
        for i, r in enumerate(data["sources"], 1):
            name = analytics.TRAFFIC_LABELS.get(r["insightTrafficSourceType"], r["insightTrafficSourceType"])
            v = r.get("views") or 0
            share = f" ({v / views * 100:.1f}%)" if views else ""
            lines.append(f"{i}. {name}: {v:,}{share}")
        if total_views and views and total_views < views:
            lines.append("(上位のみ表示。割合は全体の視聴回数に対するものです)")

    if data["subscribed"]:
        sv = {r["subscribedStatus"]: r.get("views") or 0 for r in data["subscribed"]}
        s_total = sum(sv.values())
        if s_total:
            parts = []
            for key, label in analytics.SUBSCRIBED_LABELS.items():
                if key in sv:
                    parts.append(f"{label} {sv[key] / s_total * 100:.1f}%")
            lines += ["", "👥 視聴者の内訳 (視聴回数ベース)", " / ".join(parts)]

    lines += ["", "※ 直近1〜3日は集計が確定しておらず、少なめに出ることがあります"]
    return "\n".join(lines)
