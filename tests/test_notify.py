from unittest import mock

from migri_watcher import notify


def test_send_telegram_posts_to_bot_api():
    captured = {}

    class FakeResp:
        def read(self): return b'{"ok":true}'
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def fake_urlopen(req, timeout=0):
        captured["url"] = req.full_url
        captured["data"] = req.data
        return FakeResp()

    with mock.patch.object(notify.urllib.request, "urlopen", fake_urlopen):
        ok = notify.send_telegram("TOK", "42", "hello")

    assert ok is True
    assert "botTOK/sendMessage" in captured["url"]
    assert b"chat_id=42" in captured["data"]
    assert b"hello" in captured["data"]


def test_send_telegram_returns_false_on_error():
    def boom(req, timeout=0):
        raise OSError("network down")

    with mock.patch.object(notify.urllib.request, "urlopen", boom):
        assert notify.send_telegram("TOK", "42", "hi") is False
