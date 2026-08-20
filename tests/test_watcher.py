import datetime as dt

from migri_watcher.config import Config
from migri_watcher.state import WatchState
from migri_watcher.slots import Slot
from migri_watcher import watcher


def _cfg():
    return Config(telegram_bot_token="t", telegram_chat_id="1")


class FakeClient:
    def __init__(self, raw):
        self.raw = raw
    def fetch_upcoming(self, start_date):
        return self.raw


def _avail(*timestamps):
    return {"availabilities": [
        {"office": 0, "resource": 0, "startTimestamp": ts} for ts in timestamps]}


def test_run_once_alerts_on_new_in_window_slot():
    sent = []
    # 06:00Z -> 09:00 Helsinki on 2026-06-15 (within 30 days of 2026-06-03)
    raw = _avail("2026-06-15T06:00:00.000Z")
    st = WatchState()
    now = dt.datetime(2026, 6, 3, 12, 0)
    watcher.run_once(FakeClient(raw), st, _cfg(), now, send=lambda txt: sent.append(txt))
    assert len(sent) == 1
    assert "2026-06-15 09:00" in sent[0]
    # second run: already seen -> no alert
    watcher.run_once(FakeClient(raw), st, _cfg(), now, send=lambda txt: sent.append(txt))
    assert len(sent) == 1


def test_run_once_no_alert_when_out_of_window():
    sent = []
    raw = _avail("2026-09-01T06:00:00.000Z")  # ~3 months out
    st = WatchState()
    now = dt.datetime(2026, 6, 3, 12, 0)
    watcher.run_once(FakeClient(raw), st, _cfg(), now, send=lambda txt: sent.append(txt))
    assert sent == []


def test_run_once_sends_heartbeat_with_earliest():
    sent = []
    raw = _avail("2026-09-01T06:00:00.000Z")
    st = WatchState()
    now = dt.datetime(2026, 6, 3, 9, 5)  # heartbeat hour
    watcher.run_once(FakeClient(raw), st, _cfg(), now, send=lambda txt: sent.append(txt))
    assert any("earliest" in t.lower() for t in sent)
    assert any("2026-09-01" in t for t in sent)


def test_run_once_failure_alerts_at_threshold():
    sent = []
    class Boom:
        def fetch_upcoming(self, start_date): raise OSError("down")
    st = WatchState()
    now = dt.datetime(2026, 6, 3, 12, 0)
    for _ in range(9):
        watcher.run_once(Boom(), st, _cfg(), now, send=lambda txt: sent.append(txt))
    assert sent == []
    watcher.run_once(Boom(), st, _cfg(), now, send=lambda txt: sent.append(txt))
    assert len(sent) == 1 and "trouble" in sent[0].lower()


def test_format_alert_contains_key_info():
    slot = Slot(dt.datetime(2026, 6, 15, 9, 0), office_name="Tampere")
    msg = watcher.format_alert(slot, _cfg())
    assert "Tampere" in msg
    assert "2026-06-15 09:00" in msg
    assert _cfg().home_url in msg
