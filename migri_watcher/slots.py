"""Slot model + pure helpers for the Vihta availabilities response.

Response shape:
  {"availabilities":[
     {"office":0,"resource":0,"startTimestamp":"2026-08-19T09:00:00.000Z"}, ...]}
`startTimestamp` is UTC; we convert to Europe/Helsinki for display and date logic.
Office name is not in the response, so it is supplied by the caller (config).
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from zoneinfo import ZoneInfo

HELSINKI = ZoneInfo("Europe/Helsinki")


@dataclass
class Slot:
    start: dt.datetime          # naive datetime in Europe/Helsinki local time
    office_name: str = "Tampere"
    key: str = ""               # stable unique id (the raw UTC timestamp)


def _to_local(ts_utc: str) -> dt.datetime:
    utc = dt.datetime.fromisoformat(str(ts_utc).replace("Z", "+00:00"))
    if utc.tzinfo is None:
        utc = utc.replace(tzinfo=dt.timezone.utc)
    return utc.astimezone(HELSINKI).replace(tzinfo=None)


def parse_slots(raw, office_name: str = "Tampere") -> list[Slot]:
    items = raw.get("availabilities", []) if isinstance(raw, dict) else []
    slots = []
    for it in items:
        ts = it.get("startTimestamp")
        if not ts:
            continue
        try:
            local = _to_local(ts)
        except (ValueError, TypeError):
            continue
        slots.append(Slot(start=local, office_name=office_name, key=str(ts)))
    return slots


def slot_key(slot: Slot) -> str:
    return slot.key or slot.start.isoformat()


def in_window(slot: Slot, today: dt.date, window_days: int) -> bool:
    last = today + dt.timedelta(days=window_days)
    return today <= slot.start.date() <= last


def earliest(slots: list[Slot]) -> Slot | None:
    return min(slots, key=lambda s: s.start) if slots else None
