"""HTTP client for the Vihta/Migri booking API (stdlib only)."""
from __future__ import annotations

import http.cookiejar
import json
import urllib.parse
import urllib.request

from .config import Config


class MigriClient:
    def __init__(self, config: Config):
        self.cfg = config
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar)
        )

    def _headers(self) -> dict:
        return {
            "Content-Type": "application/json",
            "User-Agent": self.cfg.user_agent,
            "Accept": "application/json",
            "Origin": "https://migri.vihta.com",
            "Referer": "https://migri.vihta.com/public/migri/",
        }

    def _post(self, url: str, body: bytes, timeout: int = 20):
        req = urllib.request.Request(url, data=body, headers=self._headers(), method="POST")
        with self.opener.open(req, timeout=timeout) as resp:
            return resp.read().decode()

    def create_session(self) -> None:
        self._post(self.cfg.base_url + "/sessions", b"{}")

    def fetch_upcoming(self, start_date: str):
        self.create_session()
        params = urllib.parse.urlencode({
            "mode": self.cfg.mode,
            "office_id": self.cfg.office_id,
            "start_date": start_date,
            "start_hours": 0,
            "end_hours": 24,
            "max_amount": 24,
        })
        url = f"{self.cfg.base_url}/upcoming/services?{params}"
        body = json.dumps({
            "serviceSelections": [{"values": [self.cfg.service_id]}] * self.cfg.persons,
            "extraServices": [],
        }).encode()
        raw = self._post(url, body)
        return json.loads(raw)
