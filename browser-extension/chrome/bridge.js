// GovShield spike: relay between the page world and the extension.
//
// probe-main.js runs in the page's MAIN world, where a fetch to the local service
// would be stopped by the page's CSP and by Chrome's Local Network Access check.
// This content script runs in the normal isolated world, where chrome.runtime is
// available, so it just carries the messages one hop: page -> background.js, and
// the answer back.
//
// Operations that travel over it:
//   mask  the text parts of a send -> masked texts plus the token map
//   map   the tokens known for a conversation -> used to rewrite the stored
//         conversation the page renders from after the stream
//   file  the raw bytes of an upload -> masked bytes plus the tokens they carry
//   fetchFile  the bytes of a file ChatGPT generated, fetched by the extension (used when the
//         page itself is not allowed to read the link), so tokens in it can be put back
//
// It carries data only. The service address and the token live in background.js,
// so nothing in the page can read them.
//
// Bytes travel as base64: extension messaging serialises to JSON, so an
// ArrayBuffer would not survive the hop to the service worker.
(() => {
  const MARK = 1; // same marker probe-main.js uses
  const MAX_TEXTS = 64;
  const MAX_FILE_B64 = 7 * 1024 * 1024; // 5 MB of file, base64 encoded

  function fromB64(b64) {
    const bin = atob(b64);
    const out = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out.buffer;
  }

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
    } else if (d.op === "revealState") {
      msg = { type: "govshield.revealState" };
    } else if (d.op === "openUnlock") {
      msg = { type: "govshield.openUnlock" };
    } else if (d.op === "lock") {
      msg = { type: "govshield.lock" };
    } else if (d.op === "stats") {
      msg = { type: "govshield.stats" };
    } else if (d.op === "fetchFile") {
      if (typeof d.url !== "string" || d.url.length > 4096) return;
      msg = { type: "govshield.fetchFile", url: d.url };
    } else if (d.op === "file") {
      if (typeof d.bytes !== "string" || !d.bytes || d.bytes.length > MAX_FILE_B64) return;
      msg = {
        type: "govshield.maskFile",
        name: typeof d.name === "string" ? d.name.slice(0, 120) : "",
        mime: typeof d.mime === "string" ? d.mime.slice(0, 120) : "",
        b64: d.bytes,
        conversationId
      };
    } else {
      return;
    }

    try {
      chrome.runtime.sendMessage(msg, (reply) => {
        const err = chrome.runtime.lastError;
        let result = reply && reply.result;
        // Hand the page real bytes, not a base64 string it would have to decode.
        if (result && typeof result.b64 === "string") {
          try {
            result.bytes = fromB64(result.b64);
          } catch (e) {
            result = null;
          }
          if (result) delete result.b64;
        }
        window.postMessage({
          __govshield: MARK,
          dir: "reply",
          id: d.id,
          result,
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
