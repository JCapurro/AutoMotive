import asyncio

from config import startup_warnings
from pipeline.ads_outbox import run_ads_outbox

SECRET = "s" * 32


def run(coro):
    return asyncio.run(coro)


def make(due: bool, status: int = 200, body=None):
    calls = []

    async def is_due():
        calls.append("due")
        return due

    async def post(url, secret):
        calls.append((url, secret))
        return status, body

    return calls, is_due, post


def test_asks_the_web_only_when_rows_are_due():
    calls, due, post = make(due=False)
    assert run(run_ads_outbox("https://eseauto.com.ar", SECRET, due=due, post=post)) is None
    assert calls == ["due"]

    calls, due, post = make(due=True, body={"claimed": 2, "sent": {"meta": 2, "x": 0, "ga": 1}, "retrying": 0})
    assert run(run_ads_outbox("https://eseauto.com.ar", SECRET, due=due, post=post)) == 200
    assert calls == ["due", ("https://eseauto.com.ar/api/ads/drain", SECRET)]


def test_off_without_the_web_or_a_long_enough_secret():
    for base, secret in (("", SECRET), ("https://eseauto.com.ar", ""), ("https://eseauto.com.ar", "short")):
        calls, due, post = make(due=True)
        assert run(run_ads_outbox(base, secret, due=due, post=post)) is None
        assert calls == []


def test_a_failed_drain_is_reported_without_raising(caplog):
    calls, due, post = make(due=True, status=503)
    assert run(run_ads_outbox("https://eseauto.com.ar", SECRET, due=due, post=post)) == 503
    assert "HTTP 503" in caplog.text
    assert SECRET not in caplog.text


def test_startup_warns_when_the_secret_is_missing():
    env = {"WEB_BASE_URL": "https://eseauto.com.ar", "ALERT_LINK_SECRET": "a" * 32, "RESEND_API_KEY": "k",
           "EMAIL_FROM": "e", "TELEGRAM_TOKEN": "t", "TELEGRAM_ADMIN_CHAT_ID": "1", "LLM_PROVIDER": "openai",
           "OPENAI_API_KEY": "k", "GEOCODING_ENABLED": True}
    assert any("ADS_DRAIN_SECRET" in w for w in startup_warnings(env))
    assert not any("ADS_DRAIN_SECRET" in w for w in startup_warnings({**env, "ADS_DRAIN_SECRET": SECRET}))


def test_rows_due_reads_the_dict_row_of_the_pool(monkeypatch):
    import contextlib

    import pipeline.ads_outbox as outbox

    class Cursor:
        def __init__(self, row):
            self.row = row

        async def fetchone(self):
            return self.row

    class Conn:
        def __init__(self, row):
            self.row = row

        async def execute(self, sql):
            return Cursor(self.row)

    for row, expected in (({"due": True}, True), ({"due": False}, False), (None, False)):
        @contextlib.asynccontextmanager
        async def connection(row=row):
            yield Conn(row)

        monkeypatch.setattr(outbox.db, "connection", connection)
        assert run(outbox.rows_due()) is expected
