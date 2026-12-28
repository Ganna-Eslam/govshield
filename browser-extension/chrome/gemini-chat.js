// GovShield for Gemini: masks what you TYPE before it is sent, and (with the PIN) shows the original
// values on your screen in place of the tokens in the chat.
//
// Why the page and not the network: Gemini sends messages over a long-lived channel
// (geminiweb-pa.../v1/processSession) whose batches cannot be rewritten safely. So this script works at
// the message box: Enter / the send button is held, the text is masked by the local GovShield service,
// the masked text is put in the box, and only then is the message sent.
//
// Fail closed: if the service cannot mask the text, NOTHING is sent and the text stays in the box.
// Original values on screen need the PIN (same as ChatGPT); locked is the default and puts tokens back.
//
// Limits (be honest in the docs): only typed text is covered here (files are covered by guard.js);
// if Google changes the page structure this needs an update; the restored values live in the page
// while it is unlocked.
(() => {
  "use strict";
  if (window.__govshieldGemini) return;
  window.__govshieldGemini = true;

  const CONV = "gemini";
  const TOKEN = /\[\[[A-Z][A-Z0-9_]*\]\]/g;
  const PANEL_MS = 12000;
  let bypass = false;          // true only while WE trigger the send
  let busy = false;
  let unlocked = false;
  let mapping = {};
  let lastMapFetch = 0;

  // ------------------------------------------------------------ messaging with the extension
  function ask(msg) {
    return new Promise((resolve, reject) => {
      try {
        chrome.runtime.sendMessage(msg, (reply) => {
          const err = chrome.runtime.lastError;
          if (err) return reject(new Error(err.message));
          if (!reply || reply.error || !reply.result) return reject(new Error((reply && reply.error) || "no answer"));
          resolve(reply.result);
        });
      } catch (e) { reject(e); }
    });
  }

  // ------------------------------------------------------------ small UI
  function panel(text, color) {
    try {
      let b = document.querySelector('[data-govshield="gemini-panels"]');
      if (!b) {
        b = document.createElement("div");
        b.setAttribute("data-govshield", "gemini-panels");
        b.style.cssText = "position:fixed;z-index:2147483646;left:16px;bottom:16px;display:flex;flex-direction:column-reverse;gap:8px;max-width:min(460px,92vw)";
        (document.body || document.documentElement).appendChild(b);
      }
      while (b.children.length >= 3) b.removeChild(b.children[0]);
      const el = document.createElement("div");
      el.setAttribute("dir", "rtl");
      el.style.cssText = "padding:10px 14px;border-radius:10px;color:#fff;background:" + color
        + ";font:13px/1.5 system-ui,-apple-system,Segoe UI,sans-serif;box-shadow:0 6px 24px rgba(0,0,0,.35)";
      el.textContent = text;
      const x = document.createElement("button");
      x.type = "button";
      x.textContent = "إغلاق";
      x.style.cssText = "margin-inline-start:10px;background:rgba(255,255,255,.15);color:#fff;border:0;border-radius:6px;padding:2px 8px;cursor:pointer;font:inherit";
      const close = () => { if (el.parentNode) el.parentNode.removeChild(el); };
      x.addEventListener("click", close);
      el.appendChild(x);
      b.appendChild(el);
      setTimeout(close, PANEL_MS);
    } catch (e) { /* best effort */ }
  }

  // ------------------------------------------------------------ the message box
  function editorOf(node) {
    const el = node && node.nodeType === 1 ? node : node && node.parentElement;
    return el && el.closest ? el.closest('rich-textarea [contenteditable="true"], rich-textarea .ql-editor') : null;
  }

  function currentEditor() {
    return document.querySelector('rich-textarea [contenteditable="true"], rich-textarea .ql-editor');
  }

  function readText(ed) {
    return (ed.innerText || ed.textContent || "").replace(/\u00a0/g, " ").replace(/\n{3,}/g, "\n\n").replace(/\s+$/g, "");
  }

  function setText(ed, text) {
    ed.focus();
    const sel = window.getSelection();
    sel.selectAllChildren(ed);
    document.execCommand("delete");
    const lines = text.split("\n");
    lines.forEach((ln, i) => {
      if (i) document.execCommand("insertLineBreak");
      if (ln) document.execCommand("insertText", false, ln);
    });
  }

  function sendButton() {
    const cands = [...document.querySelectorAll("button")].filter((b) => {
      const al = (b.getAttribute("aria-label") || "") + " " + (b.className || "") + " " + (b.getAttribute("mattooltip") || "");
      return /send|إرسال|submit/i.test(al) && !/mic|voice|attach|upload|stop|cancel/i.test(al);
    });
    return cands.find((b) => !b.disabled && b.getAttribute("aria-disabled") !== "true") || null;
  }

  async function waitFor(fn, ms) {
    const end = Date.now() + ms;
    while (Date.now() < end) { const v = fn(); if (v) return v; await new Promise((r) => setTimeout(r, 40)); }
    return null;
  }

  async function maskAndSend(ed) {
    if (busy) return;
    busy = true;
    try {
      const text = readText(ed);
      if (!text.trim()) return;
      let res;
      try {
        res = await ask({ type: "govshield.mask", texts: [text], conversationId: CONV });
      } catch (e) {
        panel("GovShield منع الإرسال: " + (e && e.message ? e.message : e) + " — الرسالة لسه في الصندوق ومتبعتتش.", "#7f1d1d");
        return;
      }
      if (!res || res.status !== "protected" || !Array.isArray(res.safe_texts) || res.safe_texts.length !== 1
          || typeof res.safe_texts[0] !== "string" || !res.safe_texts[0].trim()) {
        panel("GovShield منع الإرسال: الخدمة ما رجّعتش نص محجوب. الرسالة لسه في الصندوق.", "#7f1d1d");
        return;
      }
      if (res.mapping && typeof res.mapping === "object") { mapping = Object.assign({}, mapping, res.mapping); }
      const safe = res.safe_texts[0];
      if (safe !== text) setText(ed, safe);
      const btn = await waitFor(sendButton, 1500);
      if (!btn) {
        panel("GovShield حجب الرسالة بس زرار الإرسال ما ظهرش. دوس إرسال بنفسك (النص اللي في الصندوق محجوب).", "#92400e");
        return;
      }
      if (safe !== text) {
        const n = Number(res.detections_count) || 0;
        panel("GovShield: اتحجب " + (n || "بعض") + " عنصر حساس قبل الإرسال.", "#064e3b");
      }
      bypass = true;
      try { btn.click(); } finally { setTimeout(() => { bypass = false; }, 0); }
    } finally {
      busy = false;
    }
  }

  // Capture phase: runs before the page's own handlers.
  document.addEventListener("keydown", (ev) => {
    if (bypass || ev.key !== "Enter" || ev.shiftKey || ev.isComposing) return;
    const ed = editorOf(ev.target);
    if (!ed) return;
    if (!readText(ed).trim()) return;
    ev.preventDefault();
    ev.stopImmediatePropagation();
    maskAndSend(ed);
  }, true);

  function onSendClick(ev) {
    if (bypass) return;
    const b = ev.target && ev.target.closest ? ev.target.closest("button") : null;
    if (!b) return;
    const al = (b.getAttribute("aria-label") || "") + " " + (b.className || "") + " " + (b.getAttribute("mattooltip") || "");
    if (!/send|إرسال|submit/i.test(al) || /mic|voice|attach|upload|stop|cancel/i.test(al)) return;
    const ed = currentEditor();
    if (!ed || !readText(ed).trim()) return;
    ev.preventDefault();
    ev.stopImmediatePropagation();
    maskAndSend(ed);
  }
  document.addEventListener("click", onSendClick, true);
  document.addEventListener("pointerup", (ev) => { /* some builds send on pointerup: swallow the same way */
    if (bypass) return;
    const b = ev.target && ev.target.closest ? ev.target.closest("button") : null;
    if (!b) return;
    const al = (b.getAttribute("aria-label") || "") + " " + (b.className || "");
    if (/send|إرسال/i.test(al) && !/mic|voice|attach|upload|stop|cancel/i.test(al)) {
      const ed = currentEditor();
      if (ed && readText(ed).trim()) { ev.preventDefault(); ev.stopImmediatePropagation(); }
    }
  }, true);

  // ------------------------------------------------------------ original values on screen (PIN)
  const originals = new Map();          // text node -> text with tokens

  function skip(node) {
    const el = node.parentElement;
    if (!el) return true;
    if (el.closest("rich-textarea, [data-govshield], script, style, textarea, input")) return true;
    return false;
  }

  function showOriginal(node) {
    if (skip(node)) return;
    const t = node.nodeValue;
    if (!t || t.indexOf("[[") < 0) return;
    const out = t.replace(TOKEN, (m) => (Object.prototype.hasOwnProperty.call(mapping, m) ? mapping[m] : m));
    if (out !== t) { originals.set(node, t); node.nodeValue = out; }
  }

  function sweep(root) {
    const w = document.createTreeWalker(root || document.body, NodeFilter.SHOW_TEXT);
    const nodes = [];
    for (let n = w.nextNode(); n; n = w.nextNode()) nodes.push(n);
    nodes.forEach(showOriginal);
  }

  function revertAll() {
    for (const [node, t] of originals) { if (node.isConnected) node.nodeValue = t; }
    originals.clear();
  }

  async function refreshMap() {
    if (Date.now() - lastMapFetch < 3000) return;
    lastMapFetch = Date.now();
    try {
      // typed text is stored under CONV, files (guard.js) under "guard-<host>"
      for (const id of [CONV, "guard-" + location.hostname]) {
        try {
          const r = await ask({ type: "govshield.map", conversationId: id });
          if (r && r.mapping && typeof r.mapping === "object") mapping = Object.assign({}, mapping, r.mapping);
        } catch (e) { /* try the next one */ }
      }
    } catch (e) { /* keep what we have */ }
  }

  let dirty = false;
  const observer = new MutationObserver(() => {
    if (!unlocked || dirty) return;
    dirty = true;
    setTimeout(async () => {
      dirty = false;
      if (!unlocked) return;
      if (/\[\[[A-Z]/.test(document.body.innerText || "")) await refreshMap();
      sweep();
    }, 200);
  });

  async function refreshState() {
    let on = false;
    try { const r = await ask({ type: "govshield.revealState" }); on = !!(r && r.unlocked); } catch (e) { on = false; }
    if (on && !unlocked) { unlocked = true; await refreshMap(); sweep(); }
    if (!on && unlocked) { unlocked = false; revertAll(); }
    paintPill();
  }

  // ------------------------------------------------------------ the pill
  let pill = null;
  function paintPill() {
    if (!pill) return;
    pill.textContent = unlocked ? "👁 البيانات الأصلية ظاهرة على شاشتك (Gemini ما شافهاش) · اضغط للقفل"
                                : "🔒 بتشوف زي ما Gemini شايف · إظهار الأصل بالـPIN";
    pill.style.background = unlocked ? "#92400e" : "#064e3b";
  }

  function makePill() {
    if (pill || !document.body) return !!pill;
    pill = document.createElement("button");
    pill.type = "button";
    pill.setAttribute("data-govshield", "reveal-gemini");
    pill.setAttribute("dir", "rtl");
    pill.style.cssText = "position:fixed;z-index:2147483645;right:16px;bottom:16px;max-width:min(380px,70vw);padding:8px 12px;border:0;border-radius:999px;cursor:pointer;color:#fff;font:12px/1.4 system-ui,-apple-system,Segoe UI,sans-serif;box-shadow:0 4px 16px rgba(0,0,0,.35)";
    pill.addEventListener("click", async () => {
      try {
        if (unlocked) { await ask({ type: "govshield.lock" }); await refreshState(); return; }
        await ask({ type: "govshield.openUnlock" });
        let n = 0;
        const t = setInterval(() => { if (++n > 80 || unlocked) clearInterval(t); else refreshState(); }, 1500);
      } catch (e) { /* stays locked */ }
    });
    document.body.appendChild(pill);
    paintPill();
    return true;
  }

  function start() {
    if (!makePill()) { setTimeout(start, 300); return; }
    observer.observe(document.body, { childList: true, subtree: true, characterData: true });
    refreshState();
    setInterval(refreshState, 10000);
  }
  start();
})();
