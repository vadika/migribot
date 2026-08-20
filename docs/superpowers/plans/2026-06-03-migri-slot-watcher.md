# Migri Slot Watcher Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Python service that polls the Migri/Vihta booking API every ~5 minutes for a free *Pysyvä oleskelulupa* family appointment (3 persons) at Tampere within the next 30 days, and sends a Telegram alert when one appears.

**Architecture:** Single long-running Python 3 process, standard library only. A small HTTP client talks to the Vihta JSON API; a parser turns the response into typed slots; a dedup state file prevents repeat alerts; a notifier sends Telegram messages. A main loop wires these together with jittered polling, twice-daily heartbeats, and error backoff. Deployed as a systemd service on artemis2.

**Tech Stack:** Python 3.9+, stdlib only (`urllib.request`, `http.cookiejar`, `json`, `datetime`, `dataclasses`, `logging`, `random`). `pytest` for tests. `systemd` for deployment.

---

## Important context for the implementer

- The real request and response were **captured during design** (via XHR interception) and the schema is committed as `tests/fixtures/upcoming_sample.json`. The app uses `XMLHttpRequest`; a plain server-side POST with the same URL + body (including `extraServices:[]`) + session cookie returns the same JSON. Task 2 is now a quick refresh/verify of the fixture, not a discovery step.
- **Cloudflare risk:** during maintenance, plain `curl` received a Cloudflare error page. It is unknown whether scripted clients are blocked during *normal* operation. Task 3 is a live smoke test that must pass (real JSON, not HTML) before building further. If it returns HTML/403 while the site works in a browser, stop and escalate — the fallback is a headless-browser poller (Playwright), a separate plan.
- **Secret handling:** the Telegram bot token and chat id live only in `config.local` (gitignored, `chmod 600`) or environment variables. Never commit them. `config.example` carries placeholders only.

## Known constants (confirmed during design)

```
BASE_URL    = https://migri.vihta.com/public/migri/api
OFFICE_ID   = 08d44a6b-af37-4a30-8462-1d6f5fc5cd61   # Tampere
SERVICE_ID  = 3e03034d-a44b-4771-b1e5-2c4a6f581b7d   # 5. Pysyvä oleskelulupa
MODE        = FAMILY
PERSONS     = 3   # => serviceSelections has 3 entries
HOME_URL    = https://migri.vihta.com/public/migri/#/home
```

Slot-search request (captured via XHR interception — the app uses XMLHttpRequest):

```
POST /upcoming/services?mode=FAMILY&office_id=<OFFICE_ID>&start_date=<YYYY-MM-DD>&start_hours=0&end_hours=24&max_amount=24
Content-Type: application/json
Body: {"serviceSelections":[{"values":["<SERVICE_ID>"]},{"values":["<SERVICE_ID>"]},{"values":["<SERVICE_ID>"]}],"extraServices":[]}
```
- One `serviceSelections` entry per person (3 here). **`extraServices:[]` is required** — omitting it returned HTTP 404 during design.
- A `POST /sessions` with body `{}` precedes it to establish the anonymous session cookie.

**Response shape (captured, HTTP 200):**
```json
{"availabilities":[
  {"office":0,"resource":0,"startTimestamp":"2026-08-19T09:00:00.000Z"},
  {"office":0,"resource":0,"startTimestamp":"2026-08-19T09:30:00.000Z"}
]}
```
- Top level: object with `availabilities` array. Each slot: `office` (int index),
  `resource` (int index), `startTimestamp` (**UTC**, ISO with `Z`).
- `startTimestamp` is UTC; `09:00Z` = `12:00` Helsinki (UTC+3 summer). Convert
  UTC → `Europe/Helsinki` (Python `zoneinfo`) for display and date-window logic.
- Office name is not in the response — use "Tampere" from config.
- A real captured response is committed at `tests/fixtures/upcoming_sample.json`.

## File structure

```
migribot/
├── migri_watcher/
│   ├── __init__.py
│   ├── config.py        # Config dataclass + load_config()
│   ├── api.py           # MigriClient: session + upcoming-slots fetch (raw JSON)
│   ├── slots.py         # Slot model + parse/filter/earliest helpers
│   ├── state.py         # WatchState: dedup seen-set, heartbeat & failure tracking, persistence
│   ├── notify.py        # send_telegram()
│   ├── watcher.py       # run_once(), formatting, main run() loop
│   └── __main__.py      # entry point: load config, run loop
├── tests/
│   ├── fixtures/
│   │   └── upcoming_sample.json   # produced by Task 2
│   ├── test_slots.py
│   ├── test_state.py
│   ├── test_notify.py
│   ├── test_api.py
│   └── test_watcher.py
├── tools/
│   └── capture_response.sh        # curl helper to capture a live API response
├── deploy/
│   └── migri-watcher.service      # systemd unit
├── config.example                 # non-secret template
├── config.local                   # secrets (gitignored, created at setup)
├── requirements-dev.txt           # pytest only
└── README.md
```

---

## Task 1: Project scaffold + config module

**Files:**
- Create: `migri_watcher/__init__.py` (empty)
- Create: `migri_watcher/config.py`
- Create: `config.example`
- Create: `requirements-dev.txt`
- Test: `tests/test_config.py`

- [ ] **Step 1: Write the failing test**

`tests/test_config.py`:
```python
from pathlib import Path
from migri_watcher.config import Config, load_config


def test_load_config_reads_keyvalue_file(tmp_path):
    cfg_file = tmp_path / "config.local"
    cfg_file.write_text(
        "TELEGRAM_BOT_TOKEN=abc123\n"
        "TELEGRAM_CHAT_ID=42\n"
        "# a comment\n"
        "POLL_INTERVAL_SECONDS=120\n"
    )
    cfg = load_config(path=cfg_file, env={})
    assert cfg.telegram_bot_token == "abc123"
    assert cfg.telegram_chat_id == "42"
    assert cfg.poll_interval_seconds == 120
    # defaults still applied for unspecified values
    assert cfg.office_id == "08d44a6b-af37-4a30-8462-1d6f5fc5cd61"
    assert cfg.window_days == 30


def test_env_overrides_file(tmp_path):
    cfg_file = tmp_path / "config.local"
    cfg_file.write_text("TELEGRAM_BOT_TOKEN=fromfile\nTELEGRAM_CHAT_ID=1\n")
    cfg = load_config(path=cfg_file, env={"TELEGRAM_BOT_TOKEN": "fromenv"})
    assert cfg.telegram_bot_token == "fromenv"


def test_missing_secret_raises(tmp_path):
    cfg_file = tmp_path / "config.local"
    cfg_file.write_text("TELEGRAM_CHAT_ID=1\n")
    try:
        load_config(path=cfg_file, env={})
        assert False, "expected ValueError"
    except ValueError as e:
        assert "TELEGRAM_BOT_TOKEN" in str(e)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_config.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'migri_watcher.config'`

- [ ] **Step 3: Write minimal implementation**

`migri_watcher/__init__.py`: empty file.

`migri_watcher/config.py`:
```python
"""Configuration loading. Secrets come from config.local or env; never committed."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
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
```

`config.example`:
```
# Copy to config.local and fill in. config.local is gitignored.
TELEGRAM_BOT_TOKEN=replace-with-bot-token
TELEGRAM_CHAT_ID=replace-with-chat-id
# Optional overrides (defaults shown):
# POLL_INTERVAL_SECONDS=300
# WINDOW_DAYS=30
```

`requirements-dev.txt`:
```
pytest
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_config.py -v`
Expected: PASS (3 passed)

- [ ] **Step 5: Commit**

```bash
git add migri_watcher/__init__.py migri_watcher/config.py config.example requirements-dev.txt tests/test_config.py
git commit -m "feat: config loading with secrets from config.local/env"
```

---

## Task 2: Verify/refresh the captured API fixture

The schema was already captured during design and committed at
`tests/fixtures/upcoming_sample.json` (shape: `{"availabilities":[{office,resource,startTimestamp}]}`).
This task adds a capture script and confirms the live API still matches. Requires
the Vihta API to be live. Run on artemis2.

**Files:**
- Create: `tools/capture_response.sh`
- Verify: `tests/fixtures/upcoming_sample.json` (already committed)

- [ ] **Step 1: Write the capture script**

`tools/capture_response.sh`:
```bash
#!/usr/bin/env bash
# Capture a live Vihta upcoming-slots response. Requires the API to be up.
set -euo pipefail
BASE="https://migri.vihta.com/public/migri/api"
OFFICE="08d44a6b-af37-4a30-8462-1d6f5fc5cd61"
SERVICE="3e03034d-a44b-4771-b1e5-2c4a6f581b7d"
START="$(date +%F)"
JAR="$(mktemp)"
UA="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"

curl -s -c "$JAR" -b "$JAR" -X POST "$BASE/sessions" \
  -H "Content-Type: application/json" -H "User-Agent: $UA" -d '{}' >/dev/null

BODY='{"serviceSelections":[{"values":["'$SERVICE'"]},{"values":["'$SERVICE'"]},{"values":["'$SERVICE'"]}],"extraServices":[]}'
URL="$BASE/upcoming/services?mode=FAMILY&office_id=$OFFICE&start_date=$START&start_hours=0&end_hours=24&max_amount=24"

curl -s -c "$JAR" -b "$JAR" -X POST "$URL" \
  -H "Content-Type: application/json" -H "User-Agent: $UA" \
  -H "Origin: https://migri.vihta.com" \
  -H "Referer: https://migri.vihta.com/public/migri/" \
  -d "$BODY" | tee /tmp/upcoming_raw.json
echo
echo "--- saved to /tmp/upcoming_raw.json ---"
```

- [ ] **Step 2: Run it and verify it returns JSON, not HTML**

Run: `bash tools/capture_response.sh`
Expected: valid JSON. If it starts with `<!DOCTYPE` or shows a Cloudflare/maintenance page, the API is down or blocking scripted clients — retry later; if it persists while a browser works, STOP and escalate (Cloudflare contingency).

- [ ] **Step 3: Confirm the committed fixture still matches**

The live JSON must have shape `{"availabilities":[{"office":<int>,"resource":<int>,"startTimestamp":"<UTC ISO Z>"}, ...]}`. If the live structure has changed, refresh `tests/fixtures/upcoming_sample.json` with a few real entries and adjust `migri_watcher/slots.py` (Task 4) accordingly. If the live response is empty (no upcoming slots), keep the committed fixture as-is so parser tests have data.

- [ ] **Step 4: Commit**

```bash
git add tools/capture_response.sh
chmod +x tools/capture_response.sh
git commit -m "chore: capture live Vihta response + pin slot schema"
```

---

## Task 3: Live smoke test gate (HTTP client not blocked)

Confirms a stdlib `urllib` client (the real poller's transport) receives JSON, not a Cloudflare/maintenance page. Run on artemis2 when the API is up.

**Files:**
- Create: `tools/smoke.py`

- [ ] **Step 1: Write the smoke script**

`tools/smoke.py`:
```python
"""Quick check: does a stdlib urllib client get JSON from the live API?"""
import json
import datetime as dt
import http.cookiejar
import urllib.request

BASE = "https://migri.vihta.com/public/migri/api"
OFFICE = "08d44a6b-af37-4a30-8462-1d6f5fc5cd61"
SERVICE = "3e03034d-a44b-4771-b1e5-2c4a6f581b7d"
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")


def main():
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    headers = {"Content-Type": "application/json", "User-Agent": UA,
               "Origin": "https://migri.vihta.com",
               "Referer": "https://migri.vihta.com/public/migri/"}

    req = urllib.request.Request(BASE + "/sessions", data=b"{}", headers=headers, method="POST")
    opener.open(req, timeout=20).read()

    start = dt.date.today().isoformat()
    url = (f"{BASE}/upcoming/services?mode=FAMILY&office_id={OFFICE}"
           f"&start_date={start}&start_hours=0&end_hours=24&max_amount=24")
    body = json.dumps({
        "serviceSelections": [{"values": [SERVICE]}] * 3,
        "extraServices": [],
    }).encode()
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    raw = opener.open(req, timeout=20).read().decode()

    print("first 200 chars:", raw[:200])
    parsed = json.loads(raw)  # raises if HTML
    n = len(parsed.get("availabilities", []))
    print(f"OK: parsed JSON, {n} availabilities")


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Run it**

Run: `python tools/smoke.py`
Expected: prints `OK: parsed JSON, ...`. If it raises `json.JSONDecodeError` or an HTTP 403, the stdlib client is blocked — STOP and escalate (Cloudflare contingency: switch to a browser-based fetch in `api.py`, separate plan).

- [ ] **Step 3: Commit**

```bash
git add tools/smoke.py
git commit -m "chore: add stdlib HTTP smoke test for live API"
```

---

## Task 4: Slot model, parsing, filtering, earliest

**Files:**
- Create: `migri_watcher/slots.py`
- Test: `tests/test_slots.py`

- [ ] **Step 1: Write the failing test**

`tests/test_slots.py`:
```python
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_slots.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'migri_watcher.slots'`

- [ ] **Step 3: Write minimal implementation**

`migri_watcher/slots.py`:
```python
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
```

> `zoneinfo` is stdlib (3.9+). On a minimal Linux host it needs the OS tz database;
> if you hit `ZoneInfoNotFoundError`, install it: `apt-get install tzdata` (or
> `pip install tzdata`). artemis2 almost certainly already has it.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_slots.py -v`
Expected: PASS (5 passed).

- [ ] **Step 5: Commit**

```bash
git add migri_watcher/slots.py tests/test_slots.py
git commit -m "feat: slot model, parsing, window filter, earliest"
```

---

## Task 5: Dedup + heartbeat/failure state

**Files:**
- Create: `migri_watcher/state.py`
- Test: `tests/test_state.py`

- [ ] **Step 1: Write the failing test**

`tests/test_state.py`:
```python
import datetime as dt
import json

from migri_watcher.state import WatchState, load_state, save_state


def test_new_then_seen():
    st = WatchState()
    today = dt.date(2026, 6, 3)
    assert st.is_new("k1") is True
    st.mark_seen("k1", today)
    assert st.is_new("k1") is False


def test_prune_removes_old_keys():
    st = WatchState()
    today = dt.date(2026, 6, 3)
    st.seen["old"] = (today - dt.timedelta(days=40)).isoformat()
    st.seen["fresh"] = today.isoformat()
    st.prune(today, window_days=30)
    assert "old" not in st.seen
    assert "fresh" in st.seen


def test_heartbeat_due_once_per_slot_per_day():
    st = WatchState()
    now = dt.datetime(2026, 6, 3, 9, 5)
    due = st.due_heartbeats(now, hours=(9, 21))
    assert 9 in due
    st.mark_heartbeat(9, now.date())
    assert 9 not in st.due_heartbeats(now, hours=(9, 21))
    # 21:00 still pending later same day
    later = dt.datetime(2026, 6, 3, 21, 1)
    assert 21 in st.due_heartbeats(later, hours=(9, 21))


def test_failure_alert_fires_once_at_threshold():
    st = WatchState()
    for _ in range(9):
        assert st.record_failure(threshold=10) is False
    assert st.record_failure(threshold=10) is True   # 10th -> alert
    assert st.record_failure(threshold=10) is False  # already alerted
    st.record_success()
    assert st.fail_count == 0


def test_roundtrip_persistence(tmp_path):
    path = tmp_path / "state.json"
    st = WatchState()
    st.mark_seen("k1", dt.date(2026, 6, 3))
    st.mark_heartbeat(9, dt.date(2026, 6, 3))
    save_state(st, path)
    st2 = load_state(path)
    assert st2.is_new("k1") is False
    assert 9 not in st2.due_heartbeats(dt.datetime(2026, 6, 3, 9, 5), hours=(9, 21))
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_state.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'migri_watcher.state'`

- [ ] **Step 3: Write minimal implementation**

`migri_watcher/state.py`:
```python
"""Persistent watch state: dedup seen-set, heartbeat tracking, failure counter."""
from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass, field
from pathlib import Path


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
    data = json.loads(p.read_text())
    return WatchState(
        seen=data.get("seen", {}),
        last_heartbeat=data.get("last_heartbeat", {}),
        fail_count=data.get("fail_count", 0),
        fail_alerted=data.get("fail_alerted", False),
    )


def save_state(state: WatchState, path) -> None:
    Path(path).write_text(json.dumps({
        "seen": state.seen,
        "last_heartbeat": state.last_heartbeat,
        "fail_count": state.fail_count,
        "fail_alerted": state.fail_alerted,
    }, indent=2))
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_state.py -v`
Expected: PASS (5 passed)

- [ ] **Step 5: Commit**

```bash
git add migri_watcher/state.py tests/test_state.py
git commit -m "feat: dedup + heartbeat + failure-tracking state"
```

---

## Task 6: Telegram notifier

**Files:**
- Create: `migri_watcher/notify.py`
- Test: `tests/test_notify.py`

- [ ] **Step 1: Write the failing test**

`tests/test_notify.py`:
```python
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_notify.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'migri_watcher.notify'`

- [ ] **Step 3: Write minimal implementation**

`migri_watcher/notify.py`:
```python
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_notify.py -v`
Expected: PASS (2 passed)

- [ ] **Step 5: Commit**

```bash
git add migri_watcher/notify.py tests/test_notify.py
git commit -m "feat: Telegram notifier"
```

---

## Task 7: Migri HTTP client

**Files:**
- Create: `migri_watcher/api.py`
- Test: `tests/test_api.py`

- [ ] **Step 1: Write the failing test**

`tests/test_api.py`:
```python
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_api.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'migri_watcher.api'`

- [ ] **Step 3: Write minimal implementation**

`migri_watcher/api.py`:
```python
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_api.py -v`
Expected: PASS (1 passed)

- [ ] **Step 5: Commit**

```bash
git add migri_watcher/api.py tests/test_api.py
git commit -m "feat: Vihta API client (session + upcoming slots)"
```

---

## Task 8: Watcher cycle + formatting

**Files:**
- Create: `migri_watcher/watcher.py`
- Test: `tests/test_watcher.py`

- [ ] **Step 1: Write the failing test**

`tests/test_watcher.py`:
```python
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_watcher.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'migri_watcher.watcher'`

- [ ] **Step 3: Write minimal implementation**

`migri_watcher/watcher.py`:
```python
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_watcher.py -v`
Expected: PASS (5 passed)

- [ ] **Step 5: Commit**

```bash
git add migri_watcher/watcher.py tests/test_watcher.py
git commit -m "feat: watcher cycle, alerts, heartbeats, failure handling"
```

---

## Task 9: Entry point + full test run

**Files:**
- Create: `migri_watcher/__main__.py`

- [ ] **Step 1: Write the entry point**

`migri_watcher/__main__.py`:
```python
"""Entry point: python -m migri_watcher"""
from .config import load_config
from .watcher import run


def main():
    cfg = load_config()
    run(cfg)


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Run the full test suite**

Run: `python -m pytest -v`
Expected: PASS (all tests green)

- [ ] **Step 3: Commit**

```bash
git add migri_watcher/__main__.py
git commit -m "feat: module entry point"
```

---

## Task 10: Deployment on artemis2 (systemd)

**Files:**
- Create: `deploy/migri-watcher.service`
- Create: `README.md`

- [ ] **Step 1: Write the systemd unit**

`deploy/migri-watcher.service` (adjust `User`, `WorkingDirectory`, and python path to artemis2):
```ini
[Unit]
Description=Migri appointment slot watcher
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=REPLACE_USER
WorkingDirectory=/opt/migribot
ExecStart=/usr/bin/python3 -m migri_watcher
Restart=always
RestartSec=30
# secrets via config.local in WorkingDirectory (chmod 600), or set here:
# Environment=TELEGRAM_BOT_TOKEN=...
# Environment=TELEGRAM_CHAT_ID=...

[Install]
WantedBy=multi-user.target
```

- [ ] **Step 2: Write the README**

`README.md`:
```markdown
# migribot — Migri appointment slot watcher

Polls the Migri/Vihta booking API for a free *Pysyvä oleskelulupa* family
appointment (3 persons) at Tampere within the next 30 days and sends a Telegram
alert. Heartbeat twice daily with the earliest available slot.

## Setup
1. Create a Telegram bot via @BotFather; copy the token.
2. Get your chat id: message the bot, then
   `curl https://api.telegram.org/bot<TOKEN>/getUpdates` and read `chat.id`.
3. `cp config.example config.local` and fill in `TELEGRAM_BOT_TOKEN` /
   `TELEGRAM_CHAT_ID`. `chmod 600 config.local`.
4. Run tests: `python -m pytest`.
5. Live check: `python tools/smoke.py` (must print JSON, not HTML).
6. Run: `python -m migri_watcher`.

## Deploy on artemis2
- Copy repo to `/opt/migribot`, place `config.local` there (chmod 600).
- Edit `deploy/migri-watcher.service` (User, paths).
- `sudo cp deploy/migri-watcher.service /etc/systemd/system/`
- `sudo systemctl daemon-reload && sudo systemctl enable --now migri-watcher`
- Logs: `journalctl -u migri-watcher -f`
```

- [ ] **Step 3: Commit**

```bash
git add deploy/migri-watcher.service README.md
git commit -m "chore: systemd unit + README/deploy docs"
```

- [ ] **Step 4: Manual deploy + verify (on artemis2, API live)**

1. Ensure `python tools/smoke.py` prints JSON.
2. Temporarily set `POLL_INTERVAL_SECONDS=30` and a near heartbeat hour, start the
   service, confirm a heartbeat Telegram arrives and `journalctl` shows clean
   cycles. Restore `POLL_INTERVAL_SECONDS=300`.
3. `systemctl status migri-watcher` shows `active (running)`.

---

## Self-review notes

- **Spec coverage:** API poller (Tasks 4,7), Telegram notify (6), dedup state (5),
  rolling 30-day window (4,8), 300s+jitter poll (8), twice-daily heartbeat with
  earliest slot (5,8), error handling + failure alert (5,8), systemd on artemis2
  (10), secrets out of repo (1), tests against captured fixture (2,4). All spec
  sections mapped.
- **External-schema caveat:** Task 2 captures the live JSON; Task 4's `parse_slot`
  tolerates several field-name variants and is the single edit point if names
  differ. Tasks 2 and 3 are gates that must see real JSON (not Cloudflare/maintenance
  HTML) before the build is trusted end-to-end.
- **Type consistency:** `Slot(start, office_id, office_name)`, `slot_key`,
  `in_window(slot, today, window_days)`, `earliest`, `WatchState` methods, and
  `MigriClient.fetch_upcoming(start_date)` are used consistently across tasks.
```
