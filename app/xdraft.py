"""X (旧Twitter) 用の下書きを作る。APIは使わず、投稿画面を開くリンクを出すだけ。

自分専用チャンネルに「文面」と「その文面が入った投稿画面を開くリンク」を出し、
最後の投稿ボタンは自分で押す。APIの費用がかからず、自動投稿のルールにも当たらない。
"""
from datetime import datetime
from urllib.parse import quote
from zoneinfo import ZoneInfo

from . import flavor, notify

X_LIMIT = 280  # 重み付けした文字数の上限 (日本語は1文字=2)
URL_WEIGHT = 23  # XはどんなURLも23文字として数える
WEEKDAYS = "月火水木金土日"


def _weight(ch: str) -> int:
    o = ord(ch)
    if o <= 4351 or 8192 <= o <= 8205 or 8208 <= o <= 8223 or 8242 <= o <= 8247:
        return 1
    return 2


def weighted_len(text: str) -> int:
    """URLを含まない部分の、Xでの文字数。"""
    return sum(_weight(c) for c in text)


def _fit(text: str, limit: int) -> str:
    """limit (重み付き) に収まるよう、末尾を「…」で切り詰める。"""
    if weighted_len(text) <= limit:
        return text
    ellipsis = "…"
    out, used = [], _weight(ellipsis)  # 「…」の分 (Xの数え方では2文字分)
    for c in text:
        if used + _weight(c) > limit:
            break
        out.append(c)
        used += _weight(c)
    return "".join(out) + ellipsis


def fmt_jst(iso: str | None, tz: ZoneInfo) -> str:
    if not iso:
        return "(時刻未定)"
    d = datetime.fromisoformat(iso).astimezone(tz)
    return f"{d.month}/{d.day}({WEEKDAYS[d.weekday()]}) {d:%H:%M}〜"


def build_text(action: notify.Action, tz: ZoneInfo, hashtags: str = "") -> str:
    template = {"teaser": flavor.X_TEASER, "live": flavor.X_LIVE, "video": flavor.X_VIDEO}[action.op]
    when = fmt_jst(action.scheduled_start, tz)
    tail = f"\n{hashtags.strip()}" if hashtags.strip() else ""
    url = notify.url(action.video_id)
    # タイトル以外の分 (URLは23固定) を引いて、タイトルが入る余地を決める
    overhead = weighted_len(template.format(title="", url="", when=when) + tail) + URL_WEIGHT
    title = _fit(action.title.replace("\n", " "), max(X_LIMIT - overhead, 10))
    return template.format(title=title, url=url, when=when) + tail


def intent_link(text: str) -> str:
    return "https://x.com/intent/post?text=" + quote(text, safe="")


def render_draft(action: notify.Action, tz: ZoneInfo, hashtags: str = "") -> str:
    """自分専用チャンネルに出すメッセージ全体。Discordの2000文字上限に収める。"""
    text = build_text(action, tz, hashtags)
    link = flavor.DRAFT_OPEN.format(link=intent_link(text))
    header = flavor.DRAFT_HEADER.format(label=flavor.DRAFT_LABELS[action.op])
    shown = text.replace("```", "'''")
    full = f"{header}\n```\n{shown}\n```\n{link}"
    # リンクが長くて入りきらないときは、文面の表示を省いてリンクだけ出す
    return full if len(full) <= 1900 else f"{header}\n{link}"
