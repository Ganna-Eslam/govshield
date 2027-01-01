// GovShield: when ChatGPT answers a table question with a python code block, run that code on the
// real table on this computer (through the local service) and show the result in place of the code.
// The site only ever saw the masked file; the real numbers appear here, on this screen only.
// If there is no attached table in this session the service says so and the code block stays as it is.
(() => {
  const SETTLE_MS = 1800;         // the reply must stop changing for this long before the code is run
  const MAX_ROWS = 200;
  const done = new WeakSet();
  let timer = null;

  // ChatGPT shows code either in a plain <pre><code> or in an editor (.cm-editor) with a "Python" header
  // and a Run button. Both are handled: this returns { blk, src } for the whole code box, or null.
  function codeOf(node) {
    let src = "";
    if (node.matches("pre")) {
      const code = node.querySelector("code");
      src = code ? (code.textContent || "") : "";
    } else {
      src = (node.querySelector(".cm-content") || node).innerText || "";
    }
    if (!src.trim() || src.length > 40000) { console.log("[GovShield chat-code] code box skipped: length " + src.length); return null; }
    // the language label ("Python") sits in the header of the code box, above the code itself: look at the
    // wrappers around the code that hold little more than the code, never at the reply text around them
    let head = ((node.querySelector("code") && node.querySelector("code").className) || "") + " " + (node.className || "");
    for (let p = node.parentElement, i = 0; p && i < 4; p = p.parentElement, i++) {
      const t = (p.textContent || "").trim();
      if (t.length > src.length + 120) break;
      head += " " + t.slice(0, 40);
    }
    head = head.toLowerCase();
    const looksPython = /\bdf\d?\b|\bresult\s*=|import (pandas|numpy)/.test(src);
    if (!looksPython && !/python|language-py|\bpy\b/.test(head)) {
      console.log("[GovShield chat-code] code box skipped: not python (head=" + head.slice(0, 80).replace(/\s+/g, " ") + ")");
      return null;
    }
    // the box that holds the header and the code: hide it as a whole, never the reply around it
    let blk = node;
    for (let i = 0; i < 3; i++) {
      const p = blk.parentElement;
      if (!p || p.hasAttribute("data-message-author-role") || p.querySelector("[data-govshield-result]")) break;
      if ((p.textContent || "").trim().length > src.length + 80) break;
      blk = p;
    }
    return { blk, src };
  }

  function el(tag, text, css) {
    const e = document.createElement(tag);
    if (text != null) e.textContent = text;
    if (css) e.style.cssText = css;
    return e;
  }

  function card(pre) {
    const box = el("div", null, "border:1px solid #2a7;border-radius:10px;padding:10px 12px;margin:8px 0;" +
      "background:rgba(34,170,119,.08);font-size:14px;overflow:auto;max-width:100%");
    box.setAttribute("data-govshield-result", "1");
    const head = el("div", "GovShield · calculated on your computer", "font-weight:600;margin-bottom:6px");
    const toggle = el("button", "show code", "margin-left:10px;font-size:12px;cursor:pointer;border:1px solid #888;" +
      "border-radius:6px;background:transparent;color:inherit;padding:1px 6px");
    toggle.onclick = () => {
      const hidden = pre.style.display === "none";
      pre.style.display = hidden ? "" : "none";
      toggle.textContent = hidden ? "hide code" : "show code";
    };
    head.appendChild(toggle);
    box.appendChild(head);
    return box;
  }

  // A dashboard comes back as one HTML page. It is drawn in a sandboxed frame that can run nothing and reach
  // nothing: the page is made by code that ran on the real data, so it must not be able to send it anywhere.
  const HTML_PAGE = /^\s*(?:<!doctype html|<html[\s>])/i;
  const PAGE_CSP = "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; "
    + "style-src 'unsafe-inline'; img-src data:; font-src data:; base-uri 'none'; form-action 'none'\">";

  function safePage(html) {
    return /<head[\s>]/i.test(html) ? html.replace(/<head([^>]*)>/i, "<head$1>" + PAGE_CSP) : PAGE_CSP + html;
  }

  function renderPage(body, html) {
    const doc = safePage(html);
    const bar = el("div", null, "display:flex;gap:8px;margin-bottom:6px");
    const open = el("button", "open in a new tab", "font-size:12px;cursor:pointer;border:1px solid #888;border-radius:6px;" +
      "background:transparent;color:inherit;padding:1px 6px");
    open.onclick = () => {
      const url = URL.createObjectURL(new Blob([doc], { type: "text/html" }));
      window.open(url, "_blank", "noopener");
      setTimeout(() => URL.revokeObjectURL(url), 60000);
    };
    bar.appendChild(open);
    const frame = document.createElement("iframe");
    frame.setAttribute("sandbox", "");                 // no scripts, no forms, no same-origin, no navigation
    frame.setAttribute("referrerpolicy", "no-referrer");
    frame.setAttribute("csp", "default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:");
    frame.srcdoc = doc;
    frame.style.cssText = "width:100%;height:70vh;min-height:420px;border:1px solid #888;border-radius:8px;background:#fff;resize:vertical";
    body.appendChild(bar);
    body.appendChild(frame);
  }

  function render(box, res) {
    const body = el("div");
    if (!res || !res.ok) {
      const why = {
        NO_TABLE: "No table is attached in this session, so the code was not run.",
        UNREACHABLE: "The local GovShield service did not answer.",
        FORBIDDEN_IMPORT: "The code uses a library GovShield does not allow, so it was not run.",
        RUNTIME_ERROR: "The code failed when it ran."
      }[res && res.code] || ("The code was not run (" + ((res && res.code) || "error") + ").");
      body.appendChild(el("div", why + (res && res.detail ? " [" + res.detail + "]" : "") + (res && res.line ? " (line " + res.line + ")" : "")));
      box.appendChild(body);
      return;
    }
    const cols = res.columns || [], rows = res.rows || [];
    const single = rows.length === 1 && rows[0].length === 1 ? String(rows[0][0]) : "";
    if (cols.length === 1 && HTML_PAGE.test(single)) {
      renderPage(body, single);
    } else if (cols.length === 1 && cols[0] === "value" && rows.length === 1) {
      body.appendChild(el("div", String(rows[0][0]), "font-size:22px;font-weight:700"));
    } else {
      const t = el("table", null, "border-collapse:collapse;width:max-content;max-width:100%");
      const hr = el("tr");
      cols.forEach((c) => hr.appendChild(el("th", String(c), "border:1px solid #888;padding:3px 8px;text-align:start;background:rgba(128,128,128,.15)")));
      t.appendChild(hr);
      rows.slice(0, MAX_ROWS).forEach((r) => {
        const tr = el("tr");
        r.forEach((v) => tr.appendChild(el("td", v == null ? "" : String(v), "border:1px solid #888;padding:3px 8px")));
        t.appendChild(tr);
      });
      body.appendChild(t);
      if (rows.length > MAX_ROWS || res.truncated) body.appendChild(el("div", "Showing the first " + Math.min(rows.length, MAX_ROWS) + " rows.", "opacity:.7;margin-top:4px"));
    }
    box.appendChild(body);
  }

  // Same rule as the masked words in the chat: by default the person sees what the site saw (the code).
  // Only after the PIN is entered ("show the original") is the code swapped for the real result, and the
  // result is built into the page only then, so nothing real sits in the page while it is locked.
  const items = [];
  let unlocked = false;

  function apply(item, on) {
    if (on && !item.box) {
      item.box = card(item.blk);
      render(item.box, item.res);
      item.blk.style.display = "none";
      item.blk.parentNode.insertBefore(item.box, item.blk.nextSibling);
    } else if (!on && item.box) {
      item.box.remove();
      item.box = null;
      item.blk.style.display = "";
    }
  }

  setInterval(() => {
    if (!items.length) return;
    try {
      chrome.runtime.sendMessage({ type: "govshield.revealState" }, (reply) => {
        if (chrome.runtime.lastError) return;
        unlocked = !!(reply && reply.result && reply.result.unlocked);
        items.forEach((it) => apply(it, unlocked));
      });
    } catch (e) { /* the extension was reloaded: this page needs a refresh */ }
  }, 1500);

  function handle(node) {
    const c = codeOf(node);
    console.log("[GovShield chat-code] handle: " + (c ? "python, " + c.src.length + " chars" : "not python / empty"));
    if (!c) return;
    done.add(node);
    chrome.runtime.sendMessage({ type: "govshield.runCode", code: c.src }, (reply) => {
      if (chrome.runtime.lastError) return;
      const res = reply && reply.result;
      console.log("[GovShield chat-code] reply: " + JSON.stringify(res && { ok: res.ok, code: res.code, rows: res.rows && res.rows.length }));
      if (!res) return;
      if (!res.ok && (res.code === "NO_TABLE" || res.code === "NO_RESULT")) return;   // no table, or code that only looks around (the site's own tool code)   // not a table chat: leave the reply as it is
      const item = { blk: c.blk, res, box: null };
      items.push(item);
      apply(item, unlocked);
    });
  }

  function chain(e) {
    const o = [];
    while (e && o.length < 9) { o.push(e.tagName + "." + String(e.className).slice(0, 40) + (e.getAttribute("data-message-author-role") ? "[" + e.getAttribute("data-message-author-role") + "]" : "")); e = e.parentElement; }
    return o.join(" < ");
  }

  // Is the site still writing the reply? Each site shows it in its own way; a reply that is cut half way
  // must not be run.
  function writing() {
    return !!document.querySelector(
      '[data-testid="stop-button"], [data-is-streaming="true"], button[aria-label*="Stop" i], button[aria-label*="إيقاف"], '
      + '.stop-icon, mat-icon[fonticon="stop"], [data-test-id="stop-button"]');
  }

  function scan() {
    if (writing()) { clearTimeout(timer); timer = setTimeout(scan, SETTLE_MS); return; }   // still writing
    const first = document.querySelector(".cm-content, pre code, pre");
    console.log("[GovShield chat-code] scan: assistant msgs=" + document.querySelectorAll('[data-message-author-role="assistant"]').length
      + ", code box=" + (first ? chain(first) : "none"));
    const sel = "pre, .cm-editor";   // this ChatGPT build puts no author role on messages, so every code box is looked at
    document.querySelectorAll(sel).forEach((node) => {
      if (done.has(node)) return;
      if (node.closest("[data-govshield-result]")) return;
      handle(node);
    });
  }

  new MutationObserver(() => {
    clearTimeout(timer);
    timer = setTimeout(scan, SETTLE_MS);
  }).observe(document.documentElement, { childList: true, subtree: true, characterData: true });
})();
