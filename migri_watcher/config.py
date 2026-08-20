"""Configuration loading. Secrets come from config.local or env; never committed."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Config:
    telegram_bot_token: str
    telegram_chat_id: str
    base_url: str = "https://migri.vihta.com/public/migri/api"
    home_url: str = "https://migri.vihta.com/public/migri/#/home"
    office_id: str = "08d44a6b-af37-4a30-8462-1d6f5fc5cd61"
    office_name: str = "Tampere"
    service_id: str = "3e03034d-a44b-4771-b1e5-2c4a6f581b7d"
    mode: str = "FAMILY"
    persons: int = 3
    window_days: int = 30
    poll_interval_seconds: int = 300
    poll_jitter_seconds: int = 30
    heartbeat_hours: tuple = (9, 21)
    state_path: str = "state.json"
    user_agent: str = (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
    )


_INT_KEYS = {"PERSONS", "WINDOW_DAYS", "POLL_INTERVAL_SECONDS", "POLL_JITTER_SECONDS"}


def _read_file(path: Path) -> dict:
    values = {}
    if path and Path(path).exists():
        for line in Path(path).read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            values[key.strip()] = val.strip()
    return values


def load_config(path="config.local", env=None) -> Config:
    env = os.environ if env is None else env
    merged = _read_file(Path(path))
    merged.update({k: v for k, v in env.items() if k in _all_keys()})

    token = merged.get("TELEGRAM_BOT_TOKEN")
    chat = merged.get("TELEGRAM_CHAT_ID")
    if not token:
        raise ValueError("TELEGRAM_BOT_TOKEN is required (config.local or env)")
    if not chat:
        raise ValueError("TELEGRAM_CHAT_ID is required (config.local or env)")

    kwargs = {"telegram_bot_token": token, "telegram_chat_id": chat}
    for key, attr in _OPTIONAL.items():
        if key in merged and merged[key] != "":
            kwargs[attr] = int(merged[key]) if key in _INT_KEYS else merged[key]
    return Config(**kwargs)


_OPTIONAL = {
    "BASE_URL": "base_url",
    "HOME_URL": "home_url",
    "OFFICE_ID": "office_id",
    "OFFICE_NAME": "office_name",
    "SERVICE_ID": "service_id",
    "MODE": "mode",
    "PERSONS": "persons",
    "WINDOW_DAYS": "window_days",
    "POLL_INTERVAL_SECONDS": "poll_interval_seconds",
    "POLL_JITTER_SECONDS": "poll_jitter_seconds",
    "STATE_PATH": "state_path",
    "USER_AGENT": "user_agent",
}


def _all_keys():
    return {"TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", *_OPTIONAL.keys()}
