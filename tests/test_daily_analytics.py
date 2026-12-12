"""日次レポートの Analytics 欄のテスト。実行: python tests/test_daily_analytics.py (外部通信なし)"""
import asyncio
import os
import sys
import tempfile
import time
import unittest
from datetime import date, datetime
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_tmp = tempfile.TemporaryDirectory()
os.environ.update(
    YOUTUBE_API_KEY="dummy", YOUTUBE_CHANNEL_ID="UCdummy", DISCORD_TOKEN="dummy",
    DISCORD_GUILD_ID="1", DISCORD_OWNER_ID="2", DISCORD_REPORT_CHANNEL_ID="3",
    DB_PATH=os.path.join(_tmp.name, "stats.db"),
)
for k in ("ANALYTICS_IN_REPORT", "ANALYTICS_REPORT_DAYS", "ANALYTICS_LAG_DAYS", "ANALYTICS_TOKEN_PATH"):
    os.environ.pop(k, None)

import dataclasses  # noqa: E402

from app import analytics, bot, config, db, flavor, report  # noqa: E402

TODAY = date(2026, 12, 12)


class FixedDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 12, 12, 6, 0, tzinfo=tz)


def fake_query(path, **p):
    if p.get("dimensions") == "insightTrafficSourceType":
        rows = [("YT_SEARCH", 500), ("SHORTS", 300), ("EXT_URL", 100)]
        return [{"insightTrafficSourceType": k, "views": v} for k, v in rows]
    if p.get("dimensions"):
        return []
    cur = p["endDate"] == "2026-12-09"
    return [{
        "views": 1300 if cur else 1000, "estimatedMinutesWatched": 6000 if cur else 5000,
        "averageViewDuration": 200, "averageViewPercentage": 31.0 if cur else 30.0,
        "subscribersGained": 12, "subscribersLost": 2,
    }]


class Base(unittest.TestCase):
    def setUp(self):
        with db.session(bot.cfg.db_path) as conn:
            db.save_channel(conn, "2026-12-12", {"subscribers": 100, "views": 5000, "videos": 10}, "x")
        self.patch("app.bot.dt.datetime", FixedDatetime)

    def patch(self, target, value):
        p = mock.patch(target, value)
        p.start()
        self.addCleanup(p.stop)

    def enable(self, on=True):
        self.patch("app.bot.cfg", dataclasses.replace(bot.cfg, analytics_in_report=on))

    def text(self):
        return asyncio.run(bot._daily_text())

    def plain(self):
        with db.session(bot.cfg.db_path) as conn:
            return report.build_daily_report(conn)


class DailyReportTest(Base):
    def test_default_is_off_and_unchanged(self):
        self.assertFalse(config.load().analytics_in_report)
        with mock.patch("app.analytics._query") as q:
            self.assertEqual(self.text(), self.plain())
        q.assert_not_called()

    def test_block_and_period(self):
        self.enable()
        with mock.patch("app.analytics._query", fake_query):
            text = self.text()
        for s in ("2026-12-03〜12-09", "視聴回数: 1,300  (+30.0%)", "総再生時間: 100.0 時間  (+20.0%)",
                  "(+1.0pt)", "登録者の純増: +10", "YouTube検索 38%", flavor.ANALYTICS_VIEWS_SURGE):
            self.assertIn(s, text)
        outro = self.plain().split("\n")[-1]
        self.assertLess(text.index("📈"), text.index(outro))

    def test_failures_keep_report_and_hide_secrets(self):
        self.enable()
        secret = "SECRET-client-and-token"
        cases = [
            (analytics.NotConfigured(secret), flavor.REPORT_ANALYTICS_REAUTH),
            (analytics.AuthExpired(secret), flavor.REPORT_ANALYTICS_REAUTH),
            (analytics.AnalyticsError("HTTP 500 boom"), flavor.REPORT_ANALYTICS_ERROR.format(reason="HTTP 500 boom")),
            (ValueError(secret), flavor.REPORT_ANALYTICS_ERROR.format(reason="ValueError")),
        ]
        for exc, line in cases:
            with self.subTest(type(exc).__name__), mock.patch("app.analytics.fetch", side_effect=exc):
                with self.assertLogs("yt-stats") as logs:
                    text = self.text()
                self.assertEqual(text, self.plain() + "\n\n" + line)
                self.assertNotIn(secret, text + "".join(logs.output))

    def test_timeout(self):
        self.enable()
        self.patch("app.bot.ANALYTICS_TIMEOUT", 0.05)
        with mock.patch("app.analytics.fetch", lambda *a, **k: time.sleep(0.3)):
            text = self.text()
        self.assertEqual(text, self.plain() + "\n\n" + flavor.REPORT_ANALYTICS_ERROR.format(reason="TimeoutError"))

    def test_limit_drops_sources_first(self):
        with mock.patch("app.analytics._query", fake_query):
            data = analytics.fetch(bot.cfg.db_path, 7, TODAY, top_sources=3, lag=3)
        full = report.build_analytics_brief(data)
        one_less = report.build_analytics_brief(data, 2)
        with db.session(bot.cfg.db_path) as conn:
            base = report.build_daily_report(conn, 5, data)
            limit = len(base) - (len(full) - len(one_less))
            with mock.patch("app.report.DISCORD_LIMIT", limit):
                text = report.build_daily_report(conn, 5, data)
            with mock.patch("app.report.DISCORD_LIMIT", 10):
                tiny = report.build_daily_report(conn, 5, data)
        self.assertLessEqual(len(text), limit)
        self.assertNotIn("外部サイト", text)
        self.assertIn("ショート動画フィード", text)
        self.assertEqual(tiny, self.plain())


class FetchRangeTest(unittest.TestCase):
    def test_default_ends_yesterday(self):
        with mock.patch("app.analytics._query", return_value=[]):
            d = analytics.fetch("x.db", 28, TODAY)
        self.assertEqual((d["start"], d["end"]), (date(2026, 11, 14), date(2026, 12, 11)))

    def test_lag(self):
        with mock.patch("app.analytics._query", return_value=[]):
            d = analytics.fetch("x.db", 7, TODAY, lag=3)
        self.assertEqual(
            (d["prev_start"], d["prev_end"], d["start"], d["end"]),
            (date(2026, 11, 26), date(2026, 12, 2), date(2026, 12, 3), date(2026, 12, 9)),
        )


if __name__ == "__main__":
    unittest.main()
