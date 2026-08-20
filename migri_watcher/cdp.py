"""Minimal Chrome DevTools Protocol client + headless-Chrome launcher.

Used by the browser_watcher: a real Chrome (under Xvfb) loads the Vihta SPA so the
app establishes a Cloudflare-blessed session; we capture its vihta-session UUID and
issue the slot query from the page context (the only client Cloudflare accepts).
Stdlib only except `websocket-client` (apt: python3-websocket).
"""
from __future__ import annotations

import json
import subprocess
import time
import urllib.request

from websocket import create_connection


class Browser:
    def __init__(self, chrome_bin="google-chrome", profile="/tmp/migribot-profile",
                 port=9222, use_xvfb=True):
        self.chrome_bin = chrome_bin
        self.profile = profile
        self.port = port
        self.use_xvfb = use_xvfb
        self.proc = None
        self.ws = None
        self._id = 0

    # ---- lifecycle ----
    def launch(self, timeout=40):
        argv = []
        if self.use_xvfb:
            argv += ["xvfb-run", "-a"]
        argv += [
            self.chrome_bin,
            "--user-data-dir=" + self.profile,
            "--remote-debugging-port=" + str(self.port),
            "--remote-allow-origins=*",
            "--no-first-run", "--no-default-browser-check",
            "--disable-background-timer-throttling",
            "about:blank",
        ]
        self.proc = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                urllib.request.urlopen("http://127.0.0.1:%d/json/version" % self.port, timeout=3).read()
                return
            except Exception:
                time.sleep(1)
        raise RuntimeError("Chrome DevTools did not come up on port %d" % self.port)

    def connect(self):
        targets = json.load(urllib.request.urlopen("http://127.0.0.1:%d/json" % self.port, timeout=10))
        pages = [t for t in targets if t.get("type") == "page"]
        if not pages:
            raise RuntimeError("no page target")
        self.ws = create_connection(pages[0]["webSocketDebuggerUrl"], max_size=None,
                                    suppress_origin=True, timeout=60)
        self.cmd("Page.enable")
        self.cmd("Runtime.enable")

    def cmd(self, method, params=None, timeout=60):
        self._id += 1
        mid = self._id
        self.ws.settimeout(timeout)
        self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError("CDP error: %s" % msg["error"])
                return msg.get("result", {})
            # ignore events

    # ---- helpers ----
    def add_init_script(self, source):
        self.cmd("Page.addScriptToEvaluateOnNewDocument", {"source": source})

    def navigate(self, url):
        self.cmd("Page.navigate", {"url": url})

    def evaluate(self, expression, await_promise=True, timeout=60):
        r = self.cmd("Runtime.evaluate", {
            "expression": expression,
            "awaitPromise": await_promise,
            "returnByValue": True,
        }, timeout=timeout)
        return r.get("result", {}).get("value")

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def close(self):
        try:
            if self.ws:
                self.ws.close()
        except Exception:
            pass
        try:
            if self.proc:
                self.proc.terminate()
        except Exception:
            pass
