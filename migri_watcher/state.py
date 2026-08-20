"""Persistent watch state: dedup seen-set, heartbeat tracking, failure counter."""
from __future__ import annotations

import datetime as dt
import json
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)


@dataclass
class WatchState:
    seen: dict = field(default_factory=dict)          # slot_key -> date-added ISO
    last_heartbeat: dict = field(default_factory=dict)  # "9" -> date ISO
    fail_count: int = 0
    fail_alerted: bool = False

    # --- dedup ---
    def is_new(self, key: str) -> bool:
        return key not in self.seen

    def mark_seen(self, key: str, today: dt.date) -> None:
        self.seen[key] = today.isoformat()

    def prune(self, today: dt.date, window_days: int) -> None:
        cutoff = today - dt.timedelta(days=window_days + 1)
        self.seen = {
            k: v for k, v in self.seen.items()
            if dt.date.fromisoformat(v) >= cutoff
        }

    # --- heartbeat ---
    def due_heartbeats(self, now: dt.datetime, hours) -> list:
        # fires during the target hour; 5-min polling covers it, dedup-by-date
        # prevents repeats within the hour. Using == (not >=) avoids catch-up
        # heartbeats firing on restart later in the day.
        due = []
        for h in hours:
            if now.hour == h and self.last_heartbeat.get(str(h)) != now.date().isoformat():
                due.append(h)
        return due

    def mark_heartbeat(self, hour: int, day: dt.date) -> None:
        self.last_heartbeat[str(hour)] = day.isoformat()

    # --- failures ---
    def record_failure(self, threshold: int) -> bool:
        self.fail_count += 1
        if self.fail_count >= threshold and not self.fail_alerted:
            self.fail_alerted = True
            return True
        return False

    def record_success(self) -> None:
        self.fail_count = 0
        self.fail_alerted = False


def load_state(path) -> WatchState:
    p = Path(path)
    if not p.exists():
        return WatchState()
    try:
        data = json.loads(p.read_text())
    except (ValueError, OSError) as e:
        # corrupt/unreadable state must not crash the watcher on startup
        log.warning("state file unreadable (%s); starting fresh", e)
        return WatchState()
    return WatchState(
        seen=data.get("seen", {}),
        last_heartbeat=data.get("last_heartbeat", {}),
        fail_count=data.get("fail_count", 0),
        fail_alerted=data.get("fail_alerted", False),
    )


def save_state(state: WatchState, path) -> None:
    # atomic write: a crash mid-write must not corrupt the existing state file
    p = Path(path)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps({
        "seen": state.seen,
        "last_heartbeat": state.last_heartbeat,
        "fail_count": state.fail_count,
        "fail_alerted": state.fail_alerted,
    }, indent=2))
    os.replace(tmp, p)
