// GovShield upload guard. Runs on AI sites other than ChatGPT (see manifest.json), in the extension's
// own (isolated) world, and does one thing: a file the person picks, drops or pastes is masked by the
// local GovShield service BEFORE the site can read it. The site only ever receives the masked copy.
//
// It does not touch typed text, and it does not restore anything in the replies of these sites.
// Fail closed: if a file cannot be masked it is removed and nothing is uploaded.
(() => {
  "use strict";
  const MAX_BYTES = 25 * 1024 * 1024;  // same limit as the bridge and the service
  const PANEL_MS = 45000;
  const passing = new WeakSet();       // events and inputs that are our own re-dispatch

  // ---------------------------------------------------------------- small UI (text only, no innerHTML)
  function box() {
    let b = document.querySelector('[data-govshield="reports"]');
    if (!b) {
      b = document.createElement("div");
      b.setAttribute("data-govshield", "reports");
      b.style.cssText = "position:fixed;z-index:2147483646;left:16px;bottom:16px;display:flex;"
        + "flex-direction:column-reverse;gap:8px;max-width:min(460px,92vw)";
      (document.body || document.documentElement).appendChild(b);
    }
    return b;
  }

  function panel(text, color, preview) {
    try {
      const b = box();
      while (b.children.length >= 4) b.removeChild(b.children[0]);
      const el = document.createElement("div");
      el.setAttribute("data-govshield", "report");
      el.setAttribute("dir", "rtl");
      el.style.cssText = "padding:10px 14px;border-radius:10px;color:#fff;background:" + color
        + ";font:13px/1.5 system-ui,-apple-system,Segoe UI,sans-serif;box-shadow:0 6px 24px rgba(0,0,0,.35)";
      const head = document.createElement("div");
      head.textContent = text;
      el.appendChild(head);
      const row = document.createElement("div");
      row.style.cssText = "margin-top:6px;display:flex;gap:8px";
      const btn = (label) => {
        const x = document.createElement("button");
        x.type = "button";
        x.textContent = label;
        x.style.cssText = "background:rgba(255,255,255,.15);color:#fff;border:0;border-radius:6px;padding:3px 10px;cursor:pointer;font:inherit";
        return x;
      };
      let timer = null;
      const close = () => { if (timer) clearTimeout(timer); if (el.parentNode) el.parentNode.removeChild(el); };
      el.appendChild(row);
      if (preview) {
        const pre = document.createElement("pre");
        pre.style.cssText = "display:none;margin:8px 0 0;max-height:220px;overflow:auto;white-space:pre-wrap;word-break:break-word;"
          + "background:rgba(0,0,0,.35);border-radius:6px;padding:8px;font:12px/1.5 ui-monospace,Consolas,monospace;direction:ltr;text-align:left";
        pre.textContent = preview.slice(0, 4000);
        const see = btn("شوف اللي اتبعت");
        see.addEventListener("click", () => {
          pre.style.display = pre.style.display === "none" ? "block" : "none";
          if (timer) { clearTimeout(timer); timer = null; }
        });
        row.appendChild(see);
        el.appendChild(pre);
      }
      const x = btn("إغلاق");
      x.addEventListener("click", close);
      row.appendChild(x);
      b.appendChild(el);
      timer = setTimeout(close, PANEL_MS);
    } catch (e) { /* the panel is best effort; the masking is not */ }
  }

  function blocked(why) {
    panel("GovShield منع رفع الملف: " + why + " ما اتبعتش حاجة.", "#7f1d1d", "");
    console.error("[GovShield guard] upload blocked:", why);
  }

  // ---------------------------------------------------------------- masking through the extension
  function toB64(u8) {
    let s = "";
    for (let i = 0; i < u8.length; i += 0x8000) s += String.fromCharCode.apply(null, u8.subarray(i, i + 0x8000));
    return btoa(s);
  }

  function fromB64(b64) {
    const bin = atob(b64);
    const out = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
  }

  function ask(msg) {
    return new Promise((resolve, reject) => {
      try {
        chrome.runtime.sendMessage(msg, (reply) => {
          const err = chrome.runtime.lastError;
          if (err) return reject(new Error(err.message));
          if (!reply || reply.error || !reply.result) return reject(new Error((reply && reply.error) || "no answer"));
          resolve(reply.result);
        });
      } catch (e) {
        reject(e);
      }
    });
  }

  async function protect(file) {
    if (file.size === 0) throw new Error("الملف فاضي.");
    if (file.size > MAX_BYTES) throw new Error("الملف أكبر من 25 MB (" + file.size + " bytes).");
    const buf = new Uint8Array(await file.arrayBuffer());
    const res = await ask({
      type: "govshield.maskFile",
      name: file.name || "",
      mime: file.type || "",
      site: location.hostname,
      b64: toB64(buf),
      conversationId: "guard-" + location.hostname
    });
    if (res.status !== "protected" || typeof res.b64 !== "string" || !res.b64) throw new Error("الخدمة المحلية رفضت الملف.");
    const bytes = fromB64(res.b64);
    return {
      file: new File([bytes], res.file_name || file.name, { type: res.mime_type || file.type, lastModified: file.lastModified }),
      detections: res.detections_count || 0,
      tokens: Array.isArray(res.file_tokens) ? res.file_tokens : [],
      kind: res.kind || "",
      bytes
    };
  }

  // A file is held until the local service has masked it, which can take a while for a big table. Show that something
  // is happening (and for how long), so it does not look as if nothing was attached.
  function working(count) {
    let el = null;
    let timer = null;
    const t0 = Date.now();
    try {
      el = document.createElement("div");
      el.setAttribute("data-govshield", "working");
      el.setAttribute("dir", "rtl");
      el.style.cssText = "padding:10px 14px;border-radius:10px;color:#fff;background:#1e3a8a"
        + ";font:13px/1.5 system-ui,-apple-system,Segoe UI,sans-serif;box-shadow:0 6px 24px rgba(0,0,0,.35)";
      const tick = () => { el.textContent = "GovShield بيحجب " + (count > 1 ? "الملفات" : "الملف")
        + " على جهازك… " + Math.round((Date.now() - t0) / 1000) + " ث (الملفات الكبيرة ممكن تاخد دقايق، الملف هيظهر في الشات بعد ما يخلص)"; };
      tick();
      timer = setInterval(tick, 1000);
      box().appendChild(el);
    } catch (e) { /* best effort */ }
    return () => { if (timer) clearInterval(timer); if (el && el.parentNode) el.parentNode.removeChild(el); };
  }

  async function protectAll(files) {
    const out = [];
    const done = working(files.length);
    try {
      for (const f of files) out.push(await protect(f));
    } finally {
      done();
    }
    return out;
  }

  function preview(r) {
    if (r.kind === "image") return "الصورة اتغطّت فيها المناطق الحساسة قبل الرفع. افتحها في الموقع وتأكد بعينك.";
    try {
      return "محتوى الملف زي ما اتبعت:\n\n" + new TextDecoder("utf-8", { fatal: true }).decode(r.bytes.subarray(0, 8000));
    } catch (e) {
      return "";
    }
  }

  function report(results) {
    const total = results.reduce((n, r) => n + Math.max(r.tokens.length, r.detections), 0);
    const counts = {};
    for (const r of results) {
      for (const t of r.tokens) {
        const type = String(t).replace(/^\[\[|\]\]$/g, "").replace(/_[0-9a-fA-F]{1,16}$/, "");
        counts[type] = (counts[type] || 0) + 1;
      }
    }
    const parts = Object.keys(counts).map((k) => k + " ×" + counts[k]);
    panel("GovShield (ملف): " + (total ? "اتحجب " + total + " عنصر حساس قبل الرفع" + (parts.length ? " (" + parts.join("، ") + ")" : "")
                                       : "مفيش بيانات حساسة اتلاقت في الملف"),
      total ? "#064e3b" : "#374151", results.length === 1 ? preview(results[0]) : "");
  }

  // ---------------------------------------------------------------- the three ways a file arrives
  function stopOriginal(e) {
    e.stopImmediatePropagation();   // the site's own handlers never see the original
  }

  // 1) <input type=file>: swap the chosen files for the masked ones, then let the site see a change.
  function onInputEvent(e) {
    const t = e.target;
    if (!(t instanceof HTMLInputElement) || t.type !== "file" || passing.has(e)) return;
    if (e.type === "input") { stopOriginal(e); return; }              // the change event drives everything
    if (!t.files || !t.files.length) return;
    stopOriginal(e);
    const files = Array.from(t.files);
    protectAll(files).then((results) => {
      const dt = new DataTransfer();
      results.forEach((r) => dt.items.add(r.file));
      t.files = dt.files;
      report(results);
      for (const type of ["input", "change"]) {
        const ev = new Event(type, { bubbles: true });
        passing.add(ev);
        t.dispatchEvent(ev);
      }
    }, (err) => {
      try { t.value = ""; } catch (x) { /* ignore */ }
      blocked((err && err.message) || String(err));
    });
  }

  // 2) drag and drop
  function onDrop(e) {
    if (passing.has(e)) return;
    const dt = e.dataTransfer;
    if (!dt || !dt.files || !dt.files.length) return;
    e.preventDefault();
    stopOriginal(e);
    const target = e.target;
    const init = { bubbles: true, cancelable: true, clientX: e.clientX, clientY: e.clientY };
    protectAll(Array.from(dt.files)).then((results) => {
      const out = new DataTransfer();
      results.forEach((r) => out.items.add(r.file));
      report(results);
      const ev = new DragEvent("drop", Object.assign({ dataTransfer: out }, init));
      passing.add(ev);
      target.dispatchEvent(ev);
    }, (err) => blocked((err && err.message) || String(err)));
  }

  // 3) paste (a screenshot or a copied file)
  function onPaste(e) {
    if (passing.has(e)) return;
    const cd = e.clipboardData;
    if (!cd || !cd.files || !cd.files.length) return;
    e.preventDefault();
    stopOriginal(e);
    const target = e.target;
    protectAll(Array.from(cd.files)).then((results) => {
      const out = new DataTransfer();
      results.forEach((r) => out.items.add(r.file));
      for (const t of cd.types) if (t === "text/plain") out.setData("text/plain", cd.getData("text/plain"));
      report(results);
      const ev = new ClipboardEvent("paste", { bubbles: true, cancelable: true, clipboardData: out });
      passing.add(ev);
      target.dispatchEvent(ev);
    }, (err) => blocked((err && err.message) || String(err)));
  }

  window.addEventListener("change", onInputEvent, true);
  window.addEventListener("input", onInputEvent, true);
  window.addEventListener("drop", onDrop, true);
  window.addEventListener("paste", onPaste, true);
  console.log("[GovShield guard] upload guard active on " + location.hostname);
})();
