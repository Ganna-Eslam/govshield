// GovShield spike v5.1. Same interception and the same restore engine as v4.2, but the
// masking is real: the outgoing text goes to the local GovShield service, comes back
// masked with a token map, and the streamed reply is rewritten with that map.
//
// v5.5 masks uploaded files: the raw bytes of an upload (XHR PUT to
// <bucket>.oaiusercontent.com/files/<uuid>/raw) go to the local service before
// they leave the browser, come back masked, and the sizes in claim_and_finish and
// in the chat request are corrected to match. Any failure aborts the upload.
//
// v5.1 adds the read path that renders after the stream: the page fetches the stored
// conversation back over GET /backend-api/conversations/<id> (and the conversation list)
// and renders the reply from that JSON, where the server kept the tokens. Those responses
// are rewritten too, with a map accumulated across requests and page reloads.
//
// Modes (the MODE constant below):
//   "service"  real masking through the local service. Needs bridge.js + background.js
//              + the local service running (see the README section).
//   "test"     the v4.2 self-test hook: PINEAPPLE -> [[PERSON_TEST]] and back, no service.
//              Nothing leaves the browser differently from v4.2.
//
// Fail closed: if the service is unreachable, slow, or refuses, the request is NOT sent
// with the original text, the promise rejects, and a red banner appears in the page.
//
// Unchanged from v4.2: the request interception, the restore engine (createRestoreState /
// createSseRestorer), the places the reply is rewritten (message/content/parts/N,
// message/metadata/model_dil_v2/constants, fallbackMarkdown, and the input_message echo),
// the upload test hook, and the XHR/WebSocket logging.
//
// Use a separate Chrome profile, a test account and fake text only.
(() => {
  const TAG = "[GovShield spike]";
  const VERSION = "v5.17";
  const MODE = "service"; // "service" | "test"
  const DEBUG = true; // temporary: per-rewrite path + length logging, and GET logging on conversation reads
  // How long one relayed call may wait. A text send or a map read is a local, fast
  // call. A file goes through OCR: a card measured 4.7 s on a fast machine and can
  // be several times that on a slow one, so it gets a generous limit. The service
  // worker stops its own file call at 140 s (background.js), so this sits above
  // that and only fires when the extension itself has stopped answering.
  const SEND_TIMEOUT_MS = 95000;   // one text send, or one map read (must be longer than the extension's own 90 s)
  const FILE_TIMEOUT_MS = 620000;  // one file through the service, OCR included
  const origFetch = window.fetch;
  const CONV_PATH = "/backend-api/f/conversation";
  const CONV_LIST_PATH = "/backend-api/conversations";
  const CONV_DETAIL_RE = /^\/backend-api\/conversations\/([A-Za-z0-9_-]+)$/;
  // Two token shapes. The loose one finds anything that could be a token, and the
  // map decides whether it is replaced, so a change to the token format in
  // masking/mask.py does not silently stop the rewriting. The strict one matches
  // what mask.py mints today, [[TYPE_XXXX]] with four uppercase hex digits, and is
  // used only to count tokens that have no original left to put back.
  const tokenRe = () => /\[\[[A-Z][A-Z0-9_]{0,40}\]\]/g;
  const escapedTokenRe = () => /\[\[[A-Z](?:[A-Z0-9]|\\{0,2}_){0,40}\]\]/g;
  const strictTokenRe = () => /\[\[[A-Z][A-Z0-9_]{0,30}_[0-9A-F]{2,16}\]\]/g;
  const CLAIM_SUFFIX = "/claim_and_finish";
  const UPLOAD_HOST_SUFFIX = ".oaiusercontent.com";
  // The raw bytes of an upload go out in exactly one request: an XHR PUT to
  // <bucket>.oaiusercontent.com/files/<uuid>/raw (proven from the 6 Dec capture).
  const UPLOAD_PATH_RE = /\/files\/([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})\/raw$/;
  // The local service caps the file itself; this cap is only about how much can
  // travel base64 through the bridge without a visible stall.
  const MAX_UPLOAD_BYTES = 25 * 1024 * 1024;
  const TRIGGER = "PINEAPPLE";
  const REPLACEMENT = "[[PERSON_TEST]]";
  const BLOCK_WORD = "BLOCKME";
  // Chrome's exact message when the page outlived an extension reload. Every send from
  // this page will fail until it is reloaded, so it gets its own wording and a banner
  // that stays until she dismisses it.
  const STALE_TEXT = "the GovShield extension was reloaded while this page stayed open, so masking is off on this page. Reload the page (F5) and send again.";
  const NOISY = ["/ces/", "/bazaar/", "/amphora/", "/sentinel/", "/wham/", "implicit_message_feedback",
    "conversation/prepare", "conversation/init"];
  const NOISY_HOSTS = ["ab.chatgpt.com", "bzr.openai.com"];
  let sizeFix = null; // test mode only: { from, to } for the PINEAPPLE upload hook
  const uploadFixes = new Map(); // upload id (hex) -> { from, to, name } for every masked upload
  const padTargets = [];   // text uploads: the size declared to the server, waiting for the PUT
  const uploadTokens = new Map(); // test mode only: token -> original text
  let fileTransport = null; // self-test override: setFileTransport(payload => Promise<serviceJson>)
  let lastBlock = ""; // last reason a send was stopped, for the self-test page and debugging
  let extensionStale = false; // true once this page has outlived an extension reload

  function note() {
    try { console.log.apply(console, [TAG].concat(Array.prototype.slice.call(arguments))); } catch (e) { /* never break the page */ }
  }

  function shape(v, depth = 0) {
    if (v === null) return "null";
    if (Array.isArray(v)) {
      if (depth > 6) return "array";
      return { ["array(" + v.length + ")"]: v.slice(0, 3).map((x) => shape(x, depth + 1)) };
    }
    if (typeof v === "object") {
      if (depth > 6) return "object";
      const out = {};
      for (const k of Object.keys(v)) out[k] = shape(v[k], depth + 1);
      return out;
    }
    if (typeof v === "string") return "string(" + v.length + ")";
    return typeof v;
  }

  function describeBody(body) {
    if (body == null) return "none";
    if (typeof body === "string") {
      try { return { json: shape(JSON.parse(body)) }; } catch (e) { return "string(" + body.length + ") not-json"; }
    }
    if (body instanceof FormData) {
      const parts = [];
      for (const [k, v] of body.entries()) {
        parts.push(typeof v === "string" ? k + ": string(" + v.length + ")" : k + ": file(" + (v.type || "?") + ", " + v.size + " bytes)");
      }
      return { formData: parts };
    }
    if (body instanceof Blob) return "blob(" + (body.type || "?") + ", " + body.size + " bytes)";
    if (body instanceof ArrayBuffer || ArrayBuffer.isView(body)) return "binary(" + body.byteLength + " bytes)";
    if (body instanceof URLSearchParams) return "urlencoded(keys: " + [...body.keys()].join(",") + ")";
    if (typeof ReadableStream !== "undefined" && body instanceof ReadableStream) return "stream";
    return typeof body;
  }

  function isNoisy(u) {
    return NOISY_HOSTS.includes(u.host) || NOISY.some((p) => u.pathname.includes(p));
  }

  function log(kind, method, url, desc) {
    try {
      const u = new URL(url, location.href);
      if (isNoisy(u)) return;
      console.log(TAG, kind, method, u.host + u.pathname, JSON.stringify(desc));
    } catch (e) { /* never break the page */ }
  }

  // ---------------------------------------------------------------------------
  // Restore engine. Unchanged from v4.2: everything below up to the "end restore
  // engine" marker is the shared code that probe-main.js and selftest.html drive.
  // ---------------------------------------------------------------------------

  // Turn a Map or a plain object of { token -> original } into entries, longest
  // token first so a token that is a prefix of another one cannot win by accident.
  function normaliseMapping(mapping) {
    const entries = [];
    if (mapping instanceof Map) {
      for (const [k, v] of mapping) entries.push([String(k), String(v)]);
    } else if (mapping && typeof mapping === "object") {
      for (const k of Object.keys(mapping)) entries.push([String(k), String(mapping[k])]);
    }
    // ChatGPT may echo a file token without its surrounding [[...]] markers.
    // Only add the bare spelling when the exact canonical token is in this
    // request's local map, so arbitrary PERSON_... text is never guessed.
    for (const [token, original] of entries.slice()) {
      const bare = /^\[\[([A-Z][A-Z0-9_]{0,40})\]\]$/.exec(token);
      if (bare && !entries.some((entry) => entry[0] === bare[1])) {
        entries.push([bare[1], original]);
      }
    }
    const usable = entries.filter((e) => e[0].length > 0);
    usable.sort((a, b) => b[0].length - a[0].length);
    return usable;
  }

  // Per-request restore state. Nothing here is shared between requests: the token
  // map is copied per request, and the held tails and the client model are keyed
  // by patch path inside this object only.
  function createRestoreState(mapping, hooks) {
    const on = hooks || {};
    const entries = normaliseMapping(mapping);
    const tokens = entries.map((e) => e[0]);
    const originals = new Map(entries);
    const pending = new Map(); // patch path -> tail held back from the previous delta
    const told = new Map();    // patch path -> text the page has been told it holds
    let replaced = 0;
    let changes = [];          // per event: { path, before, after } lengths, for DEBUG

    // Markdown/LaTeX replies may escape the underscore ([[SALARY\_01]]). Undo that,
    // but only for a token this map actually knows.
    function unescapeTokens(s) {
      return s.replace(escapedTokenRe(), (m) => {
        const key = m.replace(/\\/g, "");
        return originals.has(key) ? key : m;
      });
    }

    function hasToken(s) {
      s = unescapeTokens(s);
      for (const t of tokens) if (s.indexOf(t) !== -1) return true;
      return false;
    }

    // Whole-string replacement, for a value that carries no streamed text.
    function restoreAll(s) {
      let out = unescapeTokens(s);
      for (const t of tokens) {
        if (out.indexOf(t) === -1) continue;
        const pieces = out.split(t); // split/join, not regex, so $& and \1 in the original are literal
        replaced += pieces.length - 1;
        out = pieces.join(originals.get(t));
      }
      return out;
    }

    // Replace every complete token in `s`, and hold back a trailing partial token
    // so a token split across two events can still be matched by the next one.
    function replaceAndHold(path, s) {
      s = unescapeTokens(s);
      const out = [];
      let i = 0;
      while (i < s.length) {
        let hit = "";
        for (const t of tokens) {
          if (s.startsWith(t, i)) { hit = t; break; }
        }
        if (hit) {
          out.push(originals.get(hit));
          replaced++;
          i += hit.length;
          continue;
        }
        const tail = s.slice(i);
        let partial = false;
        const bareTail = tail.replace(/\\/g, "");
        for (const t of tokens) {
          if (tail[0] !== "\\" && bareTail.length < t.length && t.startsWith(bareTail)) { partial = true; break; }
        }
        if (partial) {
          pending.set(path, tail);
          return out.join("");
        }
        out.push(tail[0]);
        i++;
      }
      return out.join("");
    }

    // Streamed text: `o:"append"` adds to what the path already holds, so the held
    // tail always belongs in front of the new value.
    function appendPart(path, value) {
      const carry = pending.get(path) || "";
      pending.delete(path);
      return replaceAndHold(path, carry + value);
    }

    // A value that states the path's content instead of adding to it: a message
    // object delta (the page merges the message in) or an add/replace op.
    // Normally that supersedes a held tail. The exception is a value that only
    // completes a token the previous event started: it carries no complete token
    // of its own, so the two are joined.
    function setPart(path, value) {
      const carry = pending.get(path) || "";
      pending.delete(path);
      let s = value;
      if (carry && !hasToken(value) && hasToken(carry + value)) s = carry + value;
      return replaceAndHold(path, s);
    }

    function record(path, before, after) {
      if (!DEBUG) return;
      changes.push({ path, before: before.length, after: after.length });
    }

    // Apply one patch: an object with a string `p` and a `v`.
    function applyPatch(node) {
      const path = node.p;
      const value = node.v;

      // Sparse form: {"p":".../constants","o":"append","v":{"0":"text"}} - one
      // string per index, each stating that slot.
      if (value && typeof value === "object" && !Array.isArray(value)) {
        let n = 0;
        for (const key of Object.keys(value)) {
          if (!/^\d+$/.test(key)) continue;
          if (typeof value[key] !== "string") continue;
          const slot = path + "/" + key;
          const before = value[key];
          const after = setPart(slot, before);
          if (after !== before) {
            value[key] = after;
            record(slot, before, after);
            n++;
          }
        }
        return n;
      }

      if (typeof value !== "string") return 0;

      const appended = node.o === "append";
      let emitted = appended ? appendPart(path, value) : setPart(path, value);

      // Client model: keep what the page has been told it holds. If a token would
      // survive in that text it cannot be unsent, so state the corrected whole
      // value instead of adding to it.
      const previous = told.get(path) || "";
      const seen = appended ? previous + emitted : emitted;
      if (hasToken(seen)) {
        const fixed = restoreAll(seen);
        told.set(path, fixed);
        if (DEBUG) note("DEBUG restore: " + path + " corrected with replace " + seen.length + " -> " + fixed.length + " chars");
        node.o = "replace";
        node.v = fixed;
        record(path, value, fixed);
        return 1;
      }
      told.set(path, seen);
      if (emitted === value) return 0;
      node.v = emitted;
      record(path, value, emitted);
      return 1;
    }

    // Rewrite the text a message object carries: its content parts, and the GenUI
    // fields the page renders the reply from (model_dil_v2 constants and
    // fallbackMarkdown). `msgPath` is the path of the message itself, so every key
    // lands on the same path the append patches use.
    function rewriteMessage(msg, msgPath) {
      if (!msg || typeof msg !== "object") return 0;
      let n = 0;

      const content = msg.content;
      const parts = content && Array.isArray(content.parts) ? content.parts : null;
      if (parts) {
        for (let i = 0; i < parts.length; i++) {
          if (typeof parts[i] !== "string") continue;
          const path = msgPath + "/content/parts/" + i;
          const before = parts[i];
          const after = setPart(path, before);
          if (after !== before) {
            parts[i] = after;
            record(path, before, after);
            n++;
          }
        }
      }

      const meta = msg.metadata;
      const dil = meta && typeof meta.model_dil_v2 === "object" ? meta.model_dil_v2 : null;
      if (dil) {
        const bagPath = msgPath + "/metadata/model_dil_v2/constants";
        const bag = dil.constants;
        if (Array.isArray(bag)) {
          for (let i = 0; i < bag.length; i++) {
            if (typeof bag[i] !== "string") continue;
            const path = bagPath + "/" + i;
            const before = bag[i];
            const after = setPart(path, before);
            if (after !== before) {
              bag[i] = after;
              record(path, before, after);
              n++;
            }
          }
        } else if (bag && typeof bag === "object") {
          for (const key of Object.keys(bag)) {
            if (typeof bag[key] !== "string") continue;
            const path = bagPath + "/" + key;
            const before = bag[key];
            const after = setPart(path, before);
            if (after !== before) {
              bag[key] = after;
              record(path, before, after);
              n++;
            }
          }
        }
        if (typeof dil.fallbackMarkdown === "string") {
          const path = msgPath + "/metadata/model_dil_v2/fallbackMarkdown";
          const before = dil.fallbackMarkdown;
          const after = setPart(path, before);
          if (after !== before) {
            dil.fallbackMarkdown = after;
            record(path, before, after);
            n++;
          }
        }
      }

      return n;
    }

    // Walk one decoded event payload. `prefix` is the path of the object being
    // walked, used only when a message object arrives without its own `p`.
    function walk(node, prefix) {
      if (Array.isArray(node)) {
        let n = 0;
        for (const item of node) n += walk(item, prefix);
        return n;
      }
      if (!node || typeof node !== "object") return 0;

      const base = typeof node.p === "string" && node.p ? node.p : (prefix || "");
      let n = 0;

      // 1. a patch: string p, plus a string v or a sparse object of strings
      if (typeof node.p === "string" && Object.prototype.hasOwnProperty.call(node, "v")
        && (typeof node.v === "string" || (node.v && typeof node.v === "object" && !Array.isArray(node.v)))) {
        const before = n;
        n += applyPatch(node);
        if (n !== before) return n; // handled, do not walk into it twice
      }

      // 2. the server's echo of what the user sent. It carries the masked text,
      //    so it is restored too: the page must never show the token back to the
      //    person who typed the original.
      const echoed = node.v && typeof node.v === "object" && !Array.isArray(node.v) ? node.v.input_message : null;
      const echoMsg = echoed || (!node.v ? node.input_message : null);
      if (echoMsg && typeof echoMsg === "object") {
        n += rewriteMessage(echoMsg, "/input_message");
        return n;
      }

      // 3. a message object carried by this delta: v.message, or the node itself
      //    when a message is added at a path.
      const wrapped = node.v && typeof node.v === "object" && !Array.isArray(node.v) ? node.v.message : null;
      if (wrapped && typeof wrapped === "object") {
        n += rewriteMessage(wrapped, base + "/message");
        return n; // handled, do not walk into it twice
      }
      if (!node.v && node.message && typeof node.message === "object") {
        n += rewriteMessage(node.message, base || "/message");
        return n;
      }

      // 4. a nested patch list under v, with or without an outer o
      if (node.v && typeof node.v === "object") n += walk(node.v, base);
      return n;
    }

    // Rewrite one SSE data field. Returns null when the event must be passed
    // through byte for byte (not JSON, not a patch, nothing changed).
    function rewriteData(raw) {
      if (raw === "[DONE]") return null;
      let obj;
      try { obj = JSON.parse(raw); } catch (e) { return null; }
      if (!obj || typeof obj !== "object") return null; // e.g. data: "v1" from delta_encoding
      let n = 0;
      changes = [];
      try { n = walk(obj, ""); } catch (e) { return null; }
      if (!n) return null;
      if (DEBUG) {
        for (const c of changes) note("DEBUG restore: " + c.path + " " + c.before + " -> " + c.after + " chars");
      }
      if (typeof on.rewrote === "function") {
        try { on.rewrote(n); } catch (e) { /* ignore */ }
      }
      return JSON.stringify(obj);
    }

    // Whatever is still held when the stream ends has to go out, or the page
    // loses the last characters of the reply.
    function drainPending() {
      const patches = [];
      for (const [path, tail] of pending) {
        if (tail) patches.push({ p: path, o: "append", v: tail });
      }
      pending.clear();
      return patches;
    }

    return {
      entries,
      tokens,
      rewriteData,
      drainPending,
      stats() { return { replaced, pending: pending.size, told: told.size }; }
    };
  }

  const SSE_SEP = /\r?\n\r?\n/;

  // Build a TransformStream that rewrites the SSE body of one response.
  // Any surprise is handled by passing the bytes through untouched: an event
  // whose data is not JSON is forwarded as it arrived, and an unexpected
  // internal error switches the rest of the response to plain passthrough.
  function createSseRestorer(mapping, hooks) {
    const state = createRestoreState(mapping, hooks);
    const decoder = new TextDecoder("utf-8");
    const encoder = new TextEncoder();
    let buffer = "";
    let poisoned = false;

    function rewriteEvent(raw) {
      if (!raw) return raw;
      try {
        const parts = raw.split(/(\r?\n)/); // odd indexes are the line breaks, kept as they were
        let dataAt = -1;
        let dataCount = 0;
        for (let i = 0; i < parts.length; i += 2) {
          if (parts[i].startsWith("data:")) { dataCount++; dataAt = i; }
        }
        if (dataCount !== 1 || dataAt < 0) return raw; // no data field, or several: leave it alone
        const value = parts[dataAt].slice(5).replace(/^ /, "");
        const rewritten = state.rewriteData(value);
        if (rewritten === null) return raw;
        parts[dataAt] = "data: " + rewritten;
        return parts.join("");
      } catch (e) {
        return raw;
      }
    }

    return new TransformStream({
      transform(chunk, controller) {
        if (poisoned) {
          controller.enqueue(chunk);
          return;
        }
        let text;
        try {
          text = decoder.decode(chunk, { stream: true });
        } catch (e) {
          controller.enqueue(chunk);
          return;
        }
        let out = "";
        let rest = buffer + text;
        try {
          for (;;) {
            const m = SSE_SEP.exec(rest);
            if (!m) break;
            const raw = rest.slice(0, m.index);
            const sep = m[0];
            rest = rest.slice(m.index + sep.length);
            out += rewriteEvent(raw) + sep;
          }
        } catch (e) {
          // Should be unreachable: rewriteEvent swallows its own errors. If it
          // ever happens, stop editing this response and forward the raw bytes.
          poisoned = true;
          buffer = "";
          try { controller.enqueue(chunk); } catch (e2) { /* ignore */ }
          return;
        }
        buffer = rest;
        if (out) controller.enqueue(encoder.encode(out));
      },

      flush(controller) {
        if (poisoned) return;
        try {
          let out = "";
          try { buffer += decoder.decode(); } catch (e) { /* partial trailing bytes, drop them */ }
          if (buffer) {
            out += rewriteEvent(buffer);
            buffer = "";
          }
          const leftovers = state.drainPending();
          for (const patch of leftovers) out += "data: " + JSON.stringify(patch) + "\n\n";
          if (leftovers.length) note("restore: flushed " + leftovers.length + " held tail(s) at end of stream");
          if (out) controller.enqueue(encoder.encode(out));
        } catch (e) { /* nothing safe left to do */ }
      }
    });
  }
  // ---------------------------- end restore engine ---------------------------

  // Test hook (v4.2, kept for self-testing with no service running): mask the typed
  // text by swapping PINEAPPLE for [[PERSON_TEST]], and build the token map by hand.
  // `inherited` carries tokens introduced earlier by an uploaded file, which is
  // not tied to a chat request; the map handed to the restorer is still a fresh
  // copy per request.
  function maskConversation(bodyText, inherited) {
    const map = new Map(inherited || []);
    let obj;
    try { obj = JSON.parse(bodyText); } catch (e) { return { body: bodyText, replaced: 0, adjusted: 0, blocked: false, map }; }
    let replaced = 0;
    let adjusted = 0;
    let blocked = false;
    const messages = obj && Array.isArray(obj.messages) ? obj.messages : [];
    for (const m of messages) {
      const parts = m && m.content && Array.isArray(m.content.parts) ? m.content.parts : [];
      for (let i = 0; i < parts.length; i++) {
        if (typeof parts[i] !== "string") continue;
        if (parts[i].includes(BLOCK_WORD)) blocked = true;
        if (parts[i].includes(TRIGGER)) {
          parts[i] = parts[i].split(TRIGGER).join(REPLACEMENT);
          map.set(REPLACEMENT, TRIGGER);
          replaced++;
        }
      }
      const atts = m && m.metadata && Array.isArray(m.metadata.attachments) ? m.metadata.attachments : [];
      for (const a of atts) {
        if (sizeFix && a && typeof a.size === "number" && a.size === sizeFix.from) {
          a.size = sizeFix.to;
          adjusted++;
        }
      }
    }
    return { body: replaced || adjusted ? JSON.stringify(obj) : bodyText, replaced, adjusted, blocked, map };
  }

  // ---------------------------------------------------------------------------
  // Real masking: the request text goes to the local GovShield service and comes
  // back masked, with the token map for this request.
  //
  // The service lives on the loopback interface, and this script runs in the
  // page's own world: a fetch from here would be stopped twice over (the page's
  // CSP connect-src does not list 127.0.0.1, and Chrome's Local Network Access
  // gates page-to-loopback requests behind a permission prompt). So the call is
  // relayed: this file -> bridge.js (isolated world) -> background.js (extension
  // service worker, which holds the host permission) -> service.
  // ---------------------------------------------------------------------------

  const BRIDGE_MARK = 1;
  let transport = null;    // self-test override: setTransport((texts, conversationId) => Promise<serviceJson>)
  let mapTransport = null; // self-test override: setMapTransport((conversationId) => Promise<{ mapping }>)

  function setTransport(fn) {
    transport = typeof fn === "function" ? fn : null;
  }

  function setMapTransport(fn) {
    mapTransport = typeof fn === "function" ? fn : null;
  }

  function bridgeRequest(payload, limit, timeoutMessage) {
    const ms = limit || SEND_TIMEOUT_MS;
    const why = timeoutMessage
      || ("the local GovShield service did not answer within " + Math.round(ms / 1000)
          + " s, so nothing was sent. Check that the service window is still running, then try again.");
    return new Promise((resolve, reject) => {
      const id = "gs-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 10);
      let done = false;
      const timer = setTimeout(() => finish(new Error(why)), ms);
      function finish(err, value) {
        if (done) return;
        done = true;
        clearTimeout(timer);
        try { window.removeEventListener("message", onMessage); } catch (e) { /* ignore */ }
        if (err) reject(err); else resolve(value);
      }
      function onMessage(event) {
        if (event.source !== window) return;
        const d = event.data;
        if (!d || d.__govshield !== BRIDGE_MARK || d.dir !== "reply" || d.id !== id) return;
        if (d.error) finish(new Error(String(d.error)));
        else finish(null, d.result);
      }
      window.addEventListener("message", onMessage);
      // No token and no URL here: the page can read this message, and the
      // service address and token stay in background.js.
      try {
        window.postMessage(Object.assign({ __govshield: BRIDGE_MARK, dir: "request", id }, payload), location.origin);
      } catch (e) {
        finish(new Error("the extension bridge is not reachable: " + ((e && e.message) || e)));
      }
    });
  }

  // Every string part of every message, in order. History is re-sent with each
  // request, so it is masked too: otherwise turn two would resend turn one raw.
  function collectParts(obj) {
    const slots = [];
    const messages = obj && Array.isArray(obj.messages) ? obj.messages : [];
    for (const m of messages) {
      const parts = m && m.content && Array.isArray(m.content.parts) ? m.content.parts : [];
      for (let i = 0; i < parts.length; i++) {
        if (typeof parts[i] !== "string") continue;
        slots.push({
          get: () => parts[i],
          set: (v) => { parts[i] = v; }
        });
      }
    }
    return slots;
  }

  // The chat request states the size of every attachment it sends. A masked
  // upload has a different size, so the number is corrected here, matched to the
  // upload by the id in the attachment ("file_" + the hex from the PUT path).
  function attachmentIdHex(a) {
    if (!a || typeof a.id !== "string") return null;
    const m = /^file_([0-9a-fA-F]{32})$/.exec(a.id);
    return m ? m[1].toLowerCase() : null;
  }

  function fixAttachmentSizes(obj) {
    let adjusted = 0;
    const messages = obj && Array.isArray(obj.messages) ? obj.messages : [];
    for (const m of messages) {
      const atts = m && m.metadata && Array.isArray(m.metadata.attachments) ? m.metadata.attachments : [];
      for (const a of atts) {
        if (!a || typeof a.size !== "number") continue;
        const hex = attachmentIdHex(a);
        const fix = hex ? uploadFixes.get(hex) : null;
        if (fix && a.size === fix.from) {
          a.size = fix.to;
          adjusted++;
          continue;
        }
        if (sizeFix && a.size === sizeFix.from) { // test mode
          a.size = sizeFix.to;
          adjusted++;
        }
      }
    }
    return adjusted;
  }

  // ---------------------------------------------------------------- uploads
  // One masked upload: the bytes go to the local service, come back masked, and
  // the Blob that leaves the browser is the masked one. Anything that goes wrong
  // rejects, and the caller aborts the request: the original bytes never leave.
  function bufToB64(buf) {
    const bytes = new Uint8Array(buf);
    let out = "";
    for (let i = 0; i < bytes.length; i += 8192) {
      out += String.fromCharCode.apply(null, bytes.subarray(i, i + 8192));
    }
    return btoa(out);
  }

  function uploadIdOf(u) {
    const m = UPLOAD_PATH_RE.exec(u.pathname || "");
    return m ? m[1].replace(/-/g, "").toLowerCase() : null;
  }

  function recordUploadFix(upId, from, to, name) {
    if (!upId) return;
    uploadFixes.set(upId, { from: from, to: to, name: name || "" });
  }

  function setFileTransport(fn) {
    fileTransport = typeof fn === "function" ? fn : null;
  }

  async function maskUploadBlob(blob) {
    if (!blob || typeof blob.size !== "number") throw new Error("the upload body is not a file");
    if (!blob.size) throw new Error("the uploaded file is empty, so it was not sent");
    if (blob.size > MAX_UPLOAD_BYTES) {
      throw new Error("the file is " + blob.size + " bytes and this version masks up to "
        + MAX_UPLOAD_BYTES + " bytes; mask it in the app and upload the masked copy");
    }
    const buf = await blob.arrayBuffer();
    const payload = {
      op: "file",
      name: "",
      mime: blob.type || "",
      bytes: bufToB64(buf),
      conversationId: conversationIdFromLocation()
    };
    const res = await (fileTransport ? fileTransport(payload) : bridgeRequest(payload,
      FILE_TIMEOUT_MS,
      "the protection of this file did not finish within " + Math.round(FILE_TIMEOUT_MS / 1000)
      + " s, so the file was not uploaded and nothing left the browser. Check that the GovShield "
      + "service window is still running, then try again."));
    if (!res || typeof res !== "object") throw new Error("the local service returned nothing for the file");
    if (res.status !== "protected") {
      throw new Error("the local service refused the file: " + (res.reason || res.status || "unknown reason"));
    }
    const masked = res.bytes;
    if (!(masked instanceof ArrayBuffer) || !masked.byteLength) {
      throw new Error("the local service returned no masked file");
    }
    if (res.kind === "image" && masked.byteLength !== blob.size) {
      // The image flow declares the picture's size in the POST that starts the upload
      // (POST /backend-api/files), before the bytes are sent, and unlike the PDF flow
      // it has no claim_and_finish afterwards to restate it. A masked picture of a
      // different length fails there with "Unknown error occurred", so stop here with
      // something she can act on. The service keeps the length identical for WebP.
      throw new Error("the masked picture is " + masked.byteLength + " bytes and the original "
        + "was " + blob.size + ", and this upload path declares the size before the bytes are "
        + "sent, so the upload would fail; mask it in the app and upload the masked copy");
    }
    return {
      blob: new Blob([masked], { type: res.mime_type || blob.type || "" }),
      mapping: res.mapping || {},
      kind: res.kind || "",
      detections: res.detections_count || 0,
      fileTokens: Array.isArray(res.file_tokens) ? res.file_tokens : [],
      size_in: blob.size,
      size_out: masked.byteLength
    };
  }

  function uploadDone(blob, r) {
    reportFile(r);
    note("service: masked upload " + blob.size + " -> " + r.blob.size + " bytes"
      + (r.kind ? " (" + r.kind + ")" : "")
      + ", " + Object.keys(r.mapping || {}).length + " token(s) known");
  }

  // A text or spreadsheet file is declared to the server before its bytes are sent.
  // Masking replaces values with tokens, so the masked copy is a different length and
  // the upload is refused. For those types the declared size is raised in the POST that
  // starts the upload, and the masked bytes are padded with spaces up to it.
  function padTextUpload(blob) {
    try {
      const target = padTargets.length ? padTargets.shift() : 0;
      if (!target || !blob || blob.size >= target) return blob;
      const pad = new Uint8Array(target - blob.size);
      pad.fill(32);
      note("text upload padded " + blob.size + " -> " + target + " bytes");
      return new Blob([blob, pad], { type: blob.type || "text/plain" });
    } catch (e) {
      return blob;
    }
  }

  function handleUploadXhr(xhr, args, blob, upId) {
    if (MODE === "test") { // the v4.2 hook, unchanged
      blob.text().then((t) => {
        if (t.includes(TRIGGER)) {
          const nb = new Blob([t.split(TRIGGER).join(REPLACEMENT)], { type: blob.type });
          sizeFix = { from: blob.size, to: nb.size };
          uploadTokens.set(REPLACEMENT, TRIGGER);
          console.log(TAG, "TEST HOOK: upload content replaced, size " + blob.size + " -> " + nb.size);
          xs.call(xhr, nb);
        } else {
          xs.apply(xhr, args);
        }
      }).catch(() => xs.apply(xhr, args));
      return;
    }
    maskUploadBlob(blob).then(
      (r) => {
        recordUploadFix(upId, blob.size, r.blob.size, "");
        uploadDone(blob, r);
        clearBanner();
        xs.call(xhr, padTextUpload(r.blob));
      },
      (err) => {
        try { xhr.abort(); } catch (e) { /* ignore */ }
        blockReason(err);
      }
    );
  }

  function maskUploadFetch(ctx, input, init, blob, upId) {
    return maskUploadBlob(blob).then(
      (r) => {
        recordUploadFix(upId, blob.size, r.blob.size, "");
        uploadDone(blob, r);
        clearBanner();
        return origFetch.call(ctx, input, Object.assign({}, init, { body: padTextUpload(r.blob) }));
      },
      (err) => {
        blockReason(err);
        return Promise.reject(err);
      }
    );
  }

  // Resolve with { body, mapping, replaced, adjusted, parts }, or reject with a
  // reason the page can show. Rejecting is what stops the send.
  async function maskWithService(bodyText) {
    let obj;
    try { obj = JSON.parse(bodyText); } catch (e) { throw new Error("the request body is not JSON"); }

    const slots = collectParts(obj);
    const texts = slots.map((s) => s.get());
    const adjusted = fixAttachmentSizes(obj);
    if (!texts.length) {
      return { body: adjusted ? JSON.stringify(obj) : bodyText, mapping: new Map(), replaced: 0, adjusted, parts: 0 };
    }
    for (const t of texts) {
      if (t.indexOf(BLOCK_WORD) !== -1) throw new Error("test hook: BLOCKME");
    }

    const res = await (transport
      ? transport(texts, conversationIdOf(obj))
      : bridgeRequest({ op: "mask", texts, conversationId: conversationIdOf(obj) }));

    if (!res || typeof res !== "object") throw new Error("the local service returned nothing");
    if (res.status !== "protected" || res.outbound_allowed === false) {
      throw new Error("the local service refused: " + (res.reason || res.status || "unknown reason"));
    }
    const safe = Array.isArray(res.safe_texts)
      ? res.safe_texts
      : (texts.length === 1 && typeof res.safe_text === "string" ? [res.safe_text] : null);
    if (!safe || safe.length !== texts.length) {
      throw new Error("the local service returned " + (safe ? safe.length : 0) + " masked text(s) for " + texts.length + " part(s)");
    }
    if (!res.mapping || typeof res.mapping !== "object" || Array.isArray(res.mapping)) {
      throw new Error("the local service returned no token map");
    }

    const map = new Map();
    for (const k of Object.keys(res.mapping)) map.set(String(k), String(res.mapping[k]));

    let replaced = 0;
    for (let i = 0; i < texts.length; i++) {
      if (typeof safe[i] !== "string") throw new Error("the local service returned a masked text that is not a string");
      if (safe[i] !== texts[i]) {
        slots[i].set(safe[i]);
        replaced++;
      }
    }
    if (replaced && map.size === 0) throw new Error("the local service masked text but returned an empty token map");

    reportSend(texts, safe);

    return {
      body: replaced || adjusted ? JSON.stringify(obj) : bodyText,
      mapping: map,
      replaced,
      adjusted,
      parts: texts.length
    };
  }

  function trimSlash(p) {
    return String(p || "").replace(/\/+$/, "");
  }

  function conversationIdOf(obj) {
    const id = obj && obj.conversation_id;
    if (typeof id === "string" && id) return id;
    // A regeneration or a follow-up can carry no conversation_id in the body; the
    // page URL still names the conversation.
    return conversationIdFromLocation();
  }

  function conversationIdFromLocation() {
    const m = /^\/c\/([A-Za-z0-9-]+)/.exec((typeof location !== "undefined" && location.pathname) || "");
    return m ? m[1] : "";
  }

  // ---------------------------------------------------------------------------
  // The read path. After the stream ends, the page fetches the stored
  // conversation back over GET /backend-api/conversations/<id> (and the list) and
  // renders the reply from that JSON, where the server kept the tokens. Those
  // responses are rewritten with the map accumulated for the conversation, not
  // just this request's map: the stored conversation holds tokens from every
  // earlier request in it, including before a page reload.
  // ---------------------------------------------------------------------------

  const warnedConversations = new Set();
  const unknownByConversation = new Map();

  function storedConversationId(u, method) {
    if (method !== "GET") return null;
    const path = trimSlash(u.pathname);
    if (path === CONV_LIST_PATH) return ""; // the list: every conversation
    const m = CONV_DETAIL_RE.exec(path);
    return m ? m[1] : null;
  }

  function getStoredMap(conversationId) {
    const p = mapTransport
      ? mapTransport(conversationId)
      : bridgeRequest({ op: "map", conversationId: conversationId || "" });
    return Promise.resolve(p).then((res) => {
      const raw = res && res.mapping;
      const map = new Map();
      if (!raw || typeof raw !== "object") return map;
      for (const k of Object.keys(raw)) map.set(String(k), String(raw[k]));
      return map;
    });
  }

  // One pass over a string with a token pattern, then a lookup. Anything the map
  // does not know is left exactly as it is.
  function replaceTokens(s, map) {
    return s.replace(escapedTokenRe(), (m) => {
      const key = m.replace(/\\/g, "");
      return map.has(key) ? map.get(key) : m;
    });
  }

  function countUnknownTokens(s, map) {
    let n = 0;
    const re = strictTokenRe();
    let m;
    while ((m = re.exec(s)) !== null) {
      if (!map.has(m[0])) n++;
    }
    return n;
  }

  // Every string value in the parsed JSON, in place. Keys are left alone.
  function rewriteStringsInPlace(value, map, counter) {
    if (typeof value === "string") {
      const out = replaceTokens(value, map);
      if (out !== value) {
        counter.fields++;
        counter.tokens += countTokensReplaced(value, map);
      }
      return out;
    }
    if (Array.isArray(value)) {
      for (let i = 0; i < value.length; i++) value[i] = rewriteStringsInPlace(value[i], map, counter);
      return value;
    }
    if (value && typeof value === "object") {
      for (const k of Object.keys(value)) value[k] = rewriteStringsInPlace(value[k], map, counter);
      return value;
    }
    return value;
  }

  function countTokensReplaced(s, map) {
    let n = 0;
    const re = tokenRe();
    let m;
    while ((m = re.exec(s)) !== null) {
      if (map.has(m[0])) n++;
    }
    return n;
  }

  function warnUnknownOnce(conversationId, count) {
    const key = conversationId || "(conversation list)";
    unknownByConversation.set(key, (unknownByConversation.get(key) || 0) + count);
    if (warnedConversations.has(key)) return;
    warnedConversations.add(key);
    console.warn(TAG, "restore: " + count + " token(s) in " + key + " cannot be restored. "
      + "A token issued before this extension was installed, or before the local service restarted "
      + "and lost its map, has no original left to put back. Everything issued since is restored.");
  }

  // A new Response with the same status and headers, minus the length, which no
  // longer matches. url/redirected/type are kept so the page sees what it expects.
  function rebuildResponse(resp, text) {
    const headers = new Headers(resp.headers);
    headers.delete("content-length");
    headers.delete("content-encoding");
    const out = new Response(text, { status: resp.status, statusText: resp.statusText, headers });
    try {
      Object.defineProperty(out, "url", { value: resp.url, configurable: true });
      Object.defineProperty(out, "redirected", { value: resp.redirected, configurable: true });
      Object.defineProperty(out, "type", { value: resp.type, configurable: true });
    } catch (e) { /* cosmetic only */ }
    return out;
  }

  // Fail open: any surprise and the page gets the bytes it would have got anyway.
  async function rewriteStoredResponse(resp, conversationId) {
    try {
      if (!resp || !resp.ok) return resp;
      if (!revealOn()) return resp;           // the person sees the chat as the AI sees it
      const ct = resp.headers.get("content-type") || "";
      if (ct.indexOf("json") === -1) return resp;
      const map = await getStoredMap(conversationId);
      if (!map.size) {
        // Nothing to restore. Say so if the body carries tokens we cannot resolve,
        // instead of staying silent: this is the "issued before the map existed"
        // case, and it must be visible. The body itself is not touched.
        try {
          const peek = await resp.clone().text();
          const orphan = countUnknownTokens(peek, map);
          if (orphan) warnUnknownOnce(conversationId, orphan);
        } catch (e) { /* a body we cannot peek at is still passed through */ }
        return resp;
      }

      let text;
      try {
        text = await resp.text();
      } catch (e) {
        return resp; // body never read, the original is still usable
      }

      let out = text;
      const counter = { fields: 0, tokens: 0 };
      let unknown = 0;
      try {
        const obj = JSON.parse(text);
        rewriteStringsInPlace(obj, map, counter);
        if (counter.fields) out = JSON.stringify(obj);
        unknown = countUnknownTokens(out, map);
      } catch (e) {
        out = text; // not JSON after all: hand back what arrived
        counter.fields = 0;
        counter.tokens = 0;
      }

      if (counter.tokens) {
        note("restore: stored conversation " + (conversationId || "(list)") + ": "
          + counter.tokens + " token(s) restored in " + counter.fields + " field(s)");
      }
      if (unknown) warnUnknownOnce(conversationId, unknown);
      return rebuildResponse(resp, out);
    } catch (e) {
      return resp;
    }
  }


  // ---------------------------------------------------------------------------
  // Files that ChatGPT generates. The model only ever saw tokens, so a CSV or text file it
  // writes holds tokens, and the page downloads it from a signed link that it first asks for
  // over GET /backend-api/.../download... (JSON with download_url). The answer is rewritten here:
  // the file is fetched, the tokens are put back from this conversation's map, and the link is
  // swapped for a local copy. Text and Office (xlsx/docx/pptx) files; any surprise leaves the original link alone.
  // The restored copy is made in the browser and never leaves it.
  // ---------------------------------------------------------------------------
  const DL_MAX_BYTES = 25 * 1024 * 1024;
  const DL_TEXT_RE = /\.(csv|tsv|txt|md|json|xml|html?|log|ya?ml|ini)$/i;
  const DL_MIME = { csv: "text/csv", tsv: "text/tab-separated-values", txt: "text/plain",
    md: "text/markdown", json: "application/json", xml: "application/xml", html: "text/html",
    htm: "text/html", log: "text/plain", yaml: "text/yaml", yml: "text/yaml", ini: "text/plain" };

  function isDownloadMeta(u, method) {
    return method === "GET" && u.pathname.indexOf("/backend-api/") === 0 && /download/i.test(u.pathname);
  }

  // The page reads the file itself with fetch(download_url). The link in the answer is left as it
  // is (a replacement link of ours is refused by the page), and that one later fetch is answered
  // with the restored copy. Kept briefly, in memory, a few at a time.
  const restoredByUrl = new Map();
  function rememberRestored(href, bytes, type) {
    restoredByUrl.set(href, { bytes: bytes, type: type, at: Date.now() });
    while (restoredByUrl.size > 8) restoredByUrl.delete(restoredByUrl.keys().next().value);
  }
  function restoredResponseFor(input, init) {
    if (!restoredByUrl.size) return null;
    try {
      const isReq = typeof Request !== "undefined" && input instanceof Request;
      const method = String((init && init.method) || (isReq ? input.method : "GET")).toUpperCase();
      if (method !== "GET") return null;
      const href = new URL(isReq ? input.url : String(input), location.href).href;
      const hit = restoredByUrl.get(href);
      if (!hit) return null;
      if (Date.now() - hit.at > 600000) { restoredByUrl.delete(href); return null; }
      return new Response(hit.bytes.slice(0), { status: 200, headers: { "content-type": hit.type } });
    } catch (e) {
      return null;
    }
  }

  async function fetchDownloadBytes(url) {
    // The link is often on chatgpt.com itself (a backend-api path that needs the page's own
    // cookies), otherwise on OpenAI's file host (a signed link that needs none).
    let sameOrigin = false;
    try { sameOrigin = new URL(url, location.href).origin === location.origin; } catch (e) { /* keep false */ }
    try {
      const r = await origFetch.call(window, url, { credentials: sameOrigin ? "include" : "omit" });
      if (r.ok) return { bytes: await r.arrayBuffer(), type: r.headers.get("content-type") || "" };
      note("download: the file link answered HTTP " + r.status);
    } catch (e) {
      note("download: the page could not read the file link (" + ((e && e.message) || e) + ")");
    }
    if (sameOrigin) return null; // the extension is not allowed to fetch from chatgpt.com
    try {
      const res = await bridgeRequest({ op: "fetchFile", url: url }, 60000,
        "the generated file could not be fetched in time");
      if (res && res.bytes && typeof res.bytes.byteLength === "number") return { bytes: res.bytes, type: res.type || "" };
    } catch (e) {
      note("download: the extension could not read the file link either (" + ((e && e.message) || e) + ")");
    }
    return null;
  }


  // Office files (xlsx, docx, pptx) are zip archives of XML. Their text parts are opened, the
  // tokens are put back (XML-escaped), and the archive is written again. Parts without tokens are
  // copied byte for byte. Needs the browser's own (de)compression streams.
  const DL_ZIP_RE = /\.(xlsx|docx|pptx)$/i;
  const DL_ZIP_MIME = {
    xlsx: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    docx: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    pptx: "application/vnd.openxmlformats-officedocument.presentationml.presentation" };
  const ZIP_TEXT_PART = /^(xl|word|ppt)\/.+\.xml$/i;
  let crcTable = null;

  function crc32(u8) {
    if (!crcTable) {
      crcTable = new Uint32Array(256);
      for (let n = 0; n < 256; n++) {
        let c = n;
        for (let k = 0; k < 8; k++) c = (c & 1) ? (0xEDB88320 ^ (c >>> 1)) : (c >>> 1);
        crcTable[n] = c >>> 0;
      }
    }
    let crc = 0xFFFFFFFF;
    for (let i = 0; i < u8.length; i++) crc = crcTable[(crc ^ u8[i]) & 0xFF] ^ (crc >>> 8);
    return (crc ^ 0xFFFFFFFF) >>> 0;
  }

  async function runStream(u8, stream) {
    const out = new Blob([u8]).stream().pipeThrough(stream);
    return new Uint8Array(await new Response(out).arrayBuffer());
  }

  function xmlEscape(v) {
    return String(v).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  }

  // Returns null when the archive is not one this code understands (zip64, encryption, odd flags).
  function readZipEntries(u8) {
    const dv = new DataView(u8.buffer, u8.byteOffset, u8.byteLength);
    let eocd = -1;
    for (let i = u8.length - 22; i >= Math.max(0, u8.length - 66000); i--) {
      if (dv.getUint32(i, true) === 0x06054b50) { eocd = i; break; }
    }
    if (eocd < 0) return null;
    const count = dv.getUint16(eocd + 10, true);
    let off = dv.getUint32(eocd + 16, true);
    if (count === 0xFFFF || off === 0xFFFFFFFF) return null;
    const dec = new TextDecoder("utf-8");
    const entries = [];
    for (let n = 0; n < count; n++) {
      if (off + 46 > u8.length || dv.getUint32(off, true) !== 0x02014b50) return null;
      const flags = dv.getUint16(off + 8, true);
      const method = dv.getUint16(off + 10, true);
      const csize = dv.getUint32(off + 20, true);
      const usize = dv.getUint32(off + 24, true);
      const nlen = dv.getUint16(off + 28, true);
      const elen = dv.getUint16(off + 30, true);
      const clen = dv.getUint16(off + 32, true);
      const lho = dv.getUint32(off + 42, true);
      if ((flags & 1) || csize === 0xFFFFFFFF || usize === 0xFFFFFFFF) return null;
      const nameBytes = u8.subarray(off + 46, off + 46 + nlen);
      if (lho + 30 > u8.length || dv.getUint32(lho, true) !== 0x04034b50) return null;
      const dstart = lho + 30 + dv.getUint16(lho + 26, true) + dv.getUint16(lho + 28, true);
      if (dstart + csize > u8.length) return null;
      entries.push({ name: dec.decode(nameBytes), nameBytes, method, flags: flags & 0x0800,
        crc: dv.getUint32(off + 16, true), csize, usize, data: u8.subarray(dstart, dstart + csize) });
      off += 46 + nlen + elen + clen;
    }
    return entries;
  }

  function writeZip(entries) {
    const chunks = [];
    const central = [];
    let pos = 0;
    const push = (b) => { chunks.push(b); pos += b.length; };
    for (const e of entries) {
      const lh = new Uint8Array(30);
      const d = new DataView(lh.buffer);
      d.setUint32(0, 0x04034b50, true); d.setUint16(4, 20, true); d.setUint16(6, e.flags, true);
      d.setUint16(8, e.method, true); d.setUint16(10, 0, true); d.setUint16(12, 0x21, true);
      d.setUint32(14, e.crc, true); d.setUint32(18, e.data.length, true); d.setUint32(22, e.usize, true);
      d.setUint16(26, e.nameBytes.length, true); d.setUint16(28, 0, true);
      e.offset = pos;
      push(lh); push(e.nameBytes); push(e.data);
    }
    const cdStart = pos;
    for (const e of entries) {
      const ch = new Uint8Array(46);
      const d = new DataView(ch.buffer);
      d.setUint32(0, 0x02014b50, true); d.setUint16(4, 20, true); d.setUint16(6, 20, true);
      d.setUint16(8, e.flags, true); d.setUint16(10, e.method, true); d.setUint16(12, 0, true);
      d.setUint16(14, 0x21, true); d.setUint32(16, e.crc, true); d.setUint32(20, e.data.length, true);
      d.setUint32(24, e.usize, true); d.setUint16(28, e.nameBytes.length, true);
      d.setUint32(42, e.offset, true);
      push(ch); push(e.nameBytes);
    }
    const eo = new Uint8Array(22);
    const d = new DataView(eo.buffer);
    d.setUint32(0, 0x06054b50, true); d.setUint16(8, entries.length, true); d.setUint16(10, entries.length, true);
    d.setUint32(12, pos - cdStart, true); d.setUint32(16, cdStart, true);
    push(eo);
    const out = new Uint8Array(pos);
    let at = 0;
    for (const c of chunks) { out.set(c, at); at += c.length; }
    return out;
  }

  // -> { bytes, replaced, unknown } or null if the archive could not be handled
  async function restoreOfficeFile(buffer, map) {
    const u8 = new Uint8Array(buffer);
    const entries = readZipEntries(u8);
    if (!entries || !entries.length) return null;
    const esc = new Map();
    map.forEach((v, k) => esc.set(k, xmlEscape(v)));
    let replaced = 0, unknown = 0, changed = false;
    for (const e of entries) {
      if (!ZIP_TEXT_PART.test(e.name) || (e.method !== 0 && e.method !== 8)) continue;
      const raw = e.method === 8 ? await runStream(e.data, new DecompressionStream("deflate-raw")) : e.data;
      let text;
      try { text = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(raw); }
      catch (err) { continue; }
      const n = countTokensReplaced(text, esc);
      const out = n ? replaceTokens(text, esc) : text;
      unknown += countUnknownTokens(out, esc);
      if (!n) continue;
      const bytes = new TextEncoder().encode(out);
      e.data = await runStream(bytes, new CompressionStream("deflate-raw"));
      e.method = 8; e.crc = crc32(bytes); e.usize = bytes.length;
      replaced += n; changed = true;
    }
    if (!changed) return { bytes: null, replaced: 0, unknown };
    return { bytes: writeZip(entries), replaced, unknown };
  }

  async function rewriteDownloadResponse(resp, conversationId, reqUrl) {
    try {
      if (!revealOn()) { note("download: left as ChatGPT made it (original values are hidden)"); return resp; }
      if (!resp || !resp.ok) { note("download: the link request answered " + (resp && resp.status)); return resp; }
      const ct = resp.headers.get("content-type") || "";
      if (ct.indexOf("json") === -1) { note("download: the link request answered " + ct + ", not JSON"); return resp; }
      let obj;
      try { obj = JSON.parse(await resp.clone().text()); } catch (e) { note("download: the link request answer could not be read"); return resp; }
      if (!obj || typeof obj !== "object") return resp;
      const field = typeof obj.download_url === "string" ? "download_url"
        : (typeof obj.url === "string" ? "url" : "");
      if (!field) {
        note("download: the answer has no link (fields: " + Object.keys(obj).join(",").slice(0, 120) + ")");
        return resp;
      }
      let target;
      try { target = new URL(obj[field], location.href); } catch (e) { return resp; }
      if (target.protocol !== "https:") return resp;
      // The name may be in the answer, in the request (sandbox_path) or in the signed link
      // (a filename= in its query). The content decides in the end: the first bytes say whether
      // it is an Office archive, and a strict UTF-8 decode says whether it is text.
      let name = String(obj.file_name || obj.filename || obj.name || "");
      if (!name) {
        try {
          const sp = new URL(reqUrl || "", location.href).searchParams.get("sandbox_path") || "";
          name = sp.split("/").pop() || "";
        } catch (e) { /* no request url */ }
      }
      if (!name) {
        const m = /filename\*?=(?:UTF-8'')?"?([^";&]+)/i.exec(decodeURIComponent(target.search || ""));
        if (m) name = m[1];
      }
      const zipExt = (DL_ZIP_RE.exec(name) || [])[1] || "";
      const ext = zipExt || (DL_TEXT_RE.exec(name) || [])[1] || "";
      if (!name) note("download: no file name found (fields: " + Object.keys(obj).join(",").slice(0, 120) + "); reading the content");
      let reqKeys = "";
      try { reqKeys = Array.from(new URL(reqUrl || "", location.href).searchParams.keys()).join(","); } catch (e) { /* ignore */ }
      note("download: checking " + (name || "a file") + " from " + target.hostname + " (request params: " + reqKeys + ")");
      const got = await fetchDownloadBytes(target.href);
      if (!got || !got.bytes || !got.bytes.byteLength || got.bytes.byteLength > DL_MAX_BYTES) {
        note("download: the file could not be read here, so it is left as it is");
        return resp;
      }
      const head = new Uint8Array(got.bytes, 0, Math.min(4, got.bytes.byteLength));
      const isZip = head.length === 4 && head[0] === 0x50 && head[1] === 0x4b && head[2] === 3 && head[3] === 4;
      if (isZip) {
        const zmap = await getStoredMap(conversationId);
        if (!zmap.size) { note("download: the extension has no tokens for this conversation (it was reloaded, or Chrome was restarted, after they were made), so the file is left as it is"); return resp; }
        let z = null;
        try { z = await restoreOfficeFile(got.bytes, zmap); } catch (e) { console.log("zip error", e && e.message); z = null; }
        if (!z) {
          note("download: " + (name || "the file") + " could not be opened here, so it is left as it is");
          return resp;
        }
        if (z.unknown) warnUnknownOnce(conversationId, z.unknown);
        if (!z.replaced) {
          note("download: " + (name || "the Office file") + " has no token this extension can restore ("
            + z.unknown + " unknown token(s), " + zmap.size + " known in this conversation)");
          return resp;
        }
        rememberRestored(target.href, z.bytes, DL_ZIP_MIME[zipExt.toLowerCase()] || got.type || "application/octet-stream");
        note("download: " + (name || "file") + ": " + z.replaced + " token(s) restored"
          + (z.unknown ? ", " + z.unknown + " could not be" : ""));
        return resp;
      }
      let text;
      try {
        text = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(got.bytes);
      } catch (e) {
        note("download: " + (name || "the file") + " is not text or an Office file, so it is left as it is");
        return resp;
      }
      const map = await getStoredMap(conversationId);
      const restored = map.size ? replaceTokens(text, map) : text;
      const replaced = countTokensReplaced(text, map);
      const unknown = countUnknownTokens(restored, map);
      if (!replaced) {
        note("download: " + (name || "the file") + " has no token this extension can restore (" + unknown + " unknown, " + map.size + " known)");
        if (!map.size) note("download: the extension has no tokens for this conversation (it was reloaded, or Chrome was restarted, after they were made), so the file is left as it is");
        if (unknown) warnUnknownOnce(conversationId, unknown);
        return resp;
      }
      const mime = (/^text\//.test(got.type) || /json|xml/.test(got.type) ? got.type.split(";")[0] : DL_MIME[ext.toLowerCase()])
        || "text/plain";
      rememberRestored(target.href, new TextEncoder().encode(restored), mime + ";charset=utf-8");
      note("download: " + (name || "file") + ": " + replaced + " token(s) restored"
        + (unknown ? ", " + unknown + " could not be" : ""));
      if (unknown) warnUnknownOnce(conversationId, unknown);
      return resp;
    } catch (e) {
      note("download: stopped by an error (" + ((e && e.message) || e) + "), the file is left as it is");
      return resp;
    }
  }

  // One line she can read off a screenshot: what this page thinks it has.
  async function diag() {
    const id = conversationIdFromLocation();
    const out = {
      version: VERSION,
      mode: MODE,
      debug: DEBUG,
      conversation: id || "(none in the URL)",
      stale: extensionStale
    };
    try {
      const map = await getStoredMap(id);
      out.tokensForThisConversation = map.size;
    } catch (e) {
      out.tokensForThisConversation = "unavailable: " + ((e && e.message) || e);
    }
    try {
      const stats = await bridgeRequest({ op: "stats" });
      out.workerTokens = stats && stats.total;
      out.workerBuckets = stats && stats.buckets;
    } catch (e) {
      out.workerBuckets = "unavailable: " + ((e && e.message) || e);
    }
    console.log(TAG, "diag " + JSON.stringify(out));
    return out;
  }

  // Fail closed and visible: a red banner in the page, a console error, and a
  // rejected fetch so the app's own error handling runs and the text stays put.
  function showBanner(text, persistent) {
    try {
      const doc = document;
      if (!doc) return;
      const old = doc.querySelector('[data-govshield="banner"]');
      if (old && old.parentNode) old.parentNode.removeChild(old);
      const el = doc.createElement("div");
      el.setAttribute("data-govshield", "banner");
      el.textContent = text;
      el.style.cssText = "position:fixed;z-index:2147483647;left:50%;transform:translateX(-50%);top:16px;"
        + "max-width:min(640px,92vw);padding:12px 16px;border-radius:10px;background:#7f1d1d;color:#fff;"
        + "font:14px/1.4 system-ui,-apple-system,Segoe UI,sans-serif;box-shadow:0 6px 24px rgba(0,0,0,.35);cursor:pointer";
      el.title = "Click to dismiss";
      el.addEventListener("click", () => { if (el.parentNode) el.parentNode.removeChild(el); });
      (doc.body || doc.documentElement).appendChild(el);
      if (!persistent) setTimeout(() => { if (el.parentNode) el.parentNode.removeChild(el); }, 20000);
    } catch (e) { /* the banner is best effort, the block is not */ }
  }

  // Proof for the person. After a send or an upload a small panel says what GovShield masked, and
  // "see what was sent" shows the text exactly as it left the browser: tokens, never the real values.
  function maskedTypes(texts, safe) {
    const counts = {};
    let total = 0;
    const re = /\[\[([A-Z0-9_]+)\]\]/g;
    for (let i = 0; i < safe.length; i++) {
      if (typeof safe[i] !== "string" || safe[i] === texts[i]) continue;
      const orig = typeof texts[i] === "string" ? texts[i] : "";
      let m;
      re.lastIndex = 0;
      while ((m = re.exec(safe[i]))) {
        if (orig.indexOf(m[0]) !== -1) continue;          // typed by the person, not made by us
        const type = m[1].replace(/_[0-9A-F]{1,16}$/, "");
        counts[type] = (counts[type] || 0) + 1;
        total++;
      }
    }
    return { counts, total };
  }

  function showReport(what, total, counts, preview) {
    try {
      const doc = document;
      if (!doc) return;
      let box = doc.querySelector('[data-govshield="reports"]');
      if (!box) {
        box = doc.createElement("div");
        box.setAttribute("data-govshield", "reports");
        box.style.cssText = "position:fixed;z-index:2147483646;left:16px;bottom:16px;display:flex;"
          + "flex-direction:column-reverse;gap:8px;max-width:min(460px,92vw)";
        (doc.body || doc.documentElement).appendChild(box);
      }
      while (box.children.length >= 4) box.removeChild(box.children[0]);
      const el = doc.createElement("div");
      el.setAttribute("data-govshield", "report");
      el.setAttribute("dir", "rtl");
      el.style.cssText = "padding:10px 14px;border-radius:10px;color:#fff;background:" + (total ? "#064e3b" : "#374151")
        + ";font:13px/1.5 system-ui,-apple-system,Segoe UI,sans-serif;box-shadow:0 6px 24px rgba(0,0,0,.35)";
      const head = doc.createElement("div");
      const parts = Object.keys(counts).map((k) => k + " \u00d7" + counts[k]);
      head.textContent = "GovShield (" + what + "): "
        + (total ? "اتحجب " + total + " عنصر حساس قبل الإرسال" + (parts.length ? " (" + parts.join("، ") + ")" : "")
                 : "مفيش بيانات حساسة اتلاقت");
      el.appendChild(head);
      let timer = null;
      const close = () => { if (timer) clearTimeout(timer); if (el.parentNode) el.parentNode.removeChild(el); };
      const row = doc.createElement("div");
      row.style.cssText = "margin-top:6px;display:flex;gap:8px";
      const mkBtn = (label) => {
        const b = doc.createElement("button");
        b.type = "button";
        b.textContent = label;
        b.style.cssText = "background:rgba(255,255,255,.15);color:#fff;border:0;border-radius:6px;padding:3px 10px;cursor:pointer;font:inherit";
        return b;
      };
      if (typeof preview === "string" && preview) {
        const pre = doc.createElement("pre");
        pre.style.cssText = "display:none;margin:8px 0 0;max-height:220px;overflow:auto;white-space:pre-wrap;"
          + "word-break:break-word;background:rgba(0,0,0,.35);border-radius:6px;padding:8px;font:12px/1.5 ui-monospace,Consolas,monospace;direction:ltr;text-align:left";
        pre.textContent = preview.slice(0, 4000);
        const see = mkBtn("شوف اللي اتبعت");
        see.addEventListener("click", () => {
          const open = pre.style.display === "none";
          pre.style.display = open ? "block" : "none";
          if (timer) { clearTimeout(timer); timer = null; }
        });
        row.appendChild(see);
        el.appendChild(row);
        el.appendChild(pre);
      } else {
        el.appendChild(row);
      }
      const x = mkBtn("إغلاق");
      x.addEventListener("click", close);
      row.appendChild(x);
      box.appendChild(el);
      timer = setTimeout(close, 45000);
    } catch (e) { /* the panel is best effort; the masking is not */ }
  }

  function reportSend(texts, safe) {
    const r = maskedTypes(texts, safe);
    showReport("رسالة", r.total, r.counts, safe.filter((s) => typeof s === "string" && s).join("\n\n"));
  }

  // What the masked file contains, read back from the bytes that are about to be uploaded.
  function plainXml(s) {
    return s.replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&apos;/g, "'").replace(/&amp;/g, "&");
  }

  async function filePreview(blob) {
    try {
      const u8 = new Uint8Array(await blob.arrayBuffer());
      if (u8.length > 3 && u8[0] === 0x50 && u8[1] === 0x4b && u8[2] === 0x03 && u8[3] === 0x04) {
        const entries = readZipEntries(u8) || [];
        const lines = [];
        const textRe = /<(?:w:t|a:t|t)(?:\s[^>]*)?>([^<]*)<\/(?:w:t|a:t|t)>/g;
        for (const e of entries) {
          const isStrings = /^(xl\/sharedStrings|word\/document)\.xml$|^ppt\/slides\/slide\d+\.xml$/.test(e.name);
          const isSheet = /^xl\/worksheets\/sheet\d+\.xml$/.test(e.name);
          if (!isStrings && !isSheet) continue;
          if (e.method !== 0 && e.method !== 8) continue;
          const raw = e.method === 8 ? await runStream(e.data, new DecompressionStream("deflate-raw")) : e.data;
          const xml = new TextDecoder("utf-8").decode(raw);
          let m;
          if (isStrings) {
            textRe.lastIndex = 0;
            while ((m = textRe.exec(xml)) && lines.length < 120) if (m[1].trim()) lines.push(plainXml(m[1]));
          } else {
            textRe.lastIndex = 0;                       // inline strings kept inside the sheet itself
            while ((m = textRe.exec(xml)) && lines.length < 120) if (m[1].trim()) lines.push(plainXml(m[1]));
            const numRe = /<c\b(?![^>]*\bt="(?:s|str|inlineStr|e|b)")[^>]*>(?:<f>[^<]*<\/f>)?<v>([^<]*)<\/v>/g;
            let k = 0;
            while ((m = numRe.exec(xml)) && k < 60) { lines.push("[رقم] " + m[1]); k++; }
          }
        }
        return lines.length ? lines.join("\n") : "";
      }
      const dec = new TextDecoder("utf-8", { fatal: true });
      return dec.decode(u8.subarray(0, 8000));
    } catch (e) {
      return "";
    }
  }

  async function reportFile(r) {
    const names = Array.isArray(r.fileTokens) ? r.fileTokens : [];
    const counts = {};
    for (const n of names) {
      const type = String(n).replace(/^\[\[|\]\]$/g, "").replace(/_[0-9A-F]{1,16}$/, "");
      counts[type] = (counts[type] || 0) + 1;
    }
    const total = Math.max(names.length, Number(r.detections) || 0);
    let preview = "";
    if (r.kind === "image") {
      preview = "الصورة اتغطّت فيها المناطق الحساسة بمربعات سودا أو رموز قبل الرفع. "
        + "افتح الصورة المصغّرة في الشات وتأكد بعينك.";
    } else if (r.blob) {
      preview = await filePreview(r.blob);
      if (preview) preview = "محتوى الملف زي ما اتبعت لـChatGPT:\n\n" + preview;
    }
    showReport("ملف" + (r.kind ? " " + r.kind : ""), total, counts, preview);
  }

  // The person chooses what the page shows. Default: the chat is shown the way the AI sees it, with
  // tokens. The button below puts the original values back on this screen (reload re-renders the chat).
  // Original values on screen need the PIN. Default and fail-safe: hidden. Only the extension can unlock
  // (unlock.html checks the PIN); the page can only ask whether it is unlocked, open that window, or lock.
  const SHOWN_HINT = "govshield.revealShown"; // what the last render used; only decides when to reload
  let revealCache = false;
  let pillRefresh = null;
  function revealOn() { return revealCache; }

  async function refreshReveal() {
    let on = false;
    try {
      const r = await bridgeRequest({ op: "revealState" }, 5000);
      on = !!(r && r.unlocked);
    } catch (e) { on = false; }
    revealCache = on;
    let shown = false;
    try { shown = localStorage.getItem(SHOWN_HINT) === "1"; } catch (e) { /* ignore */ }
    if (shown !== on) {
      try { localStorage.setItem(SHOWN_HINT, on ? "1" : "0"); } catch (e) { /* ignore */ }
      location.reload();   // re-render the chat: tokens when locked, originals when unlocked
      return;
    }
    if (pillRefresh) pillRefresh();
  }

  function installRevealToggle() {
    try {
      const make = () => {
        const doc = document;
        if (!doc || !doc.body || doc.querySelector('[data-govshield="reveal"]')) return !!(doc && doc.body);
        const b = doc.createElement("button");
        b.type = "button";
        b.setAttribute("data-govshield", "reveal");
        b.setAttribute("dir", "rtl");
        const paint = () => {
          const on = revealOn();
          b.textContent = on ? "👁 البيانات الأصلية ظاهرة على شاشتك (الـAI ما شافهاش) · اضغط للقفل"
                             : "🔒 بتشوف زي ما الـAI شايف · إظهار الأصل بالـPIN";
          b.title = on ? "Lock: hide the original values again" : "Enter the PIN to show the original values on this screen only";
          b.style.background = on ? "#92400e" : "#064e3b";
        };
        b.style.cssText = "position:fixed;z-index:2147483645;right:16px;bottom:16px;max-width:min(380px,70vw);"
          + "padding:8px 12px;border:0;border-radius:999px;cursor:pointer;color:#fff"
          + ";font:12px/1.4 system-ui,-apple-system,Segoe UI,sans-serif;box-shadow:0 4px 16px rgba(0,0,0,.35)";
        pillRefresh = paint;
        paint();
        b.addEventListener("click", async () => {
          try {
            if (revealOn()) { await bridgeRequest({ op: "lock" }, 5000); await refreshReveal(); return; }
            await bridgeRequest({ op: "openUnlock" }, 5000);
            let n = 0;                                   // wait up to 2 minutes for the PIN to be entered
            const t = setInterval(() => { if (++n > 80) clearInterval(t); else refreshReveal(); }, 1500);
          } catch (e) { /* stays hidden */ }
        });
        doc.body.appendChild(b);
        return true;
      };
      if (!make()) {
        const timer = setInterval(() => { if (make()) clearInterval(timer); }, 500);
        setTimeout(() => clearInterval(timer), 30000);
      }
      refreshReveal();
      setInterval(refreshReveal, 10000);   // notices the 10 minute auto-lock
    } catch (e) { /* the button is best effort */ }
  }

  function clearBanner() {
    try {
      const doc = document;
      if (!doc) return;
      const old = doc.querySelector('[data-govshield="banner"]');
      if (old && old.parentNode) old.parentNode.removeChild(old);
    } catch (e) { /* ignore */ }
  }

  function blockReason(err) {
    let msg = err && err.message ? err.message : String(err);
    let persistent = false;
    if (/extension context invalidated/i.test(msg)) {
      extensionStale = true; // stays true for this page: only a reload fixes it
      msg = STALE_TEXT;
      persistent = true;
    }
    lastBlock = msg;
    showBanner("GovShield blocked this send: " + msg + " Nothing was sent.", persistent);
    console.error(TAG, "send blocked:", msg);
    return msg;
  }

  function blockSend(err) {
    const msg = blockReason(err);
    return Promise.reject(new TypeError("GovShield: send blocked (" + msg + ")"));
  }

  // ---------------------------------------------------------------------------
  // Live stream observation (unchanged) and the response wrapper.
  // ---------------------------------------------------------------------------

  function observeSse(resp) {
    try {
      const reader = resp.clone().body.getReader();
      const dec = new TextDecoder();
      let buf = "";
      let n = 0;
      (async () => {
        while (n < 16) {
          const { value, done } = await reader.read();
          if (done) break;
          buf += dec.decode(value, { stream: true }).replace(/\r\n/g, "\n");
          let i;
          while (n < 16 && (i = buf.indexOf("\n\n")) >= 0) {
            const evt = buf.slice(0, i);
            buf = buf.slice(i + 2);
            const lines = evt.split("\n");
            const evLine = lines.find((l) => l.startsWith("event:"));
            const dataLine = lines.find((l) => l.startsWith("data:"));
            let d = "no-data";
            if (dataLine) {
              const raw = dataLine.slice(5).trim();
              try { d = shape(JSON.parse(raw)); } catch (e) { d = raw === "[DONE]" ? "[DONE]" : "string(" + raw.length + ") not-json"; }
            }
            console.log(TAG, "sse", evLine ? evLine.trim() : "event:-", JSON.stringify(d));
            n++;
          }
        }
        reader.cancel().catch(() => {});
      })().catch(() => {});
    } catch (e) { /* ignore */ }
  }

  function wrapWithRestore(resp, mapping) {
    const restorer = createSseRestorer(mapping, {
      rewrote(n) { note("restore: rewrote " + n + " patch value(s)"); }
    });
    const body = resp.body.pipeThrough(restorer);
    const headers = new Headers(resp.headers);
    headers.delete("content-length"); // length changes once text is restored
    headers.delete("content-encoding"); // fetch already decoded it
    const out = new Response(body, { status: resp.status, statusText: resp.statusText, headers });
    try {
      Object.defineProperty(out, "url", { value: resp.url, configurable: true });
      Object.defineProperty(out, "redirected", { value: resp.redirected, configurable: true });
      Object.defineProperty(out, "type", { value: resp.type, configurable: true });
    } catch (e) { /* cosmetic only */ }
    note("restore: response body wrapped, " + mapping.size + " token(s) in this request's map");
    return out;
  }

  function finishResponse(p, restoreMap, isConv) {
    if (!isConv) return p;
    return p.then((r) => {
      try {
        const ct = r.headers.get("content-type") || "";
        console.log(TAG, "response", r.status, ct);
        if (/text\/event-stream/.test(ct)) observeSse(r);
        if (revealOn() && restoreMap && restoreMap.size > 0 && r.ok && r.body && /text\/event-stream/.test(ct)) {
          return wrapWithRestore(r, restoreMap);
        }
      } catch (e) { /* ignore */ }
      return r;
    });
  }

  window.fetch = function (input, init) {
    const served = restoredResponseFor(input, init);
    if (served) return Promise.resolve(served);
    let args = arguments;
    let isConv = false;
    let convBody = null;
    let restoreMap = null;
    let debugRead = false;
    let debugUrl = "";
    let storedId = null; // null = not a stored-conversation read
    // Read by the upload-response logging after the try block, so they live out
    // here: a const inside the try would leave that line throwing a ReferenceError
    // on every request that reaches it.
    let method = "";
    let u = null;
    try {
      const isReq = typeof Request !== "undefined" && input instanceof Request;
      method = String((init && init.method) || (isReq ? input.method : "GET")).toUpperCase();
      const url = isReq ? input.url : String(input);
      u = new URL(url, location.href);
      // DEBUG only: is the conversation also read back over a GET? If a later
      // render path fetches stored text, the token would come back from there.
      debugRead = DEBUG && method === "GET" && u.pathname.indexOf("/backend-api/conversation") === 0;
      debugUrl = u.pathname;
      storedId = storedConversationId(u, method);
      if (method !== "GET" && method !== "HEAD") {
        const desc = init && "body" in init ? describeBody(init.body)
          : (isReq ? "request-object (body not inspected)" : "none");
        log("fetch", method, url, desc);
        const hasStr = !!init && typeof init.body === "string";
        if (method === "PUT" && u.host.endsWith(UPLOAD_HOST_SUFFIX) && init && init.body instanceof Blob) {
          const putId = uploadIdOf(u);
          if (putId) return maskUploadFetch(this, input, init, init.body, putId);
        }
        if (method === "POST" && u.pathname === "/backend-api/files" && hasStr) {
          try {
            const o = JSON.parse(init.body);
            const mt = String((o && (o.mime_type || o.client_resolved_mime_type)) || "");
            if (o && typeof o.file_size === "number"
                && /^(text\/|application\/csv|application\/vnd\.ms-excel|application\/vnd\.openxmlformats-officedocument\.spreadsheetml\.sheet)/i.test(mt)) {
              const target = o.file_size + Math.max(65536, Math.ceil(o.file_size / 2));
              o.file_size = target;
              padTargets.push(target);
              args = [input, Object.assign({}, init, { body: JSON.stringify(o) })];
              note("text upload: declared " + target + " bytes so the masked copy fits");
            }
          } catch (e) { /* leave the request alone */ }
        }
        if (trimSlash(u.pathname) === CONV_PATH && method === "POST") {
          isConv = true;
          if (hasStr) convBody = init.body;
          else note("conversation POST without a string body: nothing was masked");
        } else if (u.pathname.endsWith(CLAIM_SUFFIX) && method === "POST" && hasStr
                   && (sizeFix || uploadFixes.size)) {
          const claim = /\/file_([0-9a-fA-F]{32})\/claim_and_finish$/.exec(u.pathname);
          const hex = claim ? claim[1].toLowerCase() : null;
          const fix = hex ? uploadFixes.get(hex) : null;
          const from = fix ? fix.from : (sizeFix ? sizeFix.from : null);
          const to = fix ? fix.to : (sizeFix ? sizeFix.to : null);
          if (from !== null) {
            const o = JSON.parse(init.body);
            if (o && o.file_size === from) {
              o.file_size = to;
              if (fix && typeof o.file_name === "string") fix.name = o.file_name;
              console.log(TAG, "claim_and_finish file_size adjusted " + from + " -> " + to);
              args = [input, Object.assign({}, init, { body: JSON.stringify(o) })];
            }
          }
        }
      }
    } catch (e) { /* ignore */ }

    // --- the stored conversation, which the page renders from after the stream ---
    if (storedId !== null) {
      const pStored = origFetch.apply(this, args);
      if (debugRead) observeRead(pStored, debugUrl);
      return pStored.then((r) => rewriteStoredResponse(r, storedId));
    }

    // --- mode "test": the v4.2 hook, unchanged ---------------------------------
    if (isConv && convBody !== null && MODE === "test") {
      try {
        const t = maskConversation(convBody, uploadTokens);
        if (t.blocked) {
          console.log(TAG, "TEST HOOK: send blocked");
          return Promise.reject(new TypeError("GovShield spike: blocked by test hook"));
        }
        if (t.replaced || t.adjusted) {
          console.log(TAG, "TEST HOOK: replaced " + t.replaced + " part(s), adjusted " + t.adjusted + " attachment size(s)");
          args = [input, Object.assign({}, init, { body: t.body })];
        }
        restoreMap = t.map;
      } catch (e) { /* ignore */ }
      const pTest = origFetch.apply(this, args);
      if (debugRead) observeRead(pTest, debugUrl);
      return finishResponse(pTest, restoreMap, true);
    }

    // --- mode "service": real masking, one round trip, fail closed --------------
    if (isConv && MODE === "service" && extensionStale) {
      // The bridge is gone for this page; do not spend the timeout finding out again.
      return blockSend(new Error(STALE_TEXT));
    }

    if (isConv && convBody === null && MODE === "service") {
      // The body could not be read (a Request object or a stream), so it cannot be
      // masked. Sending it would send the original text.
      return blockSend(new Error("the chat request body could not be read, so it could not be masked"));
    }

    if (isConv && convBody !== null && MODE === "service") {
      const self = this;
      return maskWithService(convBody).then(
        (prepared) => {
          if (prepared.replaced) {
            note("service: masked " + prepared.replaced + " of " + prepared.parts + " part(s), "
              + prepared.mapping.size + " token(s) in this request's map");
          }
          clearBanner();
          const p = origFetch.call(self, input, Object.assign({}, init, { body: prepared.body }));
          return finishResponse(p, prepared.mapping, true);
        },
        (err) => blockSend(err)
      );
    }

    const p = origFetch.apply(this, args);
    if (debugRead) observeRead(p, debugUrl);
    if (u && method === "POST" && UPLOAD_META_RE.test(u.pathname)) observeUploadCall(p, u.pathname);
    if (u && MODE === "service" && isDownloadMeta(u, method)) {
      const dlConv = conversationIdFromLocation();
      const dlUrl = u.href;
      return p.then((r) => rewriteDownloadResponse(r, dlConv, dlUrl));
    }
    return finishResponse(p, null, isConv);
  };

  // The image upload flow is POST /backend-api/files -> PUT -> POST
  // /backend-api/files/process_upload_stream, and it reports a failure only as the
  // page's "Unknown error occurred" banner. Log what those two answer, so a failure
  // names its cause. Status and length always; the body only when the call failed.
  const UPLOAD_META_RE = /^\/backend-api\/files(\/process_upload_stream)?$/;

  function observeUploadCall(p, path) {
    p.then((r) => {
      try {
        const ct = r.headers.get("content-type") || "";
        const clone = r.clone();
        clone.text().then((t) => {
          const detail = r.status >= 400 ? " body: " + t.slice(0, 300) : "";
          note("DEBUG upload " + path + " " + r.status + " " + ct + " " + t.length
            + " chars" + detail);
        }).catch(() => {});
      } catch (e) { /* ignore */ }
      return r;
    }).catch((e) => {
      note("DEBUG upload " + path + " failed before a response: " + (e && e.message));
    });
    return p;
  }

  function observeRead(p, debugUrl) {
    p.then((r) => {
      try {
        const ct = r.headers.get("content-type") || "";
        const clone = r.clone();
        clone.text().then((t) => {
          note("DEBUG fetch GET " + debugUrl + " " + r.status + " " + ct + " " + t.length + " chars, tokens in body: " + countUnknownTokens(t, new Map()));
        }).catch(() => {});
      } catch (e) { /* ignore */ }
      return r;
    }).catch(() => {});
    return p;
  }

  const xo = XMLHttpRequest.prototype.open;
  const xs = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.open = function (method, url) {
    this.__gs = { method: String(method).toUpperCase(), url: String(url) };
    return xo.apply(this, arguments);
  };
  XMLHttpRequest.prototype.send = function (body) {
    const self = this;
    const args = arguments;
    try {
      const g = this.__gs;
      if (g && g.method !== "GET") {
        log("xhr", g.method, g.url, describeBody(body));
        const u = new URL(g.url, location.href);
        // Fail closed: this spike only masks fetch(). A chat request over XHR would
        // otherwise leave with the original text.
        if (MODE === "service" && g.method === "POST" && u.pathname === CONV_PATH) {
          blockReason(new Error("the chat request went out over XHR, which this spike does not mask"));
          return;
        }
        const upId = g.method === "PUT" && u.host.endsWith(UPLOAD_HOST_SUFFIX) && body instanceof Blob
          ? uploadIdOf(u) : null;
        if (upId) {
          handleUploadXhr(self, args, body, upId);
          return;
        }
      }
    } catch (e) { /* ignore */ }
    return xs.apply(this, arguments);
  };

  const wsSend = WebSocket.prototype.send;
  WebSocket.prototype.send = function (data) {
    try {
      const size = typeof data === "string" ? data.length : (data.byteLength || data.size || 0);
      if (size > 70) console.log(TAG, "websocket.send", typeof data === "string" ? "string(" + size + ")" : "binary(" + size + " bytes)");
    } catch (e) { /* ignore */ }
    return wsSend.apply(this, arguments);
  };

  // Exposed so selftest.html can drive the exact code above instead of a copy.
  try {
    window.GovShieldSpike = {
      version: VERSION,
      mode: MODE,
      debug: DEBUG,
      TRIGGER,
      REPLACEMENT,
      BLOCK_WORD,
      createRestoreState,
      createSseRestorer,
      maskConversation,
      maskWithService,
      maskUploadBlob,
      setFileTransport,
      recordUploadFix,
      fixAttachmentSizes,
      uploads: () => Object.fromEntries(uploadFixes),
      collectParts,
      setTransport,
      setMapTransport,
      rewriteStoredResponse,
      storedConversationId,
      replaceTokens,
      showBanner,
      diag,
      conversationIdFromLocation,
      lastBlock: () => lastBlock,
      __resetStale: () => { extensionStale = false; },
      unknownTokenWarnings: () => Object.fromEntries(unknownByConversation)
    };
  } catch (e) { /* ignore */ }

  installRevealToggle();
  console.log(TAG, VERSION + " loaded (mode=" + MODE + ", DEBUG=" + DEBUG + ")");
})();
