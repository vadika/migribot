# Migri Slot Watcher — Design

**Date:** 2026-06-03
**Status:** Approved design, pre-implementation

## Goal

Watch the Migri (Finnish Immigration) appointment system for a free slot and
alert the user on Telegram so they can book it manually (notify + assist).

Specific target:

- **Service:** Oleskelulupa → "5. Pysyvä oleskelulupa" (permanent residence permit)
- **Office:** Tampere (Tampereen palvelupiste)
- **Party:** 3 persons, family members (`mode=FAMILY`)
- **Date window:** rolling — from today through today + 30 days, recomputed each cycle
- **Action on match:** Telegram message with slot date/time + booking link. User
  opens the site and completes the booking themselves (final booking requires
  suomi.fi identification, out of scope).

## Booking system facts (discovered)

The site `https://migri.vihta.com/public/migri/#/home` is a Vihta SPA backed by a
clean JSON API. **No login is required to query available slots** (an anonymous
session is created server-side).

Relevant endpoints (base `https://migri.vihta.com/public/migri/api`):

- `POST /sessions` — establishes an anonymous session.
- `POST /upcoming/services` — returns the soonest available slots. Query params:
  - `mode=FAMILY`
  - `office_id=08d44a6b-af37-4a30-8462-1d6f5fc5cd61` (Tampere)
  - `start_date=YYYY-MM-DD` (search from this date forward)
  - `start_hours=0&end_hours=24` (time-of-day window)
  - `max_amount=24` (cap on returned slots)
  - Body: `serviceSelections` with three entries (one per family member), each
    `{ "values": ["3e03034d-a44b-4771-b1e5-2c4a6f581b7d"] }`
    (id = Pysyvä oleskelulupa).

Known IDs:

- Service category "Oleskelulupa": `1a50a292-62ed-4a46-831d-e724ac8cb35e`
- Service "5. Pysyvä oleskelulupa": `3e03034d-a44b-4771-b1e5-2c4a6f581b7d`
- Office "Tampere": `08d44a6b-af37-4a30-8462-1d6f5fc5cd61`

**Request body** (captured via XHR interception — the app uses XMLHttpRequest):
```json
{"serviceSelections":[{"values":["<SERVICE_ID>"]},{"values":["<SERVICE_ID>"]},{"values":["<SERVICE_ID>"]}],"extraServices":[]}
```
(`serviceSelections` has one entry per person; `extraServices:[]` is required.)

**Response shape** (captured, HTTP 200):
```json
{"availabilities":[
  {"office":0,"resource":0,"startTimestamp":"2026-08-19T09:00:00.000Z"},
  {"office":0,"resource":0,"startTimestamp":"2026-08-19T09:30:00.000Z"}
]}
```
- Top level: object with `availabilities` array.
- Each slot: `office` (int index into the queried offices), `resource` (int
  index), `startTimestamp` (**UTC**, ISO-8601 with `Z`).
- `startTimestamp` is UTC: `09:00Z` renders as `12:00` in Helsinki (UTC+3 in
  summer). **Convert UTC → Europe/Helsinki** for display and for date-window
  filtering. Office name is not in the response (only an index) — use "Tampere"
  from config.

## Approach

**Direct API poller** (chosen over a headless-browser poller). The clean JSON API
makes driving the real SPA unnecessary; a stdlib HTTP client is lighter, faster,
and easier to run 24/7. Browser approach rejected as heavy and brittle for no
benefit.

## Architecture

Single long-running Python 3 process, **standard library only** (`urllib`,
`json`, `time`, `random`, `logging`). No pip dependencies.

### Components

1. **config**
   - Non-secret params (in repo): office id, service id, `mode=FAMILY`, persons=3,
     date window length (30 days), poll interval (300s), jitter (±30s).
   - Secrets (NOT in repo): Telegram bot token, chat id. Stored in `config.local`
     (or env vars), `chmod 600`, listed in `.gitignore`.

2. **poller** — main loop. Each cycle:
   1. Create session (`POST /sessions`).
   2. Query upcoming slots (`POST /upcoming/services`) with `start_date = today`.
   3. Parse JSON into a list of `(office, datetime)` slots.
   4. Filter to slots whose date is within `[today, today + 30 days]`.
   5. Compute `new = filtered − state` (slots not previously alerted).
   6. If `new` non-empty: send Telegram alert(s), add them to state.

3. **state** — JSON file persisting already-alerted slot keys (`office|ISO-datetime`).
   Survives restarts so the same slot is not alerted twice. Entries older than the
   date window are pruned to keep the file small.

4. **notifier** — Telegram `sendMessage` via the Bot API
   (`https://api.telegram.org/bot<token>/sendMessage`).

5. **health**
   - Heartbeat twice daily (≈09:00 and ≈21:00 local): "alive; earliest available
     slot now: X". The earliest slot is the soonest the API returns **regardless
     of the 30-day window** — so the user always sees how far out availability is,
     even when nothing matches the target window.
   - After 10 consecutive cycle failures, send one "poller having trouble" alert
     (de-bounced; not repeated until recovery).

### Data flow (per cycle)

```
POST /api/sessions                         -> anonymous session
POST /api/upcoming/services                -> JSON list of soonest slots
   ?mode=FAMILY&office_id=08d44a6b...&start_date=<today>
   &start_hours=0&end_hours=24&max_amount=24
   body: serviceSelections x3 (Pysyva oleskelulupa id)
filter: today <= slot.date <= today + 30 days
new = filtered slots not in state
if new: Telegram alert + persist to state
sleep 300s +/- 30s jitter
```

### Telegram alert format

```
🟢 Migri slot free!
Pysyvä oleskelulupa · Tampere · 3 perheenjäsentä
📅 2026-06-15 09:00
Book now: https://migri.vihta.com/public/migri/#/home
(slots go fast — book immediately)
```

## Polling etiquette

- Interval: **300 seconds + random jitter (±30s)** to avoid looking robotic and to
  minimize rate-limit/ban risk. Tradeoff: detection lag up to ~5 min; a slot may
  be gone by the time the user reacts. Accepted for ban safety.
- Realistic `User-Agent` header. Reuse session within reasonable bounds.

## Error handling

- Network / parse / HTTP errors: log and continue to the next cycle. The process
  never crashes on a transient error.
- Session expiry (401): re-create session next cycle.
- 10 consecutive failures: one Telegram error alert, then suppressed until a cycle
  succeeds again.

## Deployment

- Runs on **artemis2** as a `systemd` service, `Restart=always`, logging to
  journald.
- Assumes Linux + python3. Exact OS / access method confirmed at build time.

## Testing

- Capture one real `/upcoming/services` response via `curl` on artemis2.
- Unit-test the slot parser, date-window filter, and dedup logic against that
  captured sample, with HTTP and Telegram calls mocked.

## One-time setup (with user)

1. User messages the Telegram bot once; fetch `chat_id` via `getUpdates`.
2. Capture real API JSON shape via `curl`.
3. Write `config.local` with token + chat id (`chmod 600`).
4. Install and start the systemd service on artemis2.

## Out of scope

- Auto-booking / final confirmation (requires suomi.fi identification).
- Multiple offices, services, or parties (single fixed target for now).
