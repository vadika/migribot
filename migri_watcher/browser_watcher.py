"""Headless (laptop-independent) Migri watcher.

Drives a real Chrome (under Xvfb) on a server via CDP: Chrome loads the Vihta SPA
so the app establishes a Cloudflare-blessed session; we capture its vihta-session
UUID and run the slot query from the page context. Parsing, dedup, Telegram alerts
and the /status command are plain Python (api.telegram.org is not CF-gated), reusing
the tested slots/state/notify modules.

Config: migri_watcher/config.local (KEY=VALUE), keys:
  TELEGRAM_BOT_TOKEN=...
  TELEGRAM_CHAT_IDS=123456,789012
  POLL_INTERVAL_SECONDS=300        (optional)
  WINDOW_DAYS=30                   (optional)
  CHROME_BIN=google-chrome         (optional)
  PROFILE_DIR=/home/you/migribot/chrome-profile  (optional)

Run:  python3 -m migri_watcher.browser_watcher
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

from .cdp import Browser
from .config import _read_file
from .notify import send_telegram
from .slots import parse_slots, slot_key, in_window, earliest
from .state import WatchState, load_state, save_state

log = logging.getLogger("migribot")
HKI = ZoneInfo("Europe/Helsinki")

BASE = "https://migri.vihta.com/public/migri/api/"
RESERVATION_URL = "https://migri.vihta.com/public/migri/#/reservation"
HOME_URL = "https://migri.vihta.com/public/migri/#/home"
OFFICE_ID = "08d44a6b-af37-4a30-8462-1d6f5fc5cd61"   # Tampere
SERVICE_ID = "3e03034d-a44b-4771-b1e5-2c4a6f581b7d"  # 5. Pysyvä oleskelulupa
OFFICE_NAME = "Tampere"
PERSONS = 3
MODE = "FAMILY"
HEARTBEAT_HOURS = (9, 21)
CAPTURE_WAIT_S = 12  # let the SPA establish its session after a (re)load

CAPTURE_HOOK = (
    "(function(){var H=XMLHttpRequest.prototype.setRequestHeader;"
    "XMLHttpRequest.prototype.setRequestHeader=function(k,v){"
    "if(v&&String(k).toLowerCase()==='vihta-session')window.__VS=v;"
    "return H.apply(this,arguments);};})();"
)


def load_cfg():
    cfg = _read_file(Path(__file__).with_name("config.local"))
    token = cfg.get("TELEGRAM_BOT_TOKEN", "")
    chats = [c.strip() for c in cfg.get("TELEGRAM_CHAT_IDS", "").split(",") if c.strip()]
    return {
        "token": token,
        "chats": chats,
        "poll": int(cfg.get("POLL_INTERVAL_SECONDS", "300")),
        "window_days": int(cfg.get("WINDOW_DAYS", "30")),
        "chrome_bin": cfg.get("CHROME_BIN", "google-chrome"),
        "profile": cfg.get("PROFILE_DIR", "/tmp/migribot-profile"),
        "state_path": cfg.get("STATE_PATH", str(Path(__file__).with_name("state.json"))),
    }


def upcoming_expr(start_date):
    params = urllib.parse.urlencode({
        "mode": MODE, "office_id": OFFICE_ID, "start_date": start_date,
        "start_hours": 0, "end_hours": 24, "max_amount": 24,
    })
    url = BASE + "upcoming/services?" + params
    body = json.dumps({
        "serviceSelections": [{"values": [SERVICE_ID]}] * PERSONS,
        "extraServices": [],
    })
    return (
        "(async()=>{var U=window.__VS;"
        "if(!U)return JSON.stringify({error:'no_vs'});"
        "try{var H={'Content-Type':'application/json;charset=UTF-8',"
        "'Accept':'application/json, text/plain, */*','vihta-session':U};"
        "var r=await fetch(" + json.dumps(url) + ",{method:'POST',headers:H,body:"
        + json.dumps(body) + ",credentials:'include'});"
        "var t=await r.text();return JSON.stringify({status:r.status,body:t});}"
        "catch(e){return JSON.stringify({error:String(e)});}})()"
    )


# ---- shared status for the /status command ----
_status = {"ts": None, "ok": False, "slots": 0, "earliest": "", "err": ""}
_status_lock = threading.Lock()


def set_status(ok, slots, earliest, err):
    with _status_lock:
        _status.update(ts=time.time(), ok=ok, slots=slots, earliest=earliest, err=err)


def status_text(window_days):
    with _status_lock:
        s = dict(_status)
    head = "Watching: %s · Pysyvä oleskelulupa · %d · next %d days" % (OFFICE_NAME, PERSONS, window_days)
    if not s["ts"]:
        return "📊 migribot (server): starting up — no poll completed yet.\n" + head
    when = dt.datetime.fromtimestamp(s["ts"], HKI).strftime("%Y-%m-%d %H:%M")
    age = int(time.time() - s["ts"])
    ago = ("%ds" % age) if age < 60 else ("%dm" % (age // 60)) if age < 3600 else ("%dh" % (age // 3600))
    line = ("✅ OK — %d slots; earliest %s" % (s["slots"], s["earliest"] or "none")) if s["ok"] \
        else ("⚠️ FAILED — %s" % (s["err"] or "unknown"))
    return "📊 migribot status (server)\nLast poll: %s (%s ago)\n%s\n%s" % (when, ago, line, head)


def broadcast(token, chats, text):
    for c in chats:
        send_telegram(token, c, text)


def status_thread(cfg):
    """Long-poll getUpdates and answer /status (listed chats); tell unknowns their id."""
    token, chats, window_days = cfg["token"], cfg["chats"], cfg["window_days"]
    base = "https://api.telegram.org/bot%s/" % token
    offset = 0
    try:  # skip backlog
        r = urllib.request.urlopen(base + "getUpdates?offset=-1", timeout=15).read()
        res = json.loads(r).get("result", [])
        if res:
            offset = res[-1]["update_id"] + 1
    except Exception:
        pass
    while True:
        try:
            r = urllib.request.urlopen(base + "getUpdates?timeout=30&offset=%d" % offset, timeout=40).read()
            for u in json.loads(r).get("result", []):
                offset = u["update_id"] + 1
                m = u.get("message") or {}
                text = (m.get("text") or "").strip().lower()
                cid = str((m.get("chat") or {}).get("id", ""))
                if not cid:
                    continue
                if cid in chats:
                    if text.startswith("/status"):
                        send_telegram(token, cid, status_text(window_days))
                else:
                    send_telegram(token, cid, "👋 Your Telegram chat id: %s\nAsk the owner to add it." % cid)
        except Exception as e:
            log.warning("getUpdates: %s", e)
            time.sleep(5)


def fmt_alert(slot):
    return ("🟢 Migri slot free!\nPysyvä oleskelulupa · %s · %d perheenjäsentä\n📅 %s\nBook now: %s\n"
            "(slots go fast — book immediately)") % (OFFICE_NAME, PERSONS, slot.start.strftime("%Y-%m-%d %H:%M"), HOME_URL)


def fmt_heartbeat(slot):
    if not slot:
        return "💤 migribot (server) alive. Earliest available slot now: none returned."
    return "💤 migribot (server) alive. Earliest available slot now: %s (%s)." % (slot.start.strftime("%Y-%m-%d %H:%M"), OFFICE_NAME)


def run():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    cfg = load_cfg()
    if not cfg["token"] or not cfg["chats"]:
        raise SystemExit("config.local needs TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_IDS")

    state = load_state(cfg["state_path"])
    threading.Thread(target=status_thread, args=(cfg,), daemon=True).start()

    br = Browser(chrome_bin=cfg["chrome_bin"], profile=cfg["profile"])
    log.info("launching Chrome (headless via Xvfb)...")
    br.launch()
    br.connect()
    br.add_init_script(CAPTURE_HOOK)
    log.info("watcher started; polling every %ss", cfg["poll"])
    first_ok = False

    while True:
        cycle_start = time.time()
        try:
            br.navigate(RESERVATION_URL)        # fresh session each cycle
            time.sleep(CAPTURE_WAIT_S)          # let the SPA mint/capture vihta-session
            now = dt.datetime.now(HKI)
            today = now.date()
            raw = json.loads(br.evaluate(upcoming_expr(today.isoformat())))
            if raw.get("error") or raw.get("status") != 200:
                raise RuntimeError("upcoming %s" % (raw.get("error") or raw.get("status")))
            slots = parse_slots(json.loads(raw["body"]), office_name=OFFICE_NAME)
            slots.sort(key=lambda s: s.start)
            set_status(True, len(slots), slots[0].start.strftime("%Y-%m-%d %H:%M") if slots else "", "")
            if not first_ok:
                first_ok = True
                broadcast(cfg["token"], cfg["chats"],
                          "✅ migribot (server) live. %d slots; earliest %s. Watching %s, next %d days." %
                          (len(slots), slots[0].start.strftime("%Y-%m-%d %H:%M") if slots else "none",
                           OFFICE_NAME, cfg["window_days"]))

            for s in slots:
                if in_window(s, today, cfg["window_days"]) and state.is_new(slot_key(s)):
                    broadcast(cfg["token"], cfg["chats"], fmt_alert(s))
                    state.mark_seen(slot_key(s), today)
                    log.info("ALERT %s", s.start)
            for h in state.due_heartbeats(now.replace(tzinfo=None), HEARTBEAT_HOURS):
                broadcast(cfg["token"], cfg["chats"], fmt_heartbeat(earliest(slots)))
                state.mark_heartbeat(h, today)
            state.prune(today, cfg["window_days"])
            save_state(state, cfg["state_path"])
            log.info("cycle ok, %d slots, earliest %s", len(slots),
                     slots[0].start.strftime("%Y-%m-%d %H:%M") if slots else "none")
        except Exception as e:
            log.warning("cycle failed: %s", e)
            set_status(False, 0, "", str(e))
            if not br.alive():
                log.error("Chrome died; relaunching")
                try: br.close()
                except Exception: pass
                br = Browser(chrome_bin=cfg["chrome_bin"], profile=cfg["profile"])
                br.launch(); br.connect(); br.add_init_script(CAPTURE_HOOK)

        time.sleep(max(5, cfg["poll"] - (time.time() - cycle_start)))


if __name__ == "__main__":
    run()
