"""Send a Telegram message via the Bot API (stdlib only)."""
from __future__ import annotations

import logging
import urllib.parse
import urllib.request

log = logging.getLogger(__name__)


def send_telegram(token: str, chat_id: str, text: str, timeout: int = 20) -> bool:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    data = urllib.parse.urlencode({
        "chat_id": chat_id,
        "text": text,
        "disable_web_page_preview": "false",
    }).encode()
    try:
        req = urllib.request.Request(url, data=data, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            resp.read()
        return True
    except Exception as e:  # noqa: BLE001 - notifier must never crash the loop
        log.warning("Telegram send failed: %s", e)
        return False
