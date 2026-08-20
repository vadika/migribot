// ==UserScript==
// @name         migribot-discovery
// @namespace    migribot
// @version      1.0.0
// @description  Diagnostic: logs every /api/* request the Migri app makes (method, path, body, vihta-session in/out, status) by hooking XHR/fetch at document-start. Install alongside the main watcher only while debugging, then remove. @grant none so it shares the page's XHR.
// @match        https://migri.vihta.com/public/migri/*
// @run-at       document-start
// @grant        none
// ==/UserScript==
(function () {
  "use strict";
  window.__disco = [];
  function rec(o) {
    window.__disco.push(o);
    console.log("[DISCO]", o.m, o.u.replace(location.origin, ""), "->", o.s,
      "| body:", (o.b || "").slice(0, 160),
      "| vsReq:", o.vsReq || "-", "| vsResp:", o.vsResp || "-");
  }

  // --- XMLHttpRequest hook (the app uses XHR/axios) ---
  const O = XMLHttpRequest.prototype.open;
  const S = XMLHttpRequest.prototype.send;
  const H = XMLHttpRequest.prototype.setRequestHeader;
  XMLHttpRequest.prototype.open = function (m, u) {
    this.__m = m; this.__u = u; this.__h = {};
    return O.apply(this, arguments);
  };
  XMLHttpRequest.prototype.setRequestHeader = function (k, v) {
    this.__h = this.__h || {};
    this.__h[String(k).toLowerCase()] = v;
    return H.apply(this, arguments);
  };
  XMLHttpRequest.prototype.send = function (b) {
    const s = this;
    if (this.__u && this.__u.indexOf("/api/") >= 0) {
      this.addEventListener("loadend", function () {
        rec({
          m: s.__m, u: s.__u, s: s.status,
          b: typeof b === "string" ? b : "",
          vsReq: (s.__h || {})["vihta-session"],
          vsResp: s.getResponseHeader && s.getResponseHeader("vihta-session"),
        });
      });
    }
    return S.apply(this, arguments);
  };

  // --- fetch hook ---
  const F = window.fetch;
  window.fetch = function (i, init) {
    const u = typeof i === "string" ? i : (i && i.url);
    const m = (init && init.method) || "GET";
    const b = init && init.body;
    const p = F.apply(this, arguments);
    if (u && u.indexOf("/api/") >= 0) {
      p.then((r) => rec({
        m, u, s: r.status,
        b: typeof b === "string" ? b : "",
        vsReq: (init && init.headers && (init.headers["vihta-session"] || init.headers["Vihta-Session"])) || "",
        vsResp: r.headers.get("vihta-session"),
      })).catch(() => {});
    }
    return p;
  };

  // dump everything captured so far
  window.dumpDisco = () => JSON.stringify(window.__disco, null, 1);
  console.log("[DISCO] installed");
})();
