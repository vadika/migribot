// Background service worker: relays Telegram sends (not subject to page CSP).
chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg && msg.type === "tg") {
    fetch("https://api.telegram.org/bot" + msg.token + "/sendMessage", {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: "chat_id=" + encodeURIComponent(msg.chat) +
            "&text=" + encodeURIComponent(msg.text),
    })
      .then((r) => r.text())
      .then(() => sendResponse({ ok: true }))
      .catch((e) => sendResponse({ ok: false, error: String(e) }));
    return true; // async response
  }
});
