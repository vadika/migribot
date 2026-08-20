// migribot content script — runs inside a real (non-automated) Chrome on the
// Migri tab, which is the only client Cloudflare lets reach /api/*.
// Polls every 5 min, alerts on new in-window slots, heartbeats twice daily.
(function () {
  "use strict";

  const CFG = (typeof MIGRIBOT_CFG !== "undefined") ? MIGRIBOT_CFG : { token: "", chat: "" };

  const BASE = "https://migri.vihta.com/public/migri/api/";
  const OFFICE_ID = "08d44a6b-af37-4a30-8462-1d6f5fc5cd61"; // Tampere
  const SERVICE_ID = "3e03034d-a44b-4771-b1e5-2c4a6f581b7d"; // 5. Pysyvä oleskelulupa
  const OFFICE_NAME = "Tampere";
  const PERSONS = 3;
  const MODE = "FAMILY";
  const WINDOW_DAYS = 30;
  const POLL_MS = 300000; // 5 min
  const HEARTBEAT_HOURS = [9, 21]; // Europe/Helsinki
  const HOME_URL = "https://migri.vihta.com/public/migri/#/home";

  const TAG = "[migribot]";
  const log = (...a) => console.log(TAG, ...a);
  const HKI = "Europe/Helsinki";

  function fmtLocal(date) {
    return new Intl.DateTimeFormat("sv-SE", {
      timeZone: HKI, year: "numeric", month: "2-digit", day: "2-digit",
      hour: "2-digit", minute: "2-digit", hour12: false,
    }).format(date).replace(",", "").trim();
  }
  function localDate(date) { return fmtLocal(date).slice(0, 10); }
  function localHour(date) {
    return parseInt(new Intl.DateTimeFormat("en-GB", {
      timeZone: HKI, hour: "2-digit", hour12: false,
    }).format(date), 10);
  }
  function addDays(ymd, n) {
    const d = new Date(ymd + "T00:00:00Z");
    d.setUTCDate(d.getUTCDate() + n);
    return d.toISOString().slice(0, 10);
  }

  async function getJSON(k, def) {
    const o = await chrome.storage.local.get(k);
    try { return o[k] ? JSON.parse(o[k]) : def; } catch (e) { return def; }
  }
  async function setJSON(k, v) { await chrome.storage.local.set({ [k]: JSON.stringify(v) }); }

  function telegram(text) {
    if (!CFG.token || CFG.token.startsWith("PASTE")) { log("telegram not configured:\n" + text); return; }
    chrome.runtime.sendMessage({ type: "tg", token: CFG.token, chat: CFG.chat, text });
  }

  async function fetchUpcoming(startDate) {
    const s = await fetch(BASE + "sessions", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: "{}", credentials: "include",
    });
    const vs = s.headers.get("vihta-session");
    const params = new URLSearchParams({
      mode: MODE, office_id: OFFICE_ID, start_date: startDate,
      start_hours: "0", end_hours: "24", max_amount: "24",
    });
    const headers = { "Content-Type": "application/json" };
    if (vs) headers["vihta-session"] = vs;
    const body = JSON.stringify({
      serviceSelections: Array.from({ length: PERSONS }, () => ({ values: [SERVICE_ID] })),
      extraServices: [],
    });
    const r = await fetch(BASE + "upcoming/services?" + params.toString(), {
      method: "POST", headers, body, credentials: "include",
    });
    if (!r.ok) throw new Error("upcoming HTTP " + r.status);
    return r.json();
  }

  function parseSlots(raw) {
    const items = (raw && Array.isArray(raw.availabilities)) ? raw.availabilities : [];
    return items.filter((it) => it && it.startTimestamp).map((it) => {
      const d = new Date(it.startTimestamp);
      return { key: String(it.startTimestamp), date: localDate(d), label: fmtLocal(d), ts: d.getTime() };
    });
  }
  function inWindow(slot, today) { return slot.date >= today && slot.date <= addDays(today, WINDOW_DAYS); }

  function formatAlert(slot) {
    return "🟢 Migri slot free!\n" +
      "Pysyvä oleskelulupa · " + OFFICE_NAME + " · " + PERSONS + " perheenjäsentä\n" +
      "📅 " + slot.label + "\n" + "Book now: " + HOME_URL + "\n" +
      "(slots go fast — book immediately)";
  }
  function formatHeartbeat(earliest) {
    if (!earliest) return "💤 Migri watcher (artemis2) alive. Earliest available slot now: none returned.";
    return "💤 Migri watcher (artemis2) alive. Earliest available slot now: " + earliest.label + " (" + OFFICE_NAME + ").";
  }

  let firstRun = true;

  async function runOnce() {
    const now = new Date();
    const today = localDate(now);
    let slots;
    try {
      slots = parseSlots(await fetchUpcoming(today));
    } catch (e) {
      log("fetch failed:", e.message);
      if (firstRun) { telegram("⚠️ migribot started on artemis2 but the first API call failed: " + e.message + " (likely Cloudflare 403 or maintenance)."); firstRun = false; }
      return;
    }
    slots.sort((a, b) => a.ts - b.ts);

    if (firstRun) {
      telegram("✅ migribot live on artemis2. First fetch ok: " + slots.length + " slots; " +
               (slots.length ? "earliest " + slots[0].label : "none") + ". Watching Tampere, next " + WINDOW_DAYS + " days.");
      firstRun = false;
    }

    const seen = await getJSON("seen", {});
    for (const slot of slots) {
      if (inWindow(slot, today) && !(slot.key in seen)) {
        telegram(formatAlert(slot));
        seen[slot.key] = today;
        log("ALERT", slot.label);
      }
    }
    const cutoff = addDays(today, -(WINDOW_DAYS + 1));
    for (const k of Object.keys(seen)) if (seen[k] < cutoff) delete seen[k];
    await setJSON("seen", seen);

    const hb = await getJSON("hb", {});
    const hour = localHour(now);
    for (const h of HEARTBEAT_HOURS) {
      if (hour === h && hb[h] !== today) {
        telegram(formatHeartbeat(slots[0]));
        hb[h] = today;
      }
    }
    await setJSON("hb", hb);
    log("cycle ok,", slots.length, "slots,", slots.length ? "earliest " + slots[0].label : "none");
  }

  log("started; polling every", POLL_MS / 1000, "s");
  runOnce();
  setInterval(runOnce, POLL_MS);
})();
