// GovShield spike: relay between the page world and the extension.
//
// probe-main.js runs in the page's MAIN world, where a fetch to the local service
// would be stopped by the page's CSP and by Chrome's Local Network Access check.
// This content script runs in the normal isolated world, where chrome.runtime is
// available, so it just carries the messages one hop: page -> background.js, and
// the answer back.
//
// Two operations travel over it:
//   mask  the text parts of a send -> masked texts plus the token map
//   map   the tokens known for a conversation -> used to rewrite the stored
//         conversation the page renders from after the stream
//
// It carries data only. The service address and the token live in background.js,
// so nothing in the page can read them.
(() => {
  const MARK = 1; // same marker probe-main.js uses
  const MAX_TEXTS = 64;

  window.addEventListener("message", (event) => {
    if (event.source !== window) return; // only this window, not an iframe
    const d = event.data;
    if (!d || d.__govshield !== MARK || d.dir !== "request" || typeof d.id !== "string") return;

    const conversationId = typeof d.conversationId === "string" ? d.conversationId.slice(0, 64) : "";
    let msg;
    if (d.op === "mask") {
      if (!Array.isArray(d.texts) || !d.texts.length || d.texts.length > MAX_TEXTS) return;
      msg = { type: "govshield.mask", texts: d.texts.map((t) => (typeof t === "string" ? t : "")), conversationId };
    } else if (d.op === "map") {
      msg = { type: "govshield.map", conversationId };
    } else if (d.op === "stats") {
      msg = { type: "govshield.stats" };
    } else {
      return;
    }

    try {
      chrome.runtime.sendMessage(msg, (reply) => {
        const err = chrome.runtime.lastError;
        window.postMessage({
          __govshield: MARK,
          dir: "reply",
          id: d.id,
          result: reply && reply.result,
          error: err ? err.message : (reply && reply.error)
        }, "*");
      });
    } catch (e) {
      window.postMessage({
        __govshield: MARK,
        dir: "reply",
        id: d.id,
        error: String((e && e.message) || e)
      }, "*");
    }
  });
})();
