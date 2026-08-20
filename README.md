# migribot — Migri appointment slot watcher

Watches the Migri/Vihta booking system for a free *Pysyvä oleskelulupa* family
appointment (3 persons) at Tampere within the next 30 days and sends a Telegram
alert. Twice-daily heartbeat; on-demand `/status`. Multiple recipients.

## Why it's not a plain HTTP poller

The Vihta `/api/*` endpoints are behind Cloudflare. The blocker isn't IP, TLS, or
rate-limiting — it's the **`vihta-session` UUID**: the web app generates one UUID and
uses it as both the `sessionId` in the `POST /sessions` body **and** the
`vihta-session` header on every later call. The server only honours a UUID that the
**real app** minted (a self-minted one → `403`). `curl`, `urllib`, `curl_cffi` (real
Chrome TLS), and headless requests all fail. **Only a genuine browser running the app
gets a usable session.** So the watcher rides a real browser: capture the app's UUID,
reuse it for the slot query.

Request shape (once you have the UUID):
```
POST /api/upcoming/services?mode=FAMILY&office_id=<Tampere>&start_date=<YYYY-MM-DD>&start_hours=0&end_hours=24&max_amount=24
Headers: vihta-session: <app UUID>, Content-Type: application/json;charset=UTF-8
Body:    {"serviceSelections":[{"values":["<service>"]} x3],"extraServices":[]}
Resp:    {"availabilities":[{"office":0,"resource":0,"startTimestamp":"<UTC>"}]}   # UTC -> Europe/Helsinki
```

---

## Option A — Headless server (recommended, laptop-independent)

A Python controller drives a real Chrome (headless via Xvfb) over CDP: Chrome loads
the SPA so the app mints a blessed session; the controller captures the UUID and runs
the slot query from the page context. Parsing, dedup, Telegram, and `/status` are
plain Python (`api.telegram.org` is not CF-gated), reusing `slots`/`state`/`notify`.

Files: `migri_watcher/browser_watcher.py`, `migri_watcher/cdp.py`,
`deploy/migribot-headless.service`.

### Deploy (Linux server, residential IP works best)
```bash
sudo apt-get install -y google-chrome-stable xvfb python3-websocket   # deps
# copy the repo to ~/migribot on the server
cat > ~/migribot/migri_watcher/config.local <<'EOF'
TELEGRAM_BOT_TOKEN=<token>
TELEGRAM_CHAT_IDS=<id1>,<id2>
PROFILE_DIR=/home/<user>/migribot/chrome-profile
EOF
chmod 600 ~/migribot/migri_watcher/config.local

sed 's/REPLACE_USER/<user>/g' deploy/migribot-headless.service | sudo tee /etc/systemd/system/migribot.service
sudo systemctl daemon-reload && sudo systemctl enable --now migribot
```
Manage:
```bash
sudo systemctl status migribot
sudo journalctl -u migribot -f
sudo systemctl restart migribot
```

---

## Option B — Tampermonkey userscript (runs in your desktop browser)

Same UUID-capture trick, but inside your own browser. Needs the machine on with a
Migri tab pinned. See `migri-watcher.user.js`.

1. Install Tampermonkey; create a new script and paste `migri-watcher.user.js`.
2. Fill `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_IDS` at the top.
3. Open & pin `https://migri.vihta.com/public/migri/#/home`. It self-reloads every
   5 min to keep the session fresh.

---

## ⚠️ Run only ONE watcher at a time

Telegram allows a single `getUpdates` consumer. Running the server **and** the
userscript at once → `409 Conflict` on `/status` **and** duplicate alerts. Pick one
(the server is the laptop-independent choice; disable the userscript when it runs).

## Telegram commands
- `/status` — last poll time, result (slots / earliest), session state.
- Any message from an unlisted chat → the bot replies with that chat id, so you can
  add it to `TELEGRAM_CHAT_IDS` (how to onboard a second recipient).

## Reference — stdlib Python poller (CF-blocked)

`migri_watcher/` (config/api/slots/state/notify/watcher, 21 passing tests:
`python -m pytest`) is a clean stdlib poller. It **cannot reach the live API**
(self-minted session → 403); kept for the reusable slot/window/dedup logic, which
the headless watcher imports.
