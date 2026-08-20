import datetime as dt
import json
from pathlib import Path

from migri_watcher.slots import (
    Slot, parse_slots, slot_key, in_window, earliest,
)

FIXTURE = Path(__file__).parent / "fixtures" / "upcoming_sample.json"


def _raw():
    return json.loads(FIXTURE.read_text())


def test_parse_slots_from_availabilities_converts_utc_to_helsinki():
    slots = parse_slots(_raw(), office_name="Tampere")
    assert len(slots) == 6
    assert all(isinstance(s.start, dt.datetime) for s in slots)
    first = min(slots, key=lambda s: s.start)
    # 2026-08-19T09:00:00Z -> 12:00 Helsinki (summer, UTC+3)
    assert (first.start.year, first.start.month, first.start.day) == (2026, 8, 19)
    assert (first.start.hour, first.start.minute) == (12, 0)
    assert first.office_name == "Tampere"


def test_parse_empty_when_no_availabilities():
    assert parse_slots({"availabilities": []}) == []
    assert parse_slots({}) == []


def test_slot_key_stable_and_unique():
    a = parse_slots(_raw())
    keys = [slot_key(s) for s in a]
    assert len(keys) == len(set(keys))                       # unique
    assert slot_key(a[0]) == slot_key(parse_slots(_raw())[0])  # stable across calls


def test_in_window_inclusive_bounds():
    today = dt.date(2026, 6, 3)
    inside = Slot(dt.datetime(2026, 6, 15, 9, 0))
    edge = Slot(dt.datetime(2026, 7, 3, 9, 0))      # today + 30
    outside = Slot(dt.datetime(2026, 7, 4, 9, 0))   # today + 31
    past = Slot(dt.datetime(2026, 6, 2, 9, 0))
    assert in_window(inside, today, 30) is True
    assert in_window(edge, today, 30) is True
    assert in_window(outside, today, 30) is False
    assert in_window(past, today, 30) is False


def test_earliest_returns_soonest_or_none():
    a = Slot(dt.datetime(2026, 6, 20, 9, 0))
    b = Slot(dt.datetime(2026, 6, 10, 9, 0))
    assert earliest([a, b]) is b
    assert earliest([]) is None
