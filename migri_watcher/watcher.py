"""Watcher cycle + message formatting + main loop."""
from __future__ import annotations

import datetime as dt
import logging
import random
import time

from .api import MigriClient
from .config import Config
from .notify import send_telegram
from .slots import parse_slots, slot_key, in_window, earliest
from .state import WatchState, load_state, save_state

log = logging.getLogger(__name__)
FAILURE_THRESHOLD = 10


def format_alert(slot, cfg: Config) -> str:
    when = slot.start.strftime("%Y-%m-%d %H:%M")
    office = slot.office_name or "Tampere"
    return (
        "🟢 Migri slot free!\n"
        f"Pysyvä oleskelulupa · {office} · {cfg.persons} perheenjäsentä\n"
        f"📅 {when}\n"
        f"Book now: {cfg.home_url}\n"
        "(slots go fast — book immediately)"
    )


def format_heartbeat(earliest_slot, cfg: Config) -> str:
    if earliest_slot is None:
        return "💤 Migri watcher alive. Earliest available slot now: none returned."
    when = earliest_slot.start.strftime("%Y-%m-%d %H:%M")
    return f"💤 Migri watcher alive. Earliest available slot now: {when} ({earliest_slot.office_name or 'Tampere'})."


def run_once(client, state: WatchState, cfg: Config, now: dt.datetime, send) -> None:
    """One poll cycle. `send` is a callable(text)->None used for all messages."""
    today = now.date()
    try:
        raw = client.fetch_upcoming(today.isoformat())
    except Exception as e:  # noqa: BLE001
        log.warning("fetch failed: %s", e)
        if state.record_failure(FAILURE_THRESHOLD):
            send("⚠️ Migri watcher having trouble reaching the booking API.")
        return

    state.record_success()
    slots = parse_slots(raw, office_name=cfg.office_name)

    # alerts for new in-window slots
    for slot in sorted(slots, key=lambda s: s.start):
        if in_window(slot, today, cfg.window_days):
            key = slot_key(slot)
            if state.is_new(key):
                send(format_alert(slot, cfg))
                state.mark_seen(key, today)

    # heartbeats (twice daily) with earliest available slot, window-independent
    for hour in state.due_heartbeats(now, cfg.heartbeat_hours):
        send(format_heartbeat(earliest(slots), cfg))
        state.mark_heartbeat(hour, today)

    state.prune(today, cfg.window_days)


def run(cfg: Config) -> None:
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    client = MigriClient(cfg)
    state = load_state(cfg.state_path)

    def send(text: str) -> None:
        send_telegram(cfg.telegram_bot_token, cfg.telegram_chat_id, text)

    log.info("Migri watcher started. Polling every ~%ss.", cfg.poll_interval_seconds)
    while True:
        run_once(client, state, cfg, dt.datetime.now(), send)
        save_state(state, cfg.state_path)
        jitter = random.randint(-cfg.poll_jitter_seconds, cfg.poll_jitter_seconds)
        time.sleep(max(30, cfg.poll_interval_seconds + jitter))
