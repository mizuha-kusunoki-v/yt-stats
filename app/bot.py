"""Discord bot 本体。日次の自動収集＋スラッシュコマンド。"""
import asyncio
import datetime as dt
import io
import logging

import discord
from discord import app_commands
from discord.ext import tasks

from . import analytics, collect, config, db, flavor, notify, report, xdraft, youtube

log = logging.getLogger("yt-stats")
cfg = config.load()
NO_MENTIONS = discord.AllowedMentions.none()  # タイトルに @everyone 等が入っていても鳴らさない
_poll_failures = 0


class StatsClient(discord.Client):
    def __init__(self) -> None:
        super().__init__(intents=discord.Intents.default())
        self.tree = app_commands.CommandTree(self)

    async def setup_hook(self) -> None:
        guild = discord.Object(id=cfg.guild_id)
        self.tree.copy_global_to(guild=guild)  # サーバー限定登録なので即時反映される
        await self.tree.sync(guild=guild)
        daily_report.start()
        if cfg.announce_channel_id:
            announce_poll.start()
        else:
            log.info("ANNOUNCE_CHANNEL_ID が未設定のため、告知機能は無効です")


client = StatsClient()
tree = client.tree


# ---- 共通処理 -------------------------------------------------------------

def _read(fn, *args):
    with db.session(cfg.db_path) as conn:
        return fn(conn, *args)


def _safe_error(e: Exception) -> str:
    # APIキー等が混ざらないよう、既知の例外以外は型名だけ出す
    if isinstance(e, (youtube.YouTubeError, analytics.AnalyticsError)):
        return str(e)
    return type(e).__name__


def owner_only():
    async def predicate(interaction: discord.Interaction) -> bool:
        return interaction.user.id == cfg.owner_id

    return app_commands.check(predicate)


@tree.error
async def on_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    if isinstance(error, app_commands.CheckFailure):
        msg = "このコマンドは使えません。"
    else:
        log.error("command error", exc_info=error)
        msg = "エラーが発生しました。ログを確認してください。"
    if interaction.response.is_done():
        await interaction.followup.send(msg, ephemeral=True)
    else:
        await interaction.response.send_message(msg, ephemeral=True)


# ---- 日次レポート ---------------------------------------------------------

ANALYTICS_TIMEOUT = 60


async def _report_analytics() -> tuple[dict | None, str | None]:
    """日次レポート用の (Analytics のデータ, 失敗の1行)。例外は外に出さない。"""
    if not cfg.analytics_in_report:
        return None, None
    try:
        today = dt.datetime.now(cfg.tz).date()
        data = await asyncio.wait_for(
            asyncio.to_thread(
                analytics.fetch, cfg.db_path, cfg.analytics_report_days, today,
                top_sources=3, lag=cfg.analytics_lag_days,
            ),
            ANALYTICS_TIMEOUT,
        )
        report.build_analytics_brief(data)  # 整形できないデータも、ここで失敗扱いにする
        return data, None
    except (analytics.NotConfigured, analytics.AuthExpired) as e:
        log.warning("daily analytics skipped: %s", type(e).__name__)
        return None, flavor.REPORT_ANALYTICS_REAUTH
    except Exception as e:  # noqa: BLE001
        reason = " ".join(_safe_error(e).split())[:200]
        log.warning("daily analytics skipped: %s", reason)
        return None, flavor.REPORT_ANALYTICS_ERROR.format(reason=reason)


async def _daily_text() -> str:
    """DB の最新状態から、日次レポートの全文を作る (収集はしない)。"""
    data, note = await _report_analytics()
    return await asyncio.to_thread(_read, report.build_daily_report, 5, data, note)


@tasks.loop(time=dt.time(hour=cfg.report_hour, minute=cfg.report_minute, tzinfo=cfg.tz))
async def daily_report():
    channel = client.get_channel(cfg.report_channel_id) or await client.fetch_channel(
        cfg.report_channel_id
    )
    try:
        await asyncio.to_thread(collect.collect_once, cfg)
        text = await _daily_text()
    except Exception as e:  # noqa: BLE001
        log.exception("daily collect failed")
        await channel.send(flavor.ERROR.format(reason=_safe_error(e)))
        return
    await channel.send(text)


@daily_report.before_loop
async def _before_daily_report():
    await client.wait_until_ready()


# ---- 配信・動画の告知 -------------------------------------------------------

def _poll_plan() -> list[notify.Action]:
    """YouTube を確認して、投稿すべきものを決める (別スレッドで実行)。"""
    now = dt.datetime.now(dt.timezone.utc)
    opts = notify.Options(
        teaser=cfg.announce_teaser,
        debounce_seconds=cfg.live_debounce_seconds,
        video_window_hours=cfg.video_window_hours,
    )
    with db.session(cfg.db_path) as conn:
        bootstrapped = db.setting_get(conn, "announce_bootstrapped") == "1"
    ids = youtube.fetch_recent_upload_ids(
        cfg.youtube_api_key, youtube.uploads_playlist_id(cfg.channel_id), 15 if bootstrapped else 50
    )
    details = youtube.fetch_video_details(cfg.youtube_api_key, ids)
    with db.session(cfg.db_path) as conn:
        if not bootstrapped:
            notify.bootstrap(conn, details, now)
        actions = notify.plan(conn, details, now, opts)
        db.setting_set(conn, "last_poll", now.isoformat(timespec="seconds"))
    return actions


async def _execute(action: notify.Action) -> None:
    channel = client.get_channel(cfg.announce_channel_id) or await client.fetch_channel(
        cfg.announce_channel_id
    )
    text = notify.render(action)
    message_id = action.message_id
    if action.op == "teaser_edit":
        try:
            msg = await channel.fetch_message(action.message_id)
            await msg.edit(content=text, allowed_mentions=NO_MENTIONS)
        except discord.NotFound:
            message_id = None  # 投稿が消されている。もう書き換えない
    else:
        msg = await channel.send(text, allowed_mentions=NO_MENTIONS)
        message_id = msg.id
    await asyncio.to_thread(_read, notify.record, action, message_id)
    log.info("announced %s %s", action.op, action.video_id)
    if action.op in cfg.x_draft_events:  # 失敗しても、告知の記録には影響させない
        try:
            await _send_x_draft(action)
        except Exception:  # noqa: BLE001
            log.exception("x draft failed")


async def _send_x_draft(action: notify.Action) -> None:
    channel_id = cfg.x_draft_channel_id or cfg.report_channel_id
    channel = client.get_channel(channel_id) or await client.fetch_channel(channel_id)
    text = xdraft.render_draft(action, cfg.tz, cfg.x_hashtags)
    await channel.send(text, allowed_mentions=NO_MENTIONS, suppress_embeds=True)


@tasks.loop(seconds=cfg.poll_seconds)
async def announce_poll():
    global _poll_failures
    try:
        actions = await asyncio.to_thread(_poll_plan)
        for action in actions:
            await _execute(action)
        _poll_failures = 0
    except Exception as e:  # noqa: BLE001
        _poll_failures += 1
        log.exception("announce poll failed (%d)", _poll_failures)
        if _poll_failures == 5:  # 続けて失敗したときだけ、自分専用チャンネルに1回知らせる
            try:
                channel = client.get_channel(cfg.report_channel_id) or await client.fetch_channel(
                    cfg.report_channel_id
                )
                await channel.send(flavor.WARN_POLL.format(reason=_safe_error(e)))
            except Exception:  # noqa: BLE001
                log.exception("warning post failed")


@announce_poll.before_loop
async def _before_announce_poll():
    await client.wait_until_ready()


def _notify_status(conn) -> str:
    if not cfg.announce_channel_id:
        return "告知機能は未設定です (.env の ANNOUNCE_CHANNEL_ID が空)。"
    enabled = db.setting_get(conn, "notify_enabled", "1") == "1"
    last = db.setting_get(conn, "last_poll", "まだ確認していません")
    lines = [f"告知: {'オン' if enabled else 'オフ'}", f"最後に確認した時刻 (UTC): {last}", "", "直近に検知したもの:"]
    rows = db.announce_recent(conn, 5)
    if not rows:
        lines.append("(なし)")
    for r in rows:
        flags = "".join(
            m for m, k in (("予", "teaser_sent"), ("開", "live_sent"), ("動", "video_sent")) if r[k]
        )
        lines.append(f"- [{r['state']}] {r['title'][:40]} (通知済み: {flags or 'なし'})")
    return "\n".join(lines)


# ---- スラッシュコマンド -----------------------------------------------------

@tree.command(name="notify", description="ファンサーバー告知のオン/オフと状態確認")
@app_commands.describe(action="操作")
@app_commands.choices(
    action=[
        app_commands.Choice(name="状態を見る", value="status"),
        app_commands.Choice(name="オンにする", value="on"),
        app_commands.Choice(name="オフにする (検知は続け、投稿だけ止める)", value="off"),
    ]
)
@owner_only()
async def notify_cmd(interaction: discord.Interaction, action: str = "status"):
    await interaction.response.defer(ephemeral=True)

    def work():
        with db.session(cfg.db_path) as conn:
            if action in ("on", "off"):
                db.setting_set(conn, "notify_enabled", "1" if action == "on" else "0")
            return _notify_status(conn)

    text = await asyncio.to_thread(work)
    await interaction.followup.send(text, ephemeral=True)

@tree.command(name="stats", description="最新のチャンネル統計を表示")
@owner_only()
async def stats(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    text = await asyncio.to_thread(_read, report.build_summary)
    await interaction.followup.send(text, ephemeral=True)


@tree.command(name="videos", description="再生数が伸びた動画ランキング")
@app_commands.describe(days="何日間の伸びを見るか (1〜90)")
@owner_only()
async def videos(interaction: discord.Interaction, days: app_commands.Range[int, 1, 90] = 7):
    await interaction.response.defer(ephemeral=True)
    text = await asyncio.to_thread(_read, report.build_video_ranking, days)
    await interaction.followup.send(text, ephemeral=True)


@tree.command(name="graph", description="推移グラフを表示")
@app_commands.describe(metric="表示する指標", days="何日分か (7〜365)")
@app_commands.choices(
    metric=[
        app_commands.Choice(name="登録者数", value="subscribers"),
        app_commands.Choice(name="総再生数", value="views"),
    ]
)
@owner_only()
async def graph(
    interaction: discord.Interaction,
    metric: str = "subscribers",
    days: app_commands.Range[int, 7, 365] = 30,
):
    await interaction.response.defer(ephemeral=True)
    png = await asyncio.to_thread(_read, report.build_chart, metric, days)
    if png is None:
        await interaction.followup.send("グラフにするデータがまだ足りません (2日分以上必要です)。", ephemeral=True)
        return
    await interaction.followup.send(file=discord.File(io.BytesIO(png), filename="graph.png"), ephemeral=True)


@tree.command(name="collect", description="今すぐ収集を実行して結果を表示")
@owner_only()
async def collect_now(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    try:
        await asyncio.to_thread(collect.collect_once, cfg)
    except Exception as e:  # noqa: BLE001
        log.exception("manual collect failed")
        await interaction.followup.send(f"⚠️ 収集に失敗しました: {_safe_error(e)}", ephemeral=True)
        return
    text = await asyncio.to_thread(_read, report.build_summary)
    await interaction.followup.send(text, ephemeral=True)


@tree.command(name="report", description="日次レポートの全文を確認 (投稿せず、自分にだけ表示)")
@owner_only()
async def report_preview(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    text = await _daily_text()
    await interaction.followup.send(text, ephemeral=True, allowed_mentions=NO_MENTIONS)


@tree.command(name="analytics", description="YouTube Analytics (視聴時間・維持率・流入元など)")
@app_commands.describe(days="何日間を見るか (7〜90)")
@owner_only()
async def analytics_cmd(interaction: discord.Interaction, days: app_commands.Range[int, 7, 90] = 28):
    await interaction.response.defer(ephemeral=True)
    today = dt.datetime.now(cfg.tz).date()
    try:
        data = await asyncio.to_thread(analytics.fetch, cfg.db_path, days, today)
    except analytics.NotConfigured:
        await interaction.followup.send(flavor.ANALYTICS_NOT_CONFIGURED, ephemeral=True)
        return
    except analytics.AuthExpired:
        await interaction.followup.send(flavor.ANALYTICS_AUTH_EXPIRED, ephemeral=True)
        return
    except Exception as e:  # noqa: BLE001
        log.exception("analytics failed")
        await interaction.followup.send(flavor.ANALYTICS_ERROR.format(reason=_safe_error(e)), ephemeral=True)
        return
    await interaction.followup.send(report.build_analytics(data), ephemeral=True)


if __name__ == "__main__":
    client.run(cfg.discord_token)
