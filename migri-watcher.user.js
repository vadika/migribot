// ==UserScript==
// @name         Migri slot watcher (Tampere · permanent residence · family 3)
// @namespace    migribot
// @version      2.3.0
// @description  Watches the Migri/Vihta API for a free Pysyvä oleskelulupa family (3) slot at Tampere within 30 days and alerts via Telegram. Runs inside your real browser and REUSES the app's own server-blessed vihta-session UUID (a self-minted one is rejected with 403). Twice-daily heartbeat.
// @match        https://migri.vihta.com/public/migri/*
// @run-at       document-start
// @grant        GM_xmlhttpRequest
// @connect      api.telegram.org
// ==/UserScript==
(function () {
  "use strict";

  // ===== CONFIG =====
  const TELEGRAM_BOT_TOKEN = "PASTE_BOT_TOKEN_HERE";
  // One or more recipients.
  const TELEGRAM_CHAT_IDS = ["PASTE_CHAT_ID_HERE"];
  // To find a chat id: that person messages the bot once — the bot replies with
  // their chat id (because they're not yet on the list). Add it here and save.
  // ==================

  // --- isolated world: Telegram I/O (GM_xmlhttpRequest bypasses the page CSP) ---
  const TG = "https://api.telegram.org/bot" + TELEGRAM_BOT_TOKEN + "/";
  const configured = TELEGRAM_BOT_TOKEN && TELEGRAM_BOT_TOKEN.indexOf("PASTE") !== 0;
  let lastStatus = null; // {ts, ok, slots, earliest, err, vs}

  function send(chatId, text) {
    if (!configured) { console.log("[migribot] telegram not configured:\n" + text); return; }
    GM_xmlhttpRequest({
      method: "POST", url: TG + "sendMessage",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      data: "chat_id=" + encodeURIComponent(chatId) + "&text=" + encodeURIComponent(text),
      onload: (r) => console.log("[migribot] tg", chatId, r.status),
      onerror: () => console.log("[migribot] tg error"),
    });
  }
  function broadcast(text) {
    if (!configured) { console.log("[migribot] telegram not configured:\n" + text); return; }
    TELEGRAM_CHAT_IDS.forEach((id) => send(id, text));
  }

  function fmtAgo(ms) {
    const s = Math.round(ms / 1000);
    if (s < 60) return s + "s";
    const m = Math.round(s / 60);
    if (m < 60) return m + "m";
    return Math.round(m / 60) + "h";
  }
  function statusText() {
    const head = "Watching: Tampere · Pysyvä oleskelulupa · 3 · next 30 days";
    if (!lastStatus) return "📊 migribot: starting up — no poll completed yet.\n" + head;
    const when = new Date(lastStatus.ts).toLocaleString("sv-SE", { timeZone: "Europe/Helsinki" });
    const line = lastStatus.ok
      ? "✅ OK — " + lastStatus.slots + " slots; earliest " + (lastStatus.earliest || "none")
      : "⚠️ FAILED — " + (lastStatus.err || "unknown");
    return "📊 migribot status\n" +
      "Last poll: " + when + " (" + fmtAgo(Date.now() - lastStatus.ts) + " ago)\n" +
      line + "\n" +
      "Session captured: " + (lastStatus.vs ? "yes" : "no") + "\n" + head;
  }

  // receive alert text + poll-status from the page-world watcher
  window.addEventListener("message", function (e) {
    const d = e.data;
    if (!d) return;
    if (d.__migribot === "tg") broadcast(d.text);
    else if (d.__migribot === "status") lastStatus = { ts: d.ts, ok: d.ok, slots: d.slots, earliest: d.earliest, err: d.err, vs: d.vs };
  });

  // --- /status command: long-poll getUpdates and reply (owner chat only) ---
  let offset = parseInt(localStorage.getItem("migribot_tg_offset") || "0", 10) || 0;
  function setOffset(v) { offset = v; try { localStorage.setItem("migribot_tg_offset", String(v)); } catch (e) {} }
  function handleUpdates(list) {
    const allow = TELEGRAM_CHAT_IDS.map(String);
    for (const u of list) {
      setOffset(u.update_id + 1);
      const m = u.message;
      if (!m || !m.text) continue;
      const cid = String(m.chat && m.chat.id);
      const cmd = m.text.trim().toLowerCase();
      if (allow.indexOf(cid) >= 0) {
        if (cmd.indexOf("/status") === 0) send(cid, statusText());
      } else {
        // unknown sender — tell them their id so the owner can add them
        send(cid, "👋 Your Telegram chat id: " + cid +
          "\nAsk the owner to add it to the watcher (TELEGRAM_CHAT_IDS).");
      }
    }
  }
  function pollUpdates() {
    if (!configured) return;
    GM_xmlhttpRequest({
      method: "GET", url: TG + "getUpdates?timeout=30&offset=" + offset, timeout: 40000,
      onload: function (r) { try { const j = JSON.parse(r.responseText); if (j.ok) handleUpdates(j.result); } catch (err) {} pollUpdates(); },
      onerror: function () { setTimeout(pollUpdates, 5000); },
      ontimeout: function () { pollUpdates(); },
    });
  }
  if (configured && offset === 0) {
    // first run ever: skip backlog so we don't reply to old /status messages
    GM_xmlhttpRequest({
      method: "GET", url: TG + "getUpdates?offset=-1", timeout: 15000,
      onload: function (r) { try { const j = JSON.parse(r.responseText); if (j.ok && j.result.length) setOffset(j.result[j.result.length - 1].update_id + 1); } catch (err) {} pollUpdates(); },
      onerror: function () { pollUpdates(); },
      ontimeout: function () { pollUpdates(); },
    });
  } else if (configured) {
    pollUpdates(); // resume from persisted offset (survives the per-cycle reloads)
  }

  // --- page (MAIN) world watcher: must run here to hook the app's XHR and
  //     reuse its vihta-session UUID. Injected as a <script> (CSP allows inline). ---
  function pageWorld() {
    "use strict";
    const BASE = "https://migri.vihta.com/public/migri/api/";
    const OFFICE_ID = "08d44a6b-af37-4a30-8462-1d6f5fc5cd61"; // Tampere
    const SERVICE_ID = "3e03034d-a44b-4771-b1e5-2c4a6f581b7d"; // 5. Pysyvä oleskelulupa
    const OFFICE_NAME = "Tampere";
    const PERSONS = 3, MODE = "FAMILY", WINDOW_DAYS = 30, POLL_MS = 300000;
    const HEARTBEAT_HOURS = [9, 21];
    const HOME_URL = "https://migri.vihta.com/public/migri/#/home";
    const HKI = "Europe/Helsinki";
    const log = (...a) => console.log("[migribot]", ...a);
    let VS = null;

    // Capture the app's server-blessed vihta-session UUID from its own requests.
    const _srh = XMLHttpRequest.prototype.setRequestHeader;
    XMLHttpRequest.prototype.setRequestHeader = function (k, v) {
      if (v && String(k).toLowerCase() === "vihta-session") VS = v;
      return _srh.apply(this, arguments);
    };

    const tg = (text) => window.postMessage({ __migribot: "tg", text }, "*");
    const postStatus = (ok, slots, earliest, err) =>
      window.postMessage({ __migribot: "status", ts: Date.now(), ok, slots, earliest, err, vs: !!VS }, "*");

    function fmtLocal(d) {
      return new Intl.DateTimeFormat("sv-SE", {
        timeZone: HKI, year: "numeric", month: "2-digit", day: "2-digit",
        hour: "2-digit", minute: "2-digit", hour12: false,
      }).format(d).replace(",", " ").trim();
    }
    const localDate = (d) => fmtLocal(d).slice(0, 10);
    const localHour = (d) => parseInt(new Intl.DateTimeFormat("en-GB", { timeZone: HKI, hour: "2-digit", hour12: false }).format(d), 10);
    function addDays(ymd, n) { const d = new Date(ymd + "T00:00:00Z"); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); }
    function getJSON(k, def) { try { return JSON.parse(localStorage.getItem(k)) || def; } catch (e) { return def; } }
    function setJSON(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) {} }

    function parseSlots(raw) {
      const items = (raw && Array.isArray(raw.availabilities)) ? raw.availabilities : [];
      return items.filter((it) => it && it.startTimestamp).map((it) => {
        const d = new Date(it.startTimestamp);
        return { key: String(it.startTimestamp), date: localDate(d), label: fmtLocal(d), ts: d.getTime() };
      });
    }
    const inWindow = (s, today) => s.date >= today && s.date <= addDays(today, WINDOW_DAYS);
    const fmtAlert = (s) =>
      "🟢 Migri slot free!\nPysyvä oleskelulupa · " + OFFICE_NAME + " · " + PERSONS +
      " perheenjäsentä\n📅 " + s.label + "\nBook now: " + HOME_URL +
      "\n(slots go fast — book immediately)";
    const fmtHeartbeat = (e) => e
      ? "💤 Migri watcher alive. Earliest available slot now: " + e.label + " (" + OFFICE_NAME + ")."
      : "💤 Migri watcher alive. Earliest available slot now: none returned.";

    async function fetchUpcoming(startDate) {
      if (!VS) throw new Error("no vihta-session captured yet");
      const params = new URLSearchParams({
        mode: MODE, office_id: OFFICE_ID, start_date: startDate,
        start_hours: "0", end_hours: "24", max_amount: "24",
      });
      const headers = {
        "Content-Type": "application/json;charset=UTF-8",
        "Accept": "application/json, text/plain, */*",
        "vihta-session": VS,
      };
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

    async function runOnce() {
      const now = new Date(), today = localDate(now);
      let slots;
      try {
        slots = parseSlots(await fetchUpcoming(today));
      } catch (e) {
        log("fetch failed:", e.message);
        postStatus(false, 0, "", e.message);
        return;
      }
      slots.sort((a, b) => a.ts - b.ts);
      postStatus(true, slots.length, slots[0] ? slots[0].label : "", "");
      const seen = getJSON("migribot_seen", {});
      for (const s of slots) {
        if (inWindow(s, today) && !(s.key in seen)) {
          tg(fmtAlert(s)); seen[s.key] = today; log("ALERT", s.label);
        }
      }
      const cutoff = addDays(today, -(WINDOW_DAYS + 1));
      for (const k in seen) if (seen[k] < cutoff) delete seen[k];
      setJSON("migribot_seen", seen);

      const hb = getJSON("migribot_hb", {}), hr = localHour(now);
      for (const h of HEARTBEAT_HOURS) {
        if (hr === h && hb[h] !== today) { tg(fmtHeartbeat(slots[0])); hb[h] = today; }
      }
      setJSON("migribot_hb", hb);
      log("cycle ok,", slots.length, "slots,", slots.length ? "earliest " + slots[0].label : "none");
    }

    async function cycleThenReload() {
      try { await runOnce(); } catch (e) {}
      setTimeout(function () { location.reload(); }, POLL_MS); // fresh session next cycle
    }
    log("watcher installed; poll-then-reload every", POLL_MS / 1000, "s");
    setTimeout(cycleThenReload, 10000); // wait for the app's first request so VS is captured
  }

  const el = document.createElement("script");
  el.textContent = "(" + pageWorld.toString() + ")();";
  (document.documentElement || document.head).appendChild(el);
  el.remove();
})();
