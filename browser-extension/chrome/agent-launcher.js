// GovShield table assistant inside the chat pages (ChatGPT, Gemini, Claude): a small button that opens the
// assistant (agent.html) in a panel beside the chat. The panel is the extension's own page in an iframe:
// the file you choose and the answers never touch the chat page, and this script never sees them.
// If the site's page policy refuses the panel, the button opens the assistant in a small window instead.
(() => {
  "use strict";
  if (window.__govshieldLauncher) return;
  window.__govshieldLauncher = true;

  const SRC = chrome.runtime.getURL("agent.html?embed=1");
  const ORIGIN = new URL(SRC).origin;
  let host = null, root = null, panel = null, frame = null, note = null, ready = false, timer = 0;
  let pending = null;                  // a sensitive table waiting for the panel to be ready
  const seen = new Map();              // name+size -> time, so the masked copy guard.js re-sends is ignored
  const TABLE = /\.(csv|xlsx)$/i;
  const MAX_BYTES = 5 * 1024 * 1024;

  function popup() {
    try { chrome.runtime.sendMessage({ type: "govshield.openAgent" }, () => { void chrome.runtime.lastError; }); } catch (e) { /* ignore */ }
  }

  function build() {
    host = document.createElement("div");
    host.setAttribute("data-govshield", "agent-launcher");
    host.style.cssText = "all:initial;position:fixed;z-index:2147483644;right:16px;bottom:64px;";
    root = host.attachShadow({ mode: "closed" });
    const style = document.createElement("style");
    style.textContent = `
      .btn { all:initial; display:block; cursor:pointer; padding:8px 14px; border-radius:999px; color:#fff; background:#16488d;
             font:12px/1.4 system-ui,-apple-system,Segoe UI,sans-serif; box-shadow:0 4px 16px rgba(0,0,0,.35); }
      .panel { position:fixed; right:16px; bottom:110px; top:56px; width:min(460px,94vw); display:none; flex-direction:column;
               background:#fff; border-radius:12px; overflow:hidden; box-shadow:0 12px 40px rgba(0,0,0,.45); direction:rtl; }
      .panel.open { display:flex; }
      .bar { display:flex; gap:8px; align-items:center; justify-content:space-between; padding:6px 10px; background:#16488d; color:#fff;
             font:12px system-ui,sans-serif; }
      .bar button { all:initial; cursor:pointer; color:#fff; background:rgba(255,255,255,.18); border-radius:6px; padding:2px 8px; font:12px system-ui,sans-serif; }
      iframe { flex:1; border:0; width:100%; background:#fff; }
      .note { padding:8px 12px; background:#fff6e0; color:#5a4300; font:12px/1.5 system-ui,sans-serif; display:none; }
      .note.show { display:block; }
    `;
    const btn = document.createElement("button");
    btn.className = "btn";
    btn.type = "button";
    btn.textContent = "📊 مساعد الجداول";
    btn.addEventListener("click", toggle);

    panel = document.createElement("div");
    panel.className = "panel";
    const bar = document.createElement("div");
    bar.className = "bar";
    const title = document.createElement("span");
    title.textContent = "GovShield · مساعد الجداول";
    const actions = document.createElement("span");
    const win = document.createElement("button");
    win.type = "button"; win.textContent = "نافذة منفصلة";
    win.addEventListener("click", () => { popup(); close(); });
    const x = document.createElement("button");
    x.type = "button"; x.textContent = "إغلاق"; x.style.marginInlineStart = "6px";
    x.addEventListener("click", close);
    actions.append(win, x);
    bar.append(title, actions);
    note = document.createElement("div");
    note.className = "note";
    note.textContent = "الموقع ده مانع عرض اللوحة هنا. دوس «نافذة منفصلة».";
    panel.append(bar, note);
    root.append(style, btn, panel);
    (document.body || document.documentElement).appendChild(host);
  }

  function open() {
    if (!frame) {
      frame = document.createElement("iframe");
      frame.setAttribute("allow", "");
      frame.src = SRC;
      panel.appendChild(frame);
      timer = setTimeout(() => { if (!ready) note.classList.add("show"); }, 3000);
    }
    panel.classList.add("open");
  }
  function close() { panel.classList.remove("open"); }
  function toggle() { panel.classList.contains("open") ? close() : open(); }

  window.addEventListener("message", (ev) => {
    if (ev.origin !== ORIGIN || !ev.data || ev.data.govshieldAgent !== "ready") return;
    if (frame && ev.source === frame.contentWindow) { ready = true; clearTimeout(timer); note.classList.remove("show"); flush(); }
  });

  // ---- a table attached to the chat: if it holds sensitive data, open the assistant with the original in it.
  // This listens first (before guard.js swaps the file for its masked copy) and only observes: the chat still
  // gets the masked copy exactly as before.
  function toB64(u8) {
    let s = "";
    for (let i = 0; i < u8.length; i += 0x8000) s += String.fromCharCode.apply(null, u8.subarray(i, i + 0x8000));
    return btoa(s);
  }

  function flush() {
    if (!pending || !frame || !ready) return;
    const f = pending;
    pending = null;
    f.arrayBuffer().then((buf) => {
      frame.contentWindow.postMessage({ govshieldFile: { name: f.name, buf }, fromChat: true }, ORIGIN, [buf]);
    }, () => { /* the assistant can still be used by hand */ });
  }

  // The panel no longer opens by itself when a sensitive table is attached: it covered the chat and
  // stopped the send. The table agent stays one click away on its button; the chat itself now answers
  // table questions through chat-code.js.
  const AUTO_OPEN = false;

  async function inspect(f) {
    if (!AUTO_OPEN) return;
    if (!TABLE.test(f.name || "") || f.size === 0 || f.size > MAX_BYTES) return;
    const key = f.name + ":" + f.size, now = Date.now();
    if (seen.has(key) && now - seen.get(key) < 60000) return;
    seen.set(key, now);
    try {
      const buf = new Uint8Array(await f.arrayBuffer());
      chrome.runtime.sendMessage({ type: "govshield.inspectTable", name: f.name, b64: toB64(buf) }, (reply) => {
        if (chrome.runtime.lastError || !reply || reply.error || !reply.result || !reply.result.sensitive) return;
        pending = f;
        if (!panel) { const wait = setInterval(() => { if (panel) { clearInterval(wait); open(); flush(); } }, 200); setTimeout(() => clearInterval(wait), 8000); }
        else { open(); flush(); }
      });
    } catch (e) { /* observing only: never get in the upload's way */ }
  }

  function sniff(list) {
    try { Array.from(list || []).forEach((f) => { inspect(f); }); } catch (e) { /* ignore */ }
  }

  window.addEventListener("change", (e) => {
    const t = e.target;
    if (t instanceof HTMLInputElement && t.type === "file" && t.files && t.files.length) sniff(Array.from(t.files));
  }, true);
  window.addEventListener("drop", (e) => { if (e.dataTransfer && e.dataTransfer.files) sniff(Array.from(e.dataTransfer.files)); }, true);
  window.addEventListener("paste", (e) => { if (e.clipboardData && e.clipboardData.files) sniff(Array.from(e.clipboardData.files)); }, true);

  function start() {
    if (!document.body) { setTimeout(start, 300); return; }
    build();
  }
  start();
})();
