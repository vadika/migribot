import io
import json
from unittest import mock

from migri_watcher.api import MigriClient
from migri_watcher.config import Config


def _cfg():
    return Config(telegram_bot_token="t", telegram_chat_id="1")


def test_fetch_upcoming_builds_request_and_parses_json():
    calls = []

    def fake_open(req, timeout=0):
        calls.append((req.full_url, req.data, req.method))
        if req.full_url.endswith("/sessions"):
            body = b"{}"
        else:
            body = json.dumps({"availabilities": [
                {"office": 0, "resource": 0,
                 "startTimestamp": "2026-08-19T09:00:00.000Z"}]}).encode()
        return io.BytesIO(body)

    client = MigriClient(_cfg())
    with mock.patch.object(client.opener, "open", fake_open):
        raw = client.fetch_upcoming("2026-06-03")

    assert raw["availabilities"][0]["startTimestamp"] == "2026-08-19T09:00:00.000Z"
    # session created before slot fetch
    assert calls[0][0].endswith("/sessions")
    # slot request carries the right query params, 3 serviceSelections, extraServices
    slot_url, slot_body, method = calls[1]
    assert "mode=FAMILY" in slot_url
    assert "office_id=08d44a6b-af37-4a30-8462-1d6f5fc5cd61" in slot_url
    assert "start_date=2026-06-03" in slot_url
    assert method == "POST"
    payload = json.loads(slot_body)
    assert len(payload["serviceSelections"]) == 3
    assert payload["extraServices"] == []
